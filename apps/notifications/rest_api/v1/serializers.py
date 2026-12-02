import uuid

from rest_framework import serializers

from apps.gyms.models import Gym
from apps.notifications.models import DeviceToken, Notification
from apps.users.models import User, UserFollowRequest
from apps.members.models import MemberRequest
from apps.posts.models import PostMentionRequest
from apps.notifications.preferences import CATEGORIES, CHANNEL_DEFAULTS
from common.enums import DevicePlatformEnum, NotificationTypeEnum
from common.serializers import StrictCharField


class NotificationFilterSerializer(serializers.Serializer):
    """
    Validates query parameters for listing in-app notifications.
    Ensures type safety for boolean filters, enum choices, and target entity coordinates.
    """
    is_read = serializers.BooleanField(
        required=False,
        default=None,
        allow_null=True,
        help_text="Filter by read status (true or false).",
    )
    notification_type = serializers.ChoiceField(
        choices=NotificationTypeEnum.choices,
        required=False,
        default=None,
        allow_blank=True,
        allow_null=True,
        help_text="Filter by notification type.",
    )
    type = serializers.ChoiceField(
        choices=NotificationTypeEnum.choices,
        required=False,
        default=None,
        allow_blank=True,
        allow_null=True,
        help_text="Alias for notification_type.",
    )
    target_type = serializers.CharField(
        max_length=50,
        required=False,
        allow_blank=True,
        default="",
        help_text="Filter by target resource entity type (e.g. 'post', 'comment', 'member_request').",
    )
    target_id = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
        help_text="Filter by target resource UUID or identifier.",
    )

    def validate(self, attrs):
        if attrs.get("type") and not attrs.get("notification_type"):
            attrs["notification_type"] = attrs["type"]
        return attrs


class DeviceTokenRegisterSerializer(serializers.Serializer):
    """Payload for registering or updating a client FCM device token."""
    token = StrictCharField(
        max_length=500,
        help_text="Unique FCM registration token string.",
    )
    device_id = StrictCharField(
        max_length=120,
        required=False,
        allow_blank=True,
        default="",
        help_text="Client hardware or UUID identifier for the device.",
    )
    device_name = StrictCharField(
        max_length=150,
        required=False,
        allow_blank=True,
        default="",
        help_text="Human-readable device model name (e.g. 'iPhone 15 Pro', 'Pixel 8').",
    )
    platform = serializers.ChoiceField(
        choices=DevicePlatformEnum.choices,
        default=DevicePlatformEnum.ANDROID,
        help_text="Client operating platform (android, ios, web).",
    )


class DeviceTokenUnregisterSerializer(serializers.Serializer):
    """Payload for deactivating an FCM device token."""
    token = StrictCharField(
        max_length=500,
        help_text="FCM registration token to unregister.",
    )


class DeviceTokenDetailSerializer(serializers.ModelSerializer):
    """Representation of an active or inactive client device token."""
    class Meta:
        model = DeviceToken
        fields = [
            "id",
            "device_id",
            "device_name",
            "platform",
            "is_active",
            "last_seen_at",
            "created_at",
        ]
        read_only_fields = fields


class NotificationActorSerializer(serializers.Serializer):
    """Representation of the user actor who triggered the notification."""
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.SerializerMethodField()
    profile_photo = serializers.SerializerMethodField()

    def get_full_name(self, obj: User) -> str:
        return f"{obj.first_name} {obj.last_name}".strip() or obj.email

    def get_profile_photo(self, obj: User) -> str:
        return getattr(getattr(obj, "profile", None), "avatar_url", "") or ""


class NotificationGymSerializer(serializers.Serializer):
    """Representation of a gym entity associated with the notification."""
    id = serializers.UUIDField()
    name = serializers.CharField()
    logo_url = serializers.SerializerMethodField()

    def get_logo_url(self, obj: Gym) -> str:
        logo = getattr(obj, "logo", None)
        if logo:
            try:
                return logo.url
            except Exception:
                return ""
        return ""



REQUEST_TYPES = {
    "follow_requested": (UserFollowRequest, "/api/v1/users/follow-requests", "accept", "reject"),
    "mention_requested": (PostMentionRequest, "/api/v1/posts/mention-requests", "approve", "decline"),
    "member_request": (MemberRequest, "/api/v1/members/requests", "accept", "reject"),
}


