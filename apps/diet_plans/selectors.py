import uuid
from typing import Optional
from django.db.models import Count, Prefetch, Q, QuerySet
from django.utils import timezone

from apps.diet_plans.models import (
    DietPlan,
    DietPlanDay,
    DietPlanMeal,
    MemberDietPlanAssignment,
)
from apps.gyms.models import Gym
from apps.members.models import Member
from apps.users.models import User
from common.exceptions import DomainValidationError, ResourceNotFoundError


def _diet_plan_prefetch():
    return Prefetch(
        "days",
        queryset=DietPlanDay.objects.order_by("day_of_week").prefetch_related(
            Prefetch(
                "meals",
                queryset=DietPlanMeal.objects.order_by("sort_order", "suggested_time", "id").prefetch_related(
                    "items"
                ),
            )
        ),
    )


def _assignment_plan_prefetch():
    return Prefetch(
        "diet_plan__days",
        queryset=DietPlanDay.objects.order_by("day_of_week").prefetch_related(
            Prefetch(
                "meals",
                queryset=DietPlanMeal.objects.order_by("sort_order", "suggested_time", "id").prefetch_related(
                    "items"
                ),
            )
        ),
    )


def list_diet_plans(
    gym: Gym,
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
) -> QuerySet[DietPlan]:
    """
    Returns gym-owned diet plans with database-level counts to avoid N+1 queries.
    """
    qs = (
        DietPlan.objects.filter(gym=gym)
        .select_related("gym", "created_by_user", "source_plan")
        .annotate(
            annotated_days_count=Count("days", distinct=True),
            annotated_meals_count=Count("days__meals", distinct=True),
            annotated_assignments_count=Count(
                "member_assignments",
                filter=Q(member_assignments__ended_at__isnull=True),
                distinct=True,
            ),
        )
        .order_by("-created_at")
    )

    if status_filter:
        cleaned = status_filter.strip().lower()
        if cleaned == "published":
            qs = qs.filter(published_at__isnull=False)
        elif cleaned == "draft":
            qs = qs.filter(published_at__isnull=True)
        elif cleaned != "all":
            raise DomainValidationError("Invalid status filter. Allowed values: 'draft', 'published', 'all'.")

    if search:
        term = search.strip()
        if term:
            qs = qs.filter(Q(name__icontains=term) | Q(description__icontains=term)).distinct()

    return qs


def get_diet_plan_detail(gym: Gym, plan_id: uuid.UUID) -> DietPlan:
    """
    Retrieves a single gym diet plan with its complete nested days (1-7), meals, and meal items.
    """
    try:
        return (
            DietPlan.objects.filter(gym=gym, id=plan_id)
            .select_related("gym", "created_by_user", "source_plan")
            .prefetch_related(_diet_plan_prefetch())
            .get()
        )
    except DietPlan.DoesNotExist:
        raise ResourceNotFoundError("Diet plan not found.")


def list_member_diet_plan_assignments(
    gym: Gym,
    member_id: uuid.UUID,
    active_only: bool = False,
) -> QuerySet[MemberDietPlanAssignment]:
    """
    Lists diet plan assignments (current active and historical) for a gym membership (`members.Member`).
    """
    if not Member.objects.filter(id=member_id, gym=gym).exists():
        raise ResourceNotFoundError("Member not found.")

    qs = (
        MemberDietPlanAssignment.objects.filter(
            gym_membership_id=member_id,
            gym_membership__gym=gym,
        )
        .select_related("gym_membership", "gym_membership__gym", "diet_plan", "assigned_by_user")
        .prefetch_related(_assignment_plan_prefetch())
        .order_by("-starts_on", "-created_at")
    )

    if active_only:
        today = timezone.localdate()
        qs = qs.filter(
            ended_at__isnull=True,
            starts_on__lte=today,
        ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today))

    return qs


def get_member_diet_plan_assignment_by_id(
    gym: Gym,
    member_id: uuid.UUID,
    assignment_id: uuid.UUID,
) -> MemberDietPlanAssignment:
    """
    Retrieves a specific diet plan assignment for a member in the given gym.
    """
    try:
        return (
            MemberDietPlanAssignment.objects.filter(
                id=assignment_id,
                gym_membership_id=member_id,
                gym_membership__gym=gym,
            )
            .select_related("gym_membership", "gym_membership__gym", "diet_plan", "assigned_by_user")
            .prefetch_related(_assignment_plan_prefetch())
            .get()
        )
    except MemberDietPlanAssignment.DoesNotExist:
        raise ResourceNotFoundError("Member diet plan assignment not found.")


def list_user_diet_plan_assignments(
    user: User,
    gym_id: Optional[uuid.UUID] = None,
    active_only: bool = True,
) -> QuerySet[MemberDietPlanAssignment]:
    """
    Lists diet plan assignments for the authenticated user across their gym memberships.
    If the user belongs to multiple gyms, each gym membership's plan is returned independently.
    """
    qs = (
        MemberDietPlanAssignment.objects.filter(gym_membership__user=user)
        .select_related("gym_membership", "gym_membership__gym", "diet_plan", "assigned_by_user")
        .prefetch_related(_assignment_plan_prefetch())
        .order_by("-starts_on", "-created_at")
    )

    if gym_id is not None:
        qs = qs.filter(gym_membership__gym_id=gym_id)

    if active_only:
        today = timezone.localdate()
        qs = qs.filter(
            ended_at__isnull=True,
            starts_on__lte=today,
        ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today))

    return qs


def get_user_diet_plan_assignment_by_id(
    user: User,
    assignment_id: uuid.UUID,
) -> MemberDietPlanAssignment:
    """
    Retrieves a single diet plan assignment belonging to one of the authenticated user's gym memberships.
    """
    try:
        return (
            MemberDietPlanAssignment.objects.filter(
                id=assignment_id,
                gym_membership__user=user,
            )
            .select_related("gym_membership", "gym_membership__gym", "diet_plan", "assigned_by_user")
            .prefetch_related(_assignment_plan_prefetch())
            .get()
        )
    except MemberDietPlanAssignment.DoesNotExist:
        raise ResourceNotFoundError("Diet plan assignment not found.")
