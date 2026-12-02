from datetime import date, timedelta
from typing import Optional
from django.db import transaction
from django.utils import timezone

from apps.diet_plans.models import DietPlan, MemberDietPlanAssignment
from apps.gyms.models import Gym
from apps.members.models import Member
from apps.users.models import User
from common.exceptions import DomainValidationError, ResourceConflictError


def _log_assignment_action(
    gym: Gym,
    action: str,
    action_type: str,
    details: str,
    assignment_id: str,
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
            target_type="member_diet_plan_assignment",
            target_id=assignment_id,
        )
    except Exception:
        pass


@transaction.atomic
def assign_diet_plan_to_member(
    gym: Gym,
    gym_membership: Member,
    diet_plan: DietPlan,
    assigned_by_user: Optional[User] = None,
    starts_on: Optional[date] = None,
    ends_on: Optional[date] = None,
    notes: Optional[str] = None,
) -> MemberDietPlanAssignment:
    """
    Assigns a published DietPlan to a gym membership (`members.Member`).
    - Enforces that the plan and membership belong to the same gym.
    - Requires the diet plan to be published so assigned plans remain immutable.
    - Prevents overlapping assignments per gym membership and ends any current
      active assignment when its replacement begins.
    """
    # Lock membership row to serialize concurrent assignments for the same membership.
    locked_membership = Member.objects.select_for_update().get(id=gym_membership.id)

    if locked_membership.gym_id != gym.id:
        raise DomainValidationError("Gym membership does not belong to this gym context.")

    if diet_plan.gym_id != gym.id or locked_membership.gym_id != diet_plan.gym_id:
        raise DomainValidationError("Diet plan and gym membership must belong to the same gym.")

    if not diet_plan.is_published:
        raise DomainValidationError("Only published diet plans can be assigned to members.")

    effective_starts_on = starts_on or timezone.localdate()
    if ends_on is not None and ends_on < effective_starts_on:
        raise DomainValidationError("ends_on cannot be earlier than starts_on.")

    clean_notes = notes.strip() or None if isinstance(notes, str) else None
    now = timezone.now()

    open_assignments = list(
        MemberDietPlanAssignment.objects.select_for_update()
        .filter(gym_membership=locked_membership, ended_at__isnull=True)
        .order_by("starts_on", "created_at")
    )

    for existing in open_assignments:
        # Already naturally expired before the replacement starts: no conflict.
        if existing.ends_on is not None and existing.ends_on < effective_starts_on:
            continue

        # Current assignment (started on or before replacement's starts_on): end it when replacement begins.
        if existing.starts_on <= effective_starts_on:
            existing.ended_at = now
            if existing.starts_on < effective_starts_on:
                existing.ends_on = effective_starts_on - timedelta(days=1)
            else:
                # Replaced on the exact same start date: keep ends_on >= starts_on invariant intact.
                existing.ends_on = existing.starts_on
            existing.save(update_fields=["ended_at", "ends_on"])
            continue

        # Future scheduled assignment (existing.starts_on > effective_starts_on):
        # overlap occurs if the new assignment has no end date or ends on/after existing.starts_on.
        if ends_on is None or ends_on >= existing.starts_on:
            raise ResourceConflictError(
                f"Assignment overlaps with an existing scheduled diet plan assignment starting on {existing.starts_on}."
            )

    assignment = MemberDietPlanAssignment.objects.create(
        gym_membership=locked_membership,
        diet_plan=diet_plan,
        assigned_by_user=assigned_by_user,
        starts_on=effective_starts_on,
        ends_on=ends_on,
        notes=clean_notes,
    )

    from common.enums import AdminLogActionType

    member_name = locked_membership.full_name or locked_membership.email
    _log_assignment_action(
        gym=gym,
        action="Assigned diet plan to member",
        action_type=AdminLogActionType.ASSIGN_DIET_PLAN,
        details=f"Assigned diet plan '{diet_plan.name}' to {member_name} starting {effective_starts_on}",
        assignment_id=str(assignment.id),
    )

    if locked_membership.user_id:
        from apps.notifications.services import send_notification
        send_notification(locked_membership.user, "diet_assigned", "Diet plan assigned", "Diet plan assigned by " + gym.name,
                          actor_gym=gym, target_type="diet_assignment", target_id=assignment.id,
                          action_url=f"/api/v1/me/diet-plans/{assignment.id}/", event_key=f"diet_assigned:{assignment.id}")
    return assignment


@transaction.atomic
def end_member_diet_plan_assignment(
    assignment: MemberDietPlanAssignment,
    ends_on: Optional[date] = None,
) -> MemberDietPlanAssignment:
    """
    Ends a member's diet plan assignment early by recording `ended_at` (and optional `ends_on`).
    """
    locked_assignment = MemberDietPlanAssignment.objects.select_for_update().select_related(
        "gym_membership", "diet_plan", "gym_membership__gym"
    ).get(id=assignment.id)

    if locked_assignment.ended_at is not None:
        raise ResourceConflictError("This diet plan assignment has already ended.")

    today = timezone.localdate()
    effective_ends_on = ends_on if ends_on is not None else max(today, locked_assignment.starts_on)
    if effective_ends_on < locked_assignment.starts_on:
        raise DomainValidationError("ends_on cannot be earlier than starts_on.")

    locked_assignment.ended_at = timezone.now()
    locked_assignment.ends_on = effective_ends_on
    locked_assignment.save(update_fields=["ended_at", "ends_on"])

    from common.enums import AdminLogActionType

    member_name = locked_assignment.gym_membership.full_name or locked_assignment.gym_membership.email
    _log_assignment_action(
        gym=locked_assignment.gym_membership.gym,
        action="Ended member diet plan assignment",
        action_type=AdminLogActionType.END_DIET_PLAN_ASSIGNMENT,
        details=f"Ended diet plan '{locked_assignment.diet_plan.name}' for {member_name}",
        assignment_id=str(locked_assignment.id),
    )

    return locked_assignment
