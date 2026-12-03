import uuid
from typing import Any, Dict, List, Optional, Set
from django.db.models import BooleanField, Subquery, Exists, OuterRef, Q, QuerySet, Value
from django.utils import timezone

from apps.access_control.models import GymStaffAssignment
from apps.gyms.models import Gym, GymBlockedUser, GymFollow, GymSetting
from apps.members.models import Member
from apps.posts.selectors import (
    build_post_visibility_q,
    check_posts_age_restriction,
    get_excluded_age_policy_codes,
    get_post_detail_by_id,
    get_user_age,
    get_user_social_context,
)
from apps.stories.models import Story, StoryView, StoryReply
from apps.stories.permissions import (
    check_story_manage_permission,
    has_gym_story_manage_permission,
)
from apps.users.models import User, UserBlockedUser, UserFollow
from common.enums import (
    FeedTypeEnum,
    PostOwnerTypeEnum,
    PostPrivacyEnum,
    StaffStatus,
    StoryOwnerTypeEnum,
    StoryPrivacyEnum,
    normalize_feed_type,
)
from common.exceptions import (
    DomainValidationError,
    PermissionDeniedError,
    ResourceNotFoundError,
)


def _get_story_social_context(user: Optional[User]) -> Dict[str, Set[uuid.UUID]]:
    """
    Computes social & membership sets for story visibility in minimal queries:
    - staff_or_owned_gym_ids: Gyms where user is owner or active staff.
    - member_gym_ids: Gyms where user is a member.
    - followed_gym_ids: Gyms followed by user.
    - followed_user_ids: Public users followed by user.
    - blocked_gym_ids: Gyms that blocked user.
    - blocked_user_ids: Users with mutual block relation.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "staff_or_owned_gym_ids": set(),
            "member_gym_ids": set(),
            "followed_gym_ids": set(),
            "followed_user_ids": set(),
            "blocked_gym_ids": set(),
            "blocked_user_ids": set(),
        }

    staff_or_owned_gym_ids = set(
        Gym.objects.filter(
            Q(owner_user=user)
            | Q(staff_assignments__user=user, staff_assignments__status=StaffStatus.ACTIVE)
        ).values_list("id", flat=True)
    )
    member_gym_ids = set(
        Member.objects.filter(Q(user=user) | Q(email=user.email)).values_list("gym_id", flat=True)
    )
    followed_gym_ids = set(
        GymFollow.objects.filter(user=user).values_list("gym_id", flat=True)
    )
    followed_user_ids = set(
        UserFollow.objects.filter(follower=user).values_list("followed_user_id", flat=True)
    )
    blocked_gym_ids = set(
        GymBlockedUser.objects.filter(user=user).values_list("gym_id", flat=True)
    )

    blocked_records = UserBlockedUser.objects.filter(
        Q(blocker=user) | Q(blocked_user=user)
    ).values_list("blocker_id", "blocked_user_id")
    blocked_user_ids: Set[uuid.UUID] = set()
    for blocker_id, target_id in blocked_records:
        blocked_user_ids.add(target_id if blocker_id == user.id else blocker_id)

    return {
        "staff_or_owned_gym_ids": staff_or_owned_gym_ids,
        "member_gym_ids": member_gym_ids,
        "followed_gym_ids": followed_gym_ids,
        "followed_user_ids": followed_user_ids,
        "blocked_gym_ids": blocked_gym_ids,
        "blocked_user_ids": blocked_user_ids,
    }


def _build_base_stories_queryset(requesting_user: Optional[User] = None) -> QuerySet[Story]:
    """Returns an optimized Story queryset with related entities and has_viewed annotation."""
    qs = Story.objects.select_related(
        "user",
        "user__profile",
        "user__settings",
        "gym",
        "gym__settings",
        "source_post",
        "source_post__gym",
        "source_post__gym__settings",
        "source_post__author_user",
        "source_post__author_user__profile",
        "source_post__author_user__settings",
        "root_source_post",
        "root_source_post__gym",
        "root_source_post__gym__settings",
        "root_source_post__author_user",
        "root_source_post__author_user__profile",
        "root_source_post__author_user__settings",
    )
    if requesting_user and getattr(requesting_user, "is_authenticated", False):
        qs = qs.annotate(
            has_replied=Exists(Story.replied_users.through.objects.filter(story_id=OuterRef("pk"), user_id=requesting_user.pk)),
            my_reply=Subquery(StoryReply.objects.filter(story_id=OuterRef("pk"), user=requesting_user).order_by("created_at", "pk").values("message")[:1]),
            has_viewed=Exists(
                StoryView.objects.filter(story=OuterRef("pk"), viewer_user=requesting_user)
            )
        )
    else:
        qs = qs.annotate(has_viewed=Value(False, output_field=BooleanField()))
    sources = Story.objects.filter(
        source_story__isnull=True, privacy=StoryPrivacyEnum.PUBLIC,
        expires_at__gt=timezone.now(), is_archived=False,
    ).exclude(user__settings__is_deleted=True).exclude(user__settings__is_deactivated=True)
    public_user = Q(owner_type=StoryOwnerTypeEnum.USER) & ~Q(user__profile__is_private=True)
    public_gym = (
        Q(owner_type=StoryOwnerTypeEnum.GYM)
        & ~Q(gym__settings__is_deleted=True) & ~Q(gym__settings__is_deactivated=True)
        & ~Q(gym__settings__is_published=False)
        & ~Q(gym__settings__posts_age_restriction__in=get_excluded_age_policy_codes(None))
    )
    sources = sources.filter(
        (public_user & moment_audience_filter(None))
        | (public_gym & moment_audience_filter(None, gym=True))
    )
    if requesting_user and requesting_user.is_authenticated:
        sources = sources.exclude(
            user_id__in=UserBlockedUser.objects.filter(blocker=requesting_user).values("blocked_user_id")
        ).exclude(
            user_id__in=UserBlockedUser.objects.filter(blocked_user=requesting_user).values("blocker_id")
        ).exclude(gym_id__in=GymBlockedUser.objects.filter(user=requesting_user).values("gym_id"))
    return qs.filter(Q(source_story__isnull=True) | Q(source_story_id__in=sources.values("pk")))


def _apply_optional_story_filters(
    qs: QuerySet[Story],
    owner_type: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    gym_id: Optional[uuid.UUID] = None,
    privacy: Optional[str] = None,
) -> QuerySet[Story]:
    if owner_type:
        cleaned_owner = owner_type.strip().lower()
        if cleaned_owner not in StoryOwnerTypeEnum.values:
            raise DomainValidationError(
                f"Invalid owner_type filter '{owner_type}'. Choices: {StoryOwnerTypeEnum.values}."
            )
        qs = qs.filter(owner_type=cleaned_owner)

    if gym_id:
        qs = qs.filter(owner_type=StoryOwnerTypeEnum.GYM, gym_id=gym_id)

    if user_id:
        if owner_type == StoryOwnerTypeEnum.GYM:
            qs = qs.filter(user_id=user_id)
        else:
            qs = qs.filter(owner_type=StoryOwnerTypeEnum.USER, user_id=user_id)

    if privacy:
        cleaned_priv = privacy.strip().lower().replace(" ", "_")
        if cleaned_priv == "gym_members_only":
            cleaned_priv = StoryPrivacyEnum.MEMBERS_ONLY
        if cleaned_priv not in StoryPrivacyEnum.values and cleaned_priv not in (
            PostPrivacyEnum.ONLY_FOLLOWERS,
            PostPrivacyEnum.EXCEPT_FOLLOWERS,
        ):
            raise DomainValidationError(
                f"Invalid privacy filter '{privacy}'. Choices: {StoryPrivacyEnum.values}."
            )
        qs = qs.filter(
            (Q(is_post_share=False) & Q(privacy=cleaned_priv))
            | (Q(is_post_share=True) & Q(root_source_post__privacy=cleaned_priv))
        )

    return qs


def moment_audience_filter(viewer, gym=False):
    from apps.stories.models import MomentAudience
    mode = MomentAudience.Mode
    relation = "gym__moment_audience" if gym else "user__moment_audience"
    mode_field = f"{relation}__mode"
    public = Q(**{f"{relation}__isnull": True}) | Q(**{mode_field: mode.EVERYONE})
    if not viewer or not viewer.is_authenticated:
        return public
    if gym:
        audiences = MomentAudience.objects.filter(gym_id=OuterRef("gym_id"))
        following = GymFollow.objects.filter(user=viewer, gym_id=OuterRef("gym_id"))
    else:
        public |= Q(user=viewer)
        audiences = MomentAudience.objects.filter(owner_id=OuterRef("user_id"))
        following = UserFollow.objects.filter(follower=viewer, followed_user_id=OuterRef("user_id"))
    selected = Exists(audiences.filter(selected=viewer))
    return public | (Exists(following) & (
        Q(**{mode_field: mode.FOLLOWERS})
        | (Q(**{mode_field: mode.EXCEPT}) & ~selected)
        | (Q(**{mode_field: mode.ONLY}) & selected)
    ))


def list_active_stories(
    requesting_user: Optional[User] = None,
    owner_type: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    gym_id: Optional[uuid.UUID] = None,
    feed_type: Optional[str] = None,
    privacy: Optional[str] = None,
) -> QuerySet[Story]:
    """
    Returns non-expired, non-archived stories visible to the requesting user,
    strictly enforcing privacy (User: public/followers/private; Gym: public/followers/members_only/private),
    blocklists, lifecycle flags, and gym age restrictions.
    """
    now = timezone.now()
    qs = (
        _build_base_stories_queryset(requesting_user)
        .filter(expires_at__gt=now, is_archived=False)
        .exclude(user__settings__is_deleted=True)
        .exclude(user__settings__is_deactivated=True)
        .exclude(gym__settings__is_deleted=True)
    )

    qs = qs.filter(
        Q(is_post_share=True)
        | Q(owner_type=StoryOwnerTypeEnum.GYM)
        | moment_audience_filter(requesting_user)
    )
    canonical_feed_type = normalize_feed_type(feed_type)

    user_not_private_q = Q(user__profile__isnull=True) | Q(user__profile__is_private=False)
    gym_published_q = Q(gym__settings__isnull=True) | Q(gym__settings__is_published=True)
    gym_active_filter = Q(gym__settings__isnull=True) | (
        Q(gym__settings__is_published=True) & Q(gym__settings__is_deactivated=False)
    )

    if not requesting_user or not getattr(requesting_user, "is_authenticated", False):
        if canonical_feed_type in (FeedTypeEnum.FOLLOWED, FeedTypeEnum.CONNECTED):
            return Story.objects.none()

        guest_ctx = get_user_social_context(None)
        excluded_policies = list(guest_ctx["excluded_age_policies"])
        user_public_q = (
            Q(owner_type=StoryOwnerTypeEnum.USER)
            & Q(privacy=StoryPrivacyEnum.PUBLIC)
            & user_not_private_q
        )
        gym_public_q = (
            Q(owner_type=StoryOwnerTypeEnum.GYM)
            & Q(privacy=StoryPrivacyEnum.PUBLIC)
            & gym_active_filter
            & (Q(gym__settings__isnull=True) | ~Q(gym__settings__posts_age_restriction__in=excluded_policies))
        )
        sharer_gym_guest_ok_q = Q(owner_type=StoryOwnerTypeEnum.USER) | (
            Q(owner_type=StoryOwnerTypeEnum.GYM)
            & gym_active_filter
            & (Q(gym__settings__isnull=True) | ~Q(gym__settings__posts_age_restriction__in=excluded_policies))
        )
        direct_guest_q = Q(is_post_share=False) & (
            user_public_q | (gym_public_q & moment_audience_filter(requesting_user, gym=True))
        )
        post_share_guest_q = (
            Q(is_post_share=True, root_source_post__isnull=False)
            & sharer_gym_guest_ok_q
            & build_post_visibility_q(None, guest_ctx, prefix="root_source_post__")
        )
        qs = qs.filter(direct_guest_q | post_share_guest_q).exclude(privacy=StoryPrivacyEnum.ONLY_FOLLOWERS)
        qs = _apply_optional_story_filters(
            qs,
            owner_type=owner_type,
            user_id=user_id,
            gym_id=gym_id,
            privacy=privacy,
        )
        return qs.distinct().order_by("-published_at")

    preferences = requesting_user.mute_preferences
    qs = qs.exclude(owner_type=StoryOwnerTypeEnum.USER, user_id__in=preferences.filter(moments=True).values("target_id"))
    qs = qs.exclude(source_post__owner_type=PostOwnerTypeEnum.USER,
                    source_post__author_user_id__in=preferences.filter(posts=True).values("target_id"))
    qs = qs.exclude(root_source_post__owner_type=PostOwnerTypeEnum.USER,
                    root_source_post__author_user_id__in=preferences.filter(posts=True).values("target_id"))
    social_ctx = get_user_social_context(requesting_user)
    staff_or_owned_gym_ids = social_ctx["staff_or_owned_gym_ids"]
    connected_gym_ids = social_ctx["connected_gym_ids"]
    member_gym_ids = connected_gym_ids - staff_or_owned_gym_ids
    followed_gym_ids = social_ctx["followed_gym_ids"]
    followed_user_ids = social_ctx["followed_user_ids"]
    blocked_gym_ids = social_ctx["blocked_gym_ids"]
    blocked_user_ids = social_ctx["blocked_user_ids"]
    restricted_policies = list(social_ctx["excluded_age_policies"])

    if blocked_user_ids:
        qs = qs.exclude(owner_type=StoryOwnerTypeEnum.USER, user_id__in=blocked_user_ids)
    if blocked_gym_ids:
        qs = qs.exclude(
            Q(owner_type=StoryOwnerTypeEnum.GYM)
            & Q(gym_id__in=blocked_gym_ids)
            & ~Q(gym_id__in=staff_or_owned_gym_ids)
        )

    # Enforce gym age restrictions (owners, superusers, active staff are exempt)
    if not requesting_user.is_superuser and restricted_policies:
        qs = qs.exclude(
            Q(owner_type=StoryOwnerTypeEnum.GYM)
            & Q(gym__settings__posts_age_restriction__in=restricted_policies)
            & ~Q(gym_id__in=staff_or_owned_gym_ids)
        )

    # User story visibility
    user_own_q = Q(owner_type=StoryOwnerTypeEnum.USER, user=requesting_user)
    user_public_q = (
        Q(owner_type=StoryOwnerTypeEnum.USER, privacy=StoryPrivacyEnum.PUBLIC)
        & (user_not_private_q | Q(user_id__in=followed_user_ids) | Q(user=requesting_user))
    )
    user_followers_q = Q(
        owner_type=StoryOwnerTypeEnum.USER,
        privacy__in=[StoryPrivacyEnum.FOLLOWERS, StoryPrivacyEnum.ONLY_FOLLOWERS],
        user_id__in=followed_user_ids,
    )

    # Gym story visibility
    gym_staff_q = Q(owner_type=StoryOwnerTypeEnum.GYM, gym_id__in=staff_or_owned_gym_ids)
    gym_public_q = (
        Q(owner_type=StoryOwnerTypeEnum.GYM, privacy=StoryPrivacyEnum.PUBLIC)
        & (gym_active_filter | Q(gym_id__in=connected_gym_ids))
    )
    gym_followers_q = (
        Q(owner_type=StoryOwnerTypeEnum.GYM, privacy__in=[StoryPrivacyEnum.FOLLOWERS, StoryPrivacyEnum.ONLY_FOLLOWERS], gym_id__in=followed_gym_ids)
        & (gym_active_filter | Q(gym_id__in=connected_gym_ids))
    )
    gym_members_q = (
        Q(owner_type=StoryOwnerTypeEnum.GYM, privacy=StoryPrivacyEnum.MEMBERS_ONLY, gym_id__in=member_gym_ids)
        & gym_published_q
    )

    sharer_gym_ok_q = (
        Q(owner_type=StoryOwnerTypeEnum.USER)
        | Q(gym_id__in=staff_or_owned_gym_ids)
        | (gym_published_q & (gym_active_filter | Q(gym_id__in=connected_gym_ids)))
    )
    direct_visible_q = Q(is_post_share=False) & (
        user_own_q
        | user_public_q
        | user_followers_q
        | gym_staff_q
        | ((gym_public_q | gym_followers_q | gym_members_q) & moment_audience_filter(requesting_user, gym=True))
    )
    post_share_visible_q = (
        Q(is_post_share=True, root_source_post__isnull=False)
        & sharer_gym_ok_q
        & build_post_visibility_q(requesting_user, social_ctx, prefix="root_source_post__")
    )
    all_visible_q = direct_visible_q | post_share_visible_q
    selected_moments = Story.audience_users.through.objects.filter(story_id=OuterRef("pk"), user_id=requesting_user.pk)
    selected_access = Exists(selected_moments) & (
        Q(owner_type=StoryOwnerTypeEnum.USER, user_id__in=followed_user_ids)
        | Q(owner_type=StoryOwnerTypeEnum.GYM, gym_id__in=followed_gym_ids)
    )
    all_visible_q &= ~Q(privacy=StoryPrivacyEnum.ONLY_FOLLOWERS) | user_own_q | gym_staff_q | selected_access

    if canonical_feed_type == FeedTypeEnum.FOLLOWED:
        followed_q = (
            Q(owner_type=StoryOwnerTypeEnum.USER, user_id__in=followed_user_ids)
            | Q(owner_type=StoryOwnerTypeEnum.GYM, gym_id__in=followed_gym_ids)
        )
        qs = qs.filter(all_visible_q & followed_q)
    elif canonical_feed_type == FeedTypeEnum.CONNECTED:
        qs = qs.filter(all_visible_q & Q(owner_type=StoryOwnerTypeEnum.GYM, gym_id__in=connected_gym_ids))
    elif canonical_feed_type == FeedTypeEnum.PUBLIC:
        public_effective_q = (
            Q(is_post_share=False, privacy=StoryPrivacyEnum.PUBLIC)
            | Q(is_post_share=True, root_source_post__privacy=PostPrivacyEnum.PUBLIC)
        )
        qs = qs.filter(all_visible_q & public_effective_q)
    else:
        qs = qs.filter(all_visible_q)

    qs = _apply_optional_story_filters(
        qs,
        owner_type=owner_type,
        user_id=user_id,
        gym_id=gym_id,
        privacy=privacy,
    )
    return qs.distinct().order_by("-published_at")


def list_my_stories(
    user: User,
    owner_type: str = StoryOwnerTypeEnum.USER,
    gym: Optional[Gym] = None,
    include_expired: bool = False,
    include_archived: bool = True,
) -> QuerySet[Story]:
    """
    Returns stories owned by the requesting user (personal context) or gym (gym context).
    """
    qs = _build_base_stories_queryset(user)

    if owner_type == StoryOwnerTypeEnum.GYM:
        if not gym or not has_gym_story_manage_permission(user, gym):
            raise PermissionDeniedError("You do not have permission to view this gym's stories.")
        qs = qs.filter(owner_type=StoryOwnerTypeEnum.GYM, gym=gym)
    else:
        qs = qs.filter(owner_type=StoryOwnerTypeEnum.USER, user=user)

    if not include_expired:
        qs = qs.filter(expires_at__gt=timezone.now())

    if not include_archived:
        qs = qs.filter(is_archived=False)

    return qs.order_by("-published_at")


def list_story_tray(
    requesting_user: Optional[User] = None,
    owner_type: Optional[str] = None,
    feed_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Groups active visible stories by owner (Public User or Gym) for story ring/tray UIs.
    Buckets with unviewed stories appear first, ordered by most recent story timestamp.
    """
    stories = list(
        list_active_stories(
            requesting_user=requesting_user,
            owner_type=owner_type,
            feed_type=feed_type,
        )
    )

    buckets: Dict[tuple, Dict[str, Any]] = {}
    for story in stories:
        if story.owner_type == StoryOwnerTypeEnum.GYM and story.gym_id:
            key = (StoryOwnerTypeEnum.GYM, story.gym_id)
            owner_id = story.gym_id
            owner_name = story.gym.name
            owner_avatar = story.gym.profile_picture_url
            is_self = bool(
                requesting_user
                and getattr(requesting_user, "is_authenticated", False)
                and has_gym_story_manage_permission(requesting_user, story.gym)
            )
        else:
            key = (StoryOwnerTypeEnum.USER, story.user_id)
            owner_id = story.user_id
            full_name = f"{story.user.first_name} {story.user.last_name}".strip()
            owner_name = full_name or story.user.email
            profile = getattr(story.user, "profile", None)
            owner_avatar = profile.avatar_url if profile else None
            is_self = bool(
                requesting_user
                and getattr(requesting_user, "is_authenticated", False)
                and requesting_user.id == story.user_id
            )

        if key not in buckets:
            buckets[key] = {
                "owner_type": story.owner_type,
                "owner_id": owner_id,
                "owner_name": owner_name,
                "owner_avatar_url": owner_avatar,
                "latest_story_at": story.published_at,
                "has_unviewed": False,
                "stories_count": 0,
                "is_self": is_self,
                "stories": [],
            }

        bucket = buckets[key]
        bucket["stories"].append(story)
        bucket["stories_count"] += 1
        if not getattr(story, "has_viewed", False):
            bucket["has_unviewed"] = True
        if story.published_at > bucket["latest_story_at"]:
            bucket["latest_story_at"] = story.published_at

    # Chronological story playback within each owner's tray bucket
    result = list(buckets.values())
    for bucket in result:
        bucket["stories"].sort(key=lambda s: s.published_at)

    # User's own moments first (is_self=True), then unviewed, then by latest_story_at
    result.sort(key=lambda b: (b.get("is_self", False), b["has_unviewed"], b["latest_story_at"]), reverse=True)
    return result


