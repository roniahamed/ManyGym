import uuid
from typing import Any, Optional, Tuple, Union
from django.db import models, transaction

from apps.users.models import User, UserFollow, UserFollowRequest, FollowRequestStatus
from common.enums import UserAudienceFollowEnum
from common.exceptions import (
    DomainValidationError,
    ResourceNotFoundError,
    PermissionDeniedError,
)


def is_friend_or_friend_of_friends(target_user: User, potential_follower: User) -> bool:
    """
    Evaluates whether potential_follower qualifies under 'friends_of_friends' audience follow rule:
    1. If target_user already follows potential_follower directly, return True.
    2. Identify target_user's active mutual friends (users where target follows X and X follows target).
    3. Check if potential_follower is a mutual friend with any of target_user's active mutual friends.
    """
    if target_user.id == potential_follower.id:
        return True

    # Direct follow from target to potential_follower
    if UserFollow.objects.filter(follower=target_user, followed_user=potential_follower).exists():
        return True

    # Identify active mutual friends of target_user (excluding deleted and deactivated accounts)
    target_following = UserFollow.objects.filter(
        follower=target_user,
        followed_user__is_active=True,
    ).exclude(
        followed_user__settings__is_deleted=True
    ).exclude(
        followed_user__settings__is_deactivated=True
    ).values_list("followed_user_id", flat=True)

    mutual_friend_ids = UserFollow.objects.filter(
        follower_id__in=target_following,
        followed_user=target_user,
        follower__is_active=True,
    ).exclude(
        follower__settings__is_deleted=True
    ).exclude(
        follower__settings__is_deactivated=True
    ).values_list("follower_id", flat=True)

    if not mutual_friend_ids.exists():
        return False

    # Check if potential_follower has mutual connection with any of target's mutual friends
    follower_following = UserFollow.objects.filter(
        follower=potential_follower,
        followed_user_id__in=mutual_friend_ids,
        followed_user__is_active=True,
    ).values_list("followed_user_id", flat=True)

    return UserFollow.objects.filter(
        follower_id__in=follower_following,
        followed_user=potential_follower,
        follower__is_active=True,
    ).exists()


def _notify_new_follower(follow, skip_block_check: bool = False):
    from apps.notifications.services import send_notification

    send_notification(
        follow.followed_user, "follow", "New follower", "You have a new follower.",
        actor=follow.follower, target_type="user", target_id=str(follow.follower_id),
        event_key=f"follow:{follow.pk}",
        skip_block_check=skip_block_check,
    )


@transaction.atomic
def follow_user(follower: User, target_user_id) -> Tuple[Union[UserFollow, UserFollowRequest], bool]:
    """
    Follows a target user when the target allows immediate follows.
    If target user requires confirmation/approval, creates or updates a UserFollowRequest with status='pending'.
    Returns (UserFollow | UserFollowRequest, created: bool).
    """
    if isinstance(target_user_id, User):
        target_user = target_user_id
        target_uuid = target_user.id
    else:
        try:
            target_uuid = uuid.UUID(str(target_user_id))
        except (ValueError, TypeError, AttributeError):
            raise DomainValidationError("Invalid target user ID.")

        if follower.id == target_uuid:
            raise DomainValidationError("You cannot follow yourself.")

        try:
            target_user = User.objects.select_related("profile", "settings").get(id=target_uuid, is_active=True)
        except User.DoesNotExist:
            raise ResourceNotFoundError("Target user not found or is inactive.")

    if follower.id == target_uuid:
        raise DomainValidationError("You cannot follow yourself.")

    if not getattr(target_user, "is_active", True):
        raise ResourceNotFoundError("Target user not found or is inactive.")

    settings_field = User._meta.get_field("settings")
    setting = (
        settings_field.get_cached_value(target_user, default=None)
        if settings_field.is_cached(target_user)
        else None
    ) or target_user.get_settings()
    if setting.is_deleted:
        raise ResourceNotFoundError("Target user not found.")
    if setting.is_deactivated:
        raise DomainValidationError("This user account is deactivated.")

    from apps.users.models import UserBlockedUser
    blocker_ids = set(
        UserBlockedUser.objects.filter(
            models.Q(blocker=target_user, blocked_user=follower)
            | models.Q(blocker=follower, blocked_user=target_user)
        ).values_list("blocker_id", flat=True)[:2]
    )
    if target_user.id in blocker_ids:
        raise PermissionDeniedError("You have been blocked by this user.")
    if follower.id in blocker_ids:
        raise DomainValidationError("You cannot follow a user you have blocked. Unblock them first.")

    profile = getattr(target_user, "profile", None)

    # Check if already following
    existing_follow = UserFollow.objects.filter(
        follower=follower,
        followed_user=target_user,
    ).first()
    if existing_follow:
        return existing_follow, False

    # Check audience follow policy ('everyone' vs 'friends_of_friends')
    if getattr(setting, "who_can_follow", None) == UserAudienceFollowEnum.FRIENDS_OF_FRIENDS:
        if not is_friend_or_friend_of_friends(target_user, follower):
            raise PermissionDeniedError("Only friends of friends can follow this user.")

    # Check if target user requires approval before accepting followers
    if setting.require_follow_approval or (profile and profile.is_private):
        pending_req = UserFollowRequest.objects.filter(
            requester=follower,
            target_user=target_user,
            status=FollowRequestStatus.PENDING,
        ).first()
        if pending_req:
            return pending_req, False

        req_obj, created = UserFollowRequest.objects.get_or_create(
            requester=follower,
            target_user=target_user,
            status=FollowRequestStatus.PENDING,
        )
        from apps.notifications.services import send_notification
        send_notification(target_user, "follow_requested", "Follow request", "You have a new follow request.",
                          actor=follower, target_type="follow_request", target_id=req_obj.id,
                          action_url="/api/v1/users/follow-requests/", event_key=f"follow_requested:{req_obj.id}")
        return req_obj, created

    # Automatic follow (default) — existing_follow was already checked above
    from django.db import IntegrityError
    try:
        with transaction.atomic():
            follow_instance = UserFollow.objects.create(
                follower=follower,
                followed_user=target_user,
            )
        created = True
    except IntegrityError:
        follow_instance = UserFollow.objects.get(
            follower=follower,
            followed_user=target_user,
        )
        created = False

    if created:
        _notify_new_follower(follow_instance, skip_block_check=True)
    # Clean up any lingering request
    UserFollowRequest.objects.filter(
        requester=follower,
        target_user=target_user,
    ).delete()
    return follow_instance, created


