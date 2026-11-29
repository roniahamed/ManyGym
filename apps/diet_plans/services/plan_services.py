from typing import Any, Dict, List, Optional
from django.db import transaction
from django.utils import timezone

from apps.diet_plans.models import (
    DietPlan,
    DietPlanDay,
    DietPlanMeal,
    DietPlanMealItem,
    MemberDietPlanAssignment,
)
from apps.diet_plans.services.validation_services import validate_days_payload
from apps.gyms.models import Gym
from apps.users.models import User
from common.exceptions import DomainValidationError, ResourceConflictError


def _log_diet_plan_action(
    gym: Gym,
    action: str,
    action_type: str,
    details: str,
    target_type: str,
    target_id: str,
) -> None:
    try:
        from apps.gyms.services.admin_log_services import log_admin_action
        from common.enums import AdminLogCategory

        log_admin_action(
            gym=gym,
            action=action,
            action_type=action_type,
            details=details,
            category=AdminLogCategory.DIET_PLANS,
            target_type=target_type,
            target_id=target_id,
        )
    except Exception:
        pass


def _write_plan_days(plan: DietPlan, validated_days: List[Dict[str, Any]]) -> None:
    """Persists validated days, meals, and meal items onto a DietPlan."""
    item_objs: List[DietPlanMealItem] = []
    for d_data in validated_days:
        day_obj = DietPlanDay.objects.create(
            diet_plan=plan,
            day_of_week=d_data["day_of_week"],
        )
        for m_data in d_data["meals"]:
            meal_obj = DietPlanMeal.objects.create(
                diet_plan_day=day_obj,
                name=m_data["name"],
                suggested_time=m_data["suggested_time"],
                sort_order=m_data["sort_order"],
                notes=m_data["notes"],
            )
            for item_data in m_data["items"]:
                item_objs.append(
                    DietPlanMealItem(
                        diet_plan_meal=meal_obj,
                        food_name=item_data["food_name"],
                        serving_quantity=item_data["serving_quantity"],
                        serving_unit=item_data["serving_unit"],
                        calories_kcal=item_data["calories_kcal"],
                        protein_g=item_data["protein_g"],
                        carbs_g=item_data["carbs_g"],
                        fat_g=item_data["fat_g"],
                        sort_order=item_data["sort_order"],
                        notes=item_data["notes"],
                    )
                )
    if item_objs:
        DietPlanMealItem.objects.bulk_create(item_objs)


def _clone_days_from_plan(source_plan: DietPlan, target_plan: DietPlan) -> None:
    """Deep-clones existing days, meals, and meal items from source_plan to target_plan."""
    item_objs: List[DietPlanMealItem] = []
    for s_day in source_plan.days.prefetch_related("meals__items").all():
        t_day = DietPlanDay.objects.create(
            diet_plan=target_plan,
            day_of_week=s_day.day_of_week,
        )
        for s_meal in s_day.meals.all():
            t_meal = DietPlanMeal.objects.create(
                diet_plan_day=t_day,
                name=s_meal.name,
                suggested_time=s_meal.suggested_time,
                sort_order=s_meal.sort_order,
                notes=s_meal.notes,
            )
            for s_item in s_meal.items.all():
                item_objs.append(
                    DietPlanMealItem(
                        diet_plan_meal=t_meal,
                        food_name=s_item.food_name,
                        serving_quantity=s_item.serving_quantity,
                        serving_unit=s_item.serving_unit,
                        calories_kcal=s_item.calories_kcal,
                        protein_g=s_item.protein_g,
                        carbs_g=s_item.carbs_g,
                        fat_g=s_item.fat_g,
                        sort_order=s_item.sort_order,
                        notes=s_item.notes,
                    )
                )
    if item_objs:
        DietPlanMealItem.objects.bulk_create(item_objs)


@transaction.atomic
def create_diet_plan(
    gym: Gym,
    name: str,
    description: Optional[str] = None,
    days: Optional[List[Dict[str, Any]]] = None,
    created_by_user: Optional[User] = None,
    publish: bool = False,
) -> DietPlan:
    """
    Creates a new gym-owned diet plan with optional nested weekdays (1-7), meals, and meal items.
    Starts as a draft unless `publish=True` is explicitly passed.
    """
    name_clean = (name or "").strip() if isinstance(name, str) else ""
    if not name_clean:
        raise DomainValidationError("Diet plan name cannot be empty.")

    desc_clean = description.strip() or None if isinstance(description, str) else None
    validated_days = validate_days_payload(days) if days else []

    plan = DietPlan.objects.create(
        gym=gym,
        created_by_user=created_by_user,
        name=name_clean,
        description=desc_clean,
        published_at=timezone.now() if publish else None,
    )

    if validated_days:
        _write_plan_days(plan, validated_days)

    from common.enums import AdminLogActionType

    _log_diet_plan_action(
        gym=gym,
        action="Created a diet plan",
        action_type=AdminLogActionType.CREATE_DIET_PLAN,
        details=f"Created diet plan '{plan.name}'" + (" (published)" if publish else " (draft)"),
        target_type="diet_plan",
        target_id=str(plan.id),
    )

    return plan