def get_story_detail(
    story_id,
    requesting_user: Optional[User] = None,
    for_management: bool = False,
) -> Story:
    """
    Retrieves a single story dossier with full privacy, expiry, blocklist, and RBAC checks.
    """
    try:
        story_uuid = uuid.UUID(str(story_id))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid story ID.")

    story = _build_base_stories_queryset(requesting_user).filter(id=story_uuid).first()
    if not story:
        raise ResourceNotFoundError("Story not found.")

    if for_management:
        check_story_manage_permission(requesting_user, story)
        return story

    is_authenticated = bool(requesting_user and getattr(requesting_user, "is_authenticated", False))
    is_post_share = bool(story.is_post_share or story.source_post_id is not None)

    if story.owner_type == StoryOwnerTypeEnum.USER:
        is_owner = is_authenticated and (requesting_user.id == story.user_id or requesting_user.is_superuser)
        author_setting = story.user.get_settings()
        if author_setting.is_deleted:
            raise ResourceNotFoundError("Story not found.")
        if author_setting.is_deactivated and not is_owner:
            raise ResourceNotFoundError("Story not found.")

        if (story.is_expired or story.is_archived) and not is_owner:
            raise ResourceNotFoundError("Story not found or has expired.")

        if not is_owner and is_authenticated:
            is_blocked = UserBlockedUser.objects.filter(
                Q(blocker=story.user, blocked_user=requesting_user)
                | Q(blocker=requesting_user, blocked_user=story.user)
            ).exists()
            if is_blocked:
                raise PermissionDeniedError("You cannot view this user's story.")

        if not is_owner and story.privacy == StoryPrivacyEnum.ONLY_FOLLOWERS:
            if not is_authenticated or not story.audience_users.filter(pk=requesting_user.pk).exists() or not UserFollow.objects.filter(follower=requesting_user, followed_user=story.user).exists():
                raise PermissionDeniedError("This moment is restricted to selected followers.")

        if is_post_share:
            root_post = story.root_source_post or story.source_post
            if not root_post:
                raise ResourceNotFoundError("Story not found.")
            get_post_detail_by_id(post_id=root_post.id, requesting_user=requesting_user, for_management=False)
            return story

        if is_owner:
            return story

        if not Story.objects.filter(moment_audience_filter(requesting_user), pk=story.pk).exists():
            raise PermissionDeniedError("This moment is restricted to its audience.")
        if story.privacy == StoryPrivacyEnum.PRIVATE:
            raise PermissionDeniedError("This story is private.")

        is_follower = (
            is_authenticated
            and UserFollow.objects.filter(follower=requesting_user, followed_user=story.user).exists()
        )
        if story.privacy == StoryPrivacyEnum.FOLLOWERS and not is_follower:
            raise PermissionDeniedError("This story is restricted to followers.")

        profile = getattr(story.user, "profile", None)
        if profile and profile.is_private and not is_follower:
            raise PermissionDeniedError("This user's account is private.")

        return story

    # Gym story
    gym = story.gym
    if not gym:
        raise ResourceNotFoundError("Story not found.")

    gym_setting = getattr(gym, "settings", None) or GymSetting.objects.filter(gym=gym).first()
    if gym_setting and gym_setting.is_deleted:
        raise ResourceNotFoundError("Story not found.")

    is_staff_or_owner = is_authenticated and (
        requesting_user.is_superuser
        or gym.owner_user_id == requesting_user.id
        or GymStaffAssignment.objects.filter(
            gym=gym, user=requesting_user, status=StaffStatus.ACTIVE
        ).exists()
    )

    if gym_setting and not gym_setting.is_published and not is_staff_or_owner:
        raise ResourceNotFoundError("Story not found.")

    if (story.is_expired or story.is_archived) and not is_staff_or_owner:
        raise ResourceNotFoundError("Story not found or has expired.")

    if not is_staff_or_owner:
        is_member = (
            is_authenticated
            and Member.objects.filter(gym=gym).filter(Q(user=requesting_user) | Q(email=requesting_user.email)).exists()
        )
        if gym_setting and gym_setting.is_deactivated and not is_member:
            raise DomainValidationError("This gym is deactivated.")

        if is_authenticated and GymBlockedUser.objects.filter(gym=gym, user=requesting_user).exists():
            raise PermissionDeniedError("You have been blocked by this gym.")

        if not check_posts_age_restriction(gym, requesting_user):
            raise PermissionDeniedError("This gym's content is age-restricted. You do not meet the minimum age requirement.")

    if not is_staff_or_owner and story.privacy == StoryPrivacyEnum.ONLY_FOLLOWERS:
        if not is_authenticated or not story.audience_users.filter(pk=requesting_user.pk).exists() or not GymFollow.objects.filter(user=requesting_user, gym=gym).exists():
            raise PermissionDeniedError("This moment is restricted to selected followers.")

    if is_post_share:
        root_post = story.root_source_post or story.source_post
        if not root_post:
            raise ResourceNotFoundError("Story not found.")
        get_post_detail_by_id(post_id=root_post.id, requesting_user=requesting_user, for_management=False)
        return story

    if is_staff_or_owner:
        return story

    if not Story.objects.filter(moment_audience_filter(requesting_user, gym=True), pk=story.pk).exists():
        raise PermissionDeniedError("This moment is restricted to its gym audience.")

    if story.privacy == StoryPrivacyEnum.PRIVATE:
        raise PermissionDeniedError("This story is private.")

    if story.privacy == StoryPrivacyEnum.MEMBERS_ONLY and not is_member:
        raise PermissionDeniedError("This story is restricted to gym members.")

    if story.privacy in (StoryPrivacyEnum.FOLLOWERS, StoryPrivacyEnum.ONLY_FOLLOWERS):
        is_follower = is_authenticated and GymFollow.objects.filter(user=requesting_user, gym=gym).exists()
        if not is_follower:
            raise PermissionDeniedError("This story is restricted to gym followers.")

    return story