@transaction.atomic
def unfollow_user(follower: User, target_user_id) -> bool:
    """
    Unfollows a target user or cancels a pending follow request.
    """
    try:
        target_uuid = uuid.UUID(str(target_user_id))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid target user ID.")

    deleted_count, _ = UserFollow.objects.filter(
        follower=follower,
        followed_user_id=target_uuid,
    ).delete()

    if deleted_count > 0:
        UserFollowRequest.objects.filter(
            requester=follower,
            target_user_id=target_uuid,
        ).delete()
        return True

    # Check if there is an active pending follow request to cancel
    req_deleted, _ = UserFollowRequest.objects.filter(
        requester=follower,
        target_user_id=target_uuid,
        status=FollowRequestStatus.PENDING,
    ).delete()

    if req_deleted > 0:
        return True

    raise ResourceNotFoundError("You are not currently following this user.")


@transaction.atomic
def remove_follower(target_user: User, follower_id) -> None:
    deleted, _ = UserFollow.objects.filter(
        follower_id=follower_id, followed_user=target_user,
    ).delete()
    if not deleted:
        raise ResourceNotFoundError("This user is not following you.")
    UserFollowRequest.objects.filter(requester_id=follower_id, target_user=target_user).delete()


@transaction.atomic
def accept_follow_request(target_user: User, identifier) -> Tuple[UserFollow, UserFollowRequest]:
    """
    Accepts/confirms a pending follow request for target_user.
    Identifier can be either the request UUID or the requester's UUID.
    Creates UserFollow and transitions request status to ACCEPTED.
    """
    try:
        ident_uuid = uuid.UUID(str(identifier))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid ID format.")

    req = (
        UserFollowRequest.objects.select_for_update(of=("self",)).select_related("requester", "target_user")
        .filter(
            models.Q(id=ident_uuid) | models.Q(requester_id=ident_uuid),
            target_user=target_user,
            status=FollowRequestStatus.PENDING,
        )
        .first()
    )
    if not req:
        raise ResourceNotFoundError("Pending follow request not found.")

    follow_instance, created = UserFollow.objects.get_or_create(
        follower=req.requester,
        followed_user=target_user,
    )

    if created:
        _notify_new_follower(follow_instance)

    req.status = FollowRequestStatus.ACCEPTED
    req.save(update_fields=["status", "updated_at"])

    return follow_instance, req


@transaction.atomic
def reject_follow_request(target_user: User, identifier) -> UserFollowRequest:
    """
    Rejects/declines a pending follow request for target_user.
    Identifier can be either the request UUID or the requester's UUID.
    Transitions request status to REJECTED.
    """
    try:
        ident_uuid = uuid.UUID(str(identifier))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid ID format.")

    req = (
        UserFollowRequest.objects.select_for_update(of=("self",)).select_related("requester", "target_user")
        .filter(
            models.Q(id=ident_uuid) | models.Q(requester_id=ident_uuid),
            target_user=target_user,
            status=FollowRequestStatus.PENDING,
        )
        .first()
    )
    if not req:
        raise ResourceNotFoundError("Pending follow request not found.")

    req.status = FollowRequestStatus.REJECTED
    req.save(update_fields=["status", "updated_at"])

    return req


@transaction.atomic
def cancel_follow_request(requester: User, identifier) -> UserFollowRequest:
    """
    Cancels/withdraws a pending follow request sent by requester.
    Identifier can be either the request UUID or the target user's UUID.
    Transitions request status to CANCELLED.
    """
    try:
        ident_uuid = uuid.UUID(str(identifier))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid ID format.")

    req = (
        UserFollowRequest.objects.select_for_update(of=("self",)).select_related("requester", "target_user")
        .filter(
            models.Q(id=ident_uuid) | models.Q(target_user_id=ident_uuid),
            requester=requester,
            status=FollowRequestStatus.PENDING,
        )
        .first()
    )
    if not req:
        raise ResourceNotFoundError("Pending follow request not found.")

    req.status = FollowRequestStatus.CANCELLED
    req.save(update_fields=["status", "updated_at"])

    return req