def request_statuses(items):
    statuses = {}
    for kind, (model, *_) in REQUEST_TYPES.items():
        ids = []
        for item in items:
            if item.notification_type == kind:
                try:
                    ids.append(uuid.UUID(str(item.target_id)))
                except ValueError:
                    continue
        for pk, state in model.objects.filter(pk__in=ids).values_list("pk", "status"):
            statuses[kind, str(pk)] = state
    return statuses


class PreferenceSerializer(serializers.Serializer):
    category = serializers.ChoiceField(choices=list(CATEGORIES))
    channel = serializers.ChoiceField(choices=list(CHANNEL_DEFAULTS))
    enabled = serializers.BooleanField()


class ReadVersionSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=1, default=1)


class NotificationDetailSerializer(serializers.ModelSerializer):
    """Complete detail representation of an in-app notification record."""
    actor = NotificationActorSerializer(read_only=True, allow_null=True)
    actor_gym = NotificationGymSerializer(read_only=True, allow_null=True)
    gym = NotificationGymSerializer(read_only=True, allow_null=True)

    actor_count = serializers.SerializerMethodField()
    request_status = serializers.SerializerMethodField()
    actions = serializers.SerializerMethodField()

    def get_actor_count(self, obj) -> int:
        if hasattr(obj, "distinct_actors"):
            return obj.distinct_actors
        return obj.events.exclude(actor=None).values("actor").distinct().count()

    def get_request_status(self, obj) -> str | None:
        if obj.notification_type not in REQUEST_TYPES:
            return None
        statuses = self.context.get("request_statuses")
        if statuses is None:
            statuses = request_statuses([obj])
        return statuses.get((obj.notification_type, obj.target_id), "unavailable")

    def get_actions(self, obj) -> dict[str, str]:
        if self.get_request_status(obj) != "pending":
            return {}
        _, base, accept, decline = REQUEST_TYPES[obj.notification_type]
        return {action: f"{base}/{obj.target_id}/{route}/"
                for action, route in ((accept, accept), ("decline", decline))}

    def to_representation(self, instance):
        result = super().to_representation(instance)
        if instance.notification_type == "post_liked":
            actor = result["actor"] or {}
            gym = result["actor_gym"] or {}
            name = gym.get("name") or actor.get("full_name") or "Someone"
            others = result["actor_count"] - 1
            suffix = "" if others <= 0 else f" and {others} other" + ("s" if others > 1 else "")
            result["title"] = result["body"] = f"{name}{suffix} liked your post"
        return result

    class Meta:
        model = Notification
        fields = [
            "id",
            "notification_type",
            "group_key", "version", "latest_activity_at", "actor_count", "request_status", "actions",
            "title",
            "body",
            "data",
            "target_type",
            "target_id",
            "action_url",
            "is_read",
            "read_at",
            "created_at",
            "actor",
            "actor_gym",
            "gym",
        ]
        read_only_fields = fields


class UnreadCountResponseSerializer(serializers.Serializer):
    """Response payload returning count of unread notifications."""
    unread_count = serializers.IntegerField(help_text="Total count of unread in-app notifications.")


class MarkAllReadResponseSerializer(serializers.Serializer):
    """Response payload confirming mark all read action."""
    marked_read_count = serializers.IntegerField(help_text="Number of notifications marked as read.")


class BatchMarkReadSerializer(serializers.Serializer):
    """Payload for marking multiple specific notifications as read."""
    versions = serializers.DictField(child=serializers.IntegerField(min_value=1), required=False)
    notification_ids = serializers.ListField(
        child=serializers.UUIDField(),
        allow_empty=False,
        max_length=100,
        help_text="List of notification UUIDs to mark as read (max 100).",
    )


class BatchMarkReadResponseSerializer(serializers.Serializer):
    """Response payload confirming batch mark read action."""
    marked_read_count = serializers.IntegerField(help_text="Number of specified notifications marked as read.")


class ClearReadResponseSerializer(serializers.Serializer):
    """Response payload for purging all read notifications."""
    deleted_count = serializers.IntegerField(help_text="Total count of purged read notifications.")


class NotificationPaginatedResponseSerializer(serializers.Serializer):
    """Paginated envelope response for in-app notifications matching API runtime schema."""
    count = serializers.IntegerField(help_text="Total count of notifications matching filter.", default=0)
    total_pages = serializers.IntegerField(help_text="Total number of pages.", default=1)
    current_page = serializers.IntegerField(help_text="Current active page.", default=1)
    next = serializers.CharField(allow_null=True, required=False, default=None, help_text="URL for next page.")
    previous = serializers.CharField(allow_null=True, required=False, default=None, help_text="URL for previous page.")
    results = NotificationDetailSerializer(many=True, help_text="List of notification items.")