def list_story_viewers(story_id, requesting_user: User) -> QuerySet[StoryView]:
    """
    Returns ordered StoryView queryset for a story. Only accessible to the story owner / gym managers.
    """
    story = get_story_detail(story_id, requesting_user=requesting_user, for_management=True)
    return (
        StoryView.objects.filter(story=story)
        .select_related("viewer_user", "viewer_user__profile")
        .order_by("-viewed_at")
    )


def list_story_replies(story_id, requesting_user: User) -> QuerySet[StoryReply]:
    """
    Retrieves replies / comments for a moment/story.
    - Story owner or managing gym staff: can view all replies for the moment.
    - Other users: can view their own replies to this moment.
    """
    story = get_story_detail(story_id=story_id, requesting_user=requesting_user, for_management=False)
    is_owner = False
    if requesting_user and getattr(requesting_user, "is_authenticated", False):
        if story.owner_type == StoryOwnerTypeEnum.USER and story.user_id == requesting_user.id:
            is_owner = True
        elif story.owner_type == StoryOwnerTypeEnum.GYM and story.gym_id:
            is_owner = has_gym_story_manage_permission(requesting_user, story.gym)
        elif requesting_user.is_superuser:
            is_owner = True

    qs = StoryReply.objects.filter(story=story).select_related("user", "user__profile", "gym")
    if not is_owner:
        if not requesting_user or not getattr(requesting_user, "is_authenticated", False):
            return StoryReply.objects.none()
        qs = qs.filter(user=requesting_user)

    return qs.order_by("-created_at")


def get_story_reply_detail(reply_id, requesting_user: User) -> StoryReply:
    """
    Retrieves a single StoryReply with permission checks.
    """
    try:
        reply_uuid = uuid.UUID(str(reply_id))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid reply ID.")

    reply = StoryReply.objects.filter(id=reply_uuid).select_related("story", "user", "gym").first()
    if not reply:
        raise ResourceNotFoundError("Reply not found.")

    is_author = requesting_user and (reply.user_id == requesting_user.id)
    is_story_owner = requesting_user and (reply.story.user_id == requesting_user.id)
    is_gym_manager = False
    if requesting_user and reply.story.owner_type == StoryOwnerTypeEnum.GYM and reply.story.gym_id:
        is_gym_manager = has_gym_story_manage_permission(requesting_user, reply.story.gym)

    if not (is_author or is_story_owner or is_gym_manager or (requesting_user and requesting_user.is_superuser)):
        raise PermissionDeniedError("You do not have permission to access this reply.")

    return reply


# Semantic Aliases
list_moment_viewers = list_story_viewers
list_moment_replies = list_story_replies
get_moment_reply_detail = get_story_reply_detail