@transaction.atomic
def update_diet_plan(
    plan: DietPlan,
    actor_user: Optional[User] = None,
    name: Optional[str] = None,
    description: Optional[str] = None,
    days: Optional[List[Dict[str, Any]]] = None,
) -> DietPlan:
    """
    Updates a DietPlan:
    - If draft (`published_at is None`), updates the plan in place.
    - If published (`published_at is not None`), preserves the published plan intact and
      auto-clones a new draft copy (`published_at = None`, `source_plan = plan`) with the revisions.
    """
    from common.enums import AdminLogActionType

    if name is not None:
        name_clean = name.strip() if isinstance(name, str) else ""
        if not name_clean:
            raise DomainValidationError("Diet plan name cannot be empty.")
    else:
        name_clean = None

    desc_clean = None
    if description is not None:
        desc_clean = description.strip() or None if isinstance(description, str) else None

    validated_days = validate_days_payload(days) if days is not None else None

    # Published plan: preserve original plan & assignments by cloning into a new draft copy.
    if plan.is_published:
        new_plan = DietPlan.objects.create(
            gym=plan.gym,
            created_by_user=actor_user or plan.created_by_user,
            source_plan=plan,
            name=name_clean if name_clean is not None else plan.name,
            description=desc_clean if description is not None else plan.description,
            published_at=None,
        )
        if validated_days is not None:
            _write_plan_days(new_plan, validated_days)
        else:
            _clone_days_from_plan(plan, new_plan)

        _log_diet_plan_action(
            gym=plan.gym,
            action="Revised published diet plan into new draft copy",
            action_type=AdminLogActionType.UPDATE_DIET_PLAN,
            details=f"Created draft copy '{new_plan.name}' from published diet plan '{plan.name}' ({plan.id})",
            target_type="diet_plan",
            target_id=str(new_plan.id),
        )
        return new_plan

    # Draft plan: mutate in place.
    update_fields = ["updated_at"]
    if name_clean is not None:
        plan.name = name_clean
        update_fields.append("name")
    if description is not None:
        plan.description = desc_clean
        update_fields.append("description")

    plan.save(update_fields=update_fields)

    if validated_days is not None:
        plan.days.all().delete()
        _write_plan_days(plan, validated_days)

    _log_diet_plan_action(
        gym=plan.gym,
        action="Updated a draft diet plan",
        action_type=AdminLogActionType.UPDATE_DIET_PLAN,
        details=f"Updated draft diet plan '{plan.name}'",
        target_type="diet_plan",
        target_id=str(plan.id),
    )
    return plan


@transaction.atomic
def publish_diet_plan(plan: DietPlan) -> DietPlan:
    """
    Publishes a draft diet plan by setting `published_at`.
    Once published, the plan cannot be mutated in place.
    """
    if plan.is_published:
        raise ResourceConflictError("Diet plan is already published.")

    plan.published_at = timezone.now()
    plan.save(update_fields=["published_at", "updated_at"])

    from common.enums import AdminLogActionType

    _log_diet_plan_action(
        gym=plan.gym,
        action="Published a diet plan",
        action_type=AdminLogActionType.PUBLISH_DIET_PLAN,
        details=f"Published diet plan '{plan.name}'",
        target_type="diet_plan",
        target_id=str(plan.id),
    )
    return plan


@transaction.atomic
def delete_diet_plan(plan: DietPlan) -> None:
    """
    Deletes a diet plan if it has never been assigned to any member.
    Assigned plans are protected to preserve historical and active member records.
    """
    if MemberDietPlanAssignment.objects.filter(diet_plan=plan).exists():
        raise ResourceConflictError(
            "Cannot delete a diet plan that has existing or historical member assignments."
        )

    from common.enums import AdminLogActionType

    _log_diet_plan_action(
        gym=plan.gym,
        action="Deleted a diet plan",
        action_type=AdminLogActionType.DELETE_DIET_PLAN,
        details=f"Deleted diet plan '{plan.name}'",
        target_type="diet_plan",
        target_id=str(plan.id),
    )
    plan.delete()
