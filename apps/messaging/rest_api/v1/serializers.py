"""
Serializers for End-to-End Encrypted (E2EE) Messaging.
Provides input validation, payload shaping, and response representations.
"""

import base64
import json
import uuid
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.messaging.models import (
    Conversation,
    ConversationParticipant,
    EncryptedMessage,
    UserE2EEBackup,
    UserMessageBlock,
)
from common.enums import (
    ConversationContainerEnum,
    ConversationTypeEnum,
    MessageSenderTypeEnum,
    UserStatus,
)


def _is_user_deactivated(user_obj) -> bool:
    """Checks whether a User is deactivated without triggering extra queries when settings are preloaded."""
    if not user_obj:
        return False
    if getattr(user_obj, "status", None) == UserStatus.DEACTIVATED:
        return True
    setting = getattr(user_obj, "settings", None)
    return bool(getattr(setting, "is_deactivated", False))


class StrictCharField(serializers.CharField):
    """
    Strict CharField preventing type coercion / juggling.
    Rejects integers, booleans, floats, lists, and dicts where strings are expected.
    """
    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("Expected a string value, received unexpected data type.")
        return super().to_internal_value(data)


class StrictUUIDField(serializers.UUIDField):
    """
    Strict UUIDField preventing type coercion / juggling.
    Requires string or uuid.UUID input and rejects raw integers, booleans, or lists.
    """
    def to_internal_value(self, data):
        if not isinstance(data, (str, uuid.UUID)):
            raise serializers.ValidationError("Expected a valid UUID string, received unexpected data type.")
        return super().to_internal_value(data)


class StrictBooleanField(serializers.BooleanField):
    """Rejects non-boolean types if strict bool is required."""
    def to_internal_value(self, data):
        if not isinstance(data, bool):
            raise serializers.ValidationError("Expected a boolean value.")
        return super().to_internal_value(data)


class StrictIntegerField(serializers.IntegerField):
    """Rejects booleans, strings, lists, and dicts where an integer is expected."""
    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            raise serializers.ValidationError("Expected an integer value.")
        return super().to_internal_value(data)


class UserDeviceKeyRegisterSerializer(serializers.Serializer):
    device_id = StrictCharField(max_length=100, allow_blank=False)
    device_name = StrictCharField(max_length=150, required=False, allow_blank=True, default="")
    identity_key = StrictCharField(allow_blank=False)
    signed_prekey = StrictCharField(allow_blank=False)
    signed_prekey_signature = StrictCharField(required=False, allow_blank=True, default="")
    one_time_prekeys = serializers.ListField(
        child=StrictCharField(allow_blank=False),
        required=False,
        default=list,
    )


class GymDeviceKeyRegisterSerializer(serializers.Serializer):
    gym_id = StrictUUIDField()
    device_id = StrictCharField(max_length=100, allow_blank=False)
    device_name = StrictCharField(max_length=150, required=False, allow_blank=True, default="")
    identity_key = StrictCharField(allow_blank=False)
    signed_prekey = StrictCharField(allow_blank=False)
    signed_prekey_signature = StrictCharField(required=False, allow_blank=True, default="")
    one_time_prekeys = serializers.ListField(
        child=StrictCharField(allow_blank=False),
        required=False,
        default=list,
    )


class PublicKeyBundleSerializer(serializers.Serializer):
    device_id = serializers.CharField()
    device_name = serializers.CharField()
    algorithm = serializers.CharField()
    identity_key = serializers.CharField()
    signed_prekey = serializers.CharField()
    signed_prekey_signature = serializers.CharField()
    one_time_prekeys = serializers.ListField(child=serializers.CharField())


class ConversationParticipantSerializer(serializers.ModelSerializer):
    user_email = serializers.SerializerMethodField()
    user_full_name = serializers.SerializerMethodField()
    user_id = serializers.UUIDField(source="user.id", read_only=True)
    profile_id = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()
    is_deactivated = serializers.SerializerMethodField()
    gym_name = serializers.CharField(source="gym.name", read_only=True)

    class Meta:
        model = ConversationParticipant
        fields = [
            "id",
            "participant_type",
            "user",
            "user_id",
            "profile_id",
            "user_email",
            "user_full_name",
            "avatar_url",
            "is_deactivated",
            "gym",
            "gym_name",
            "container",
            "is_archived",
            "unread_count",
            "last_read_at",
            "is_muted",
        ]

    @extend_schema_field(serializers.BooleanField())
    def get_is_deactivated(self, obj):
        return _is_user_deactivated(obj.user) if obj.user else False

    @extend_schema_field(serializers.EmailField(allow_null=True))
    def get_user_email(self, obj):
        if obj.user:
            if _is_user_deactivated(obj.user):
                return None
            return obj.user.email
        return None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_user_full_name(self, obj):
        if obj.user:
            if _is_user_deactivated(obj.user):
                return "Manygym user"
            return f"{obj.user.first_name} {obj.user.last_name}".strip()
        return None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_profile_id(self, obj):
        if obj.user:
            if _is_user_deactivated(obj.user):
                return None
            profile = getattr(obj.user, "profile", None)
            return profile.id if profile else None
        return None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_avatar_url(self, obj):
        if obj.user:
            if _is_user_deactivated(obj.user):
                return None
            profile = getattr(obj.user, "profile", None)
            return profile.avatar_url if profile else None
        return None


class ConversationListSerializer(serializers.ModelSerializer):
    participants = ConversationParticipantSerializer(many=True, read_only=True)
    other_party = serializers.SerializerMethodField()
    last_message_preview = serializers.SerializerMethodField()
    container = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    is_muted = serializers.SerializerMethodField()
    is_archived = serializers.SerializerMethodField()
    pin_locked = serializers.SerializerMethodField()
    can_send_message = serializers.SerializerMethodField()
    can_view_profile = serializers.SerializerMethodField()
    is_blocked_by_me = serializers.SerializerMethodField()
    is_message_blocked_by_me = serializers.SerializerMethodField()
    is_other_user_deactivated = serializers.SerializerMethodField()
    disabled_reason = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = [
            "id",
            "conversation_type",
            "user_a",
            "user_b",
            "gym_a",
            "gym_b",
            "participants",
            "other_party",
            "container",
            "unread_count",
            "is_muted",
            "is_archived",
            "pin_locked",
            "can_send_message",
            "can_view_profile",
            "is_blocked_by_me",
            "is_message_blocked_by_me",
            "is_other_user_deactivated",
            "disabled_reason",
            "last_message_at",
            "last_message_preview",
            "created_at",
        ]

    def _get_viewer_participant(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        gym = self.context.get("gym") or getattr(request, "gym", None)
        for p in obj.participants.all():
            if gym and p.gym_id == gym.id:
                return p
            if not gym and user and p.user_id == user.id:
                return p
        return None

    def _is_pin_locked(self, obj) -> bool:
        if obj.conversation_type != ConversationTypeEnum.USER_TO_USER:
            return False
        gym = self.context.get("gym") or getattr(self.context.get("request"), "gym", None)
        if gym:
            return False
        return not self.context.get("pin_session_active", True)

    def _get_other_user(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        gym = self.context.get("gym") or getattr(request, "gym", None)
        if obj.conversation_type == ConversationTypeEnum.USER_TO_USER and user and not gym:
            return obj.user_b if obj.user_a_id == user.id else obj.user_a
        if obj.conversation_type == ConversationTypeEnum.USER_TO_GYM and gym and obj.gym_a_id == gym.id:
            return obj.user_a
        return None

    def _get_ui_flags(self, obj):
        other_user = self._get_other_user(obj)
        gym = self.context.get("gym") or getattr(self.context.get("request"), "gym", None)
        if not other_user or gym:
            return {
                "is_deactivated": False,
                "is_blocked_by_me": False,
                "is_message_blocked_by_me": False,
                "can_send_message": True,
                "can_view_profile": True,
                "disabled_reason": None,
            }

        is_deactivated = _is_user_deactivated(other_user)
        blocked_ids = self.context.get("blocked_user_ids", set())
        msg_blocked_ids = self.context.get("message_blocked_user_ids", set())
        is_blocked_by_me = other_user.id in blocked_ids
        is_message_blocked_by_me = other_user.id in msg_blocked_ids

        if is_deactivated:
            return {
                "is_deactivated": True,
                "is_blocked_by_me": is_blocked_by_me,
                "is_message_blocked_by_me": is_message_blocked_by_me,
                "can_send_message": False,
                "can_view_profile": False,
                "disabled_reason": "You can’t send messages to this user right now.",
            }
        if is_blocked_by_me:
            return {
                "is_deactivated": False,
                "is_blocked_by_me": True,
                "is_message_blocked_by_me": is_message_blocked_by_me,
                "can_send_message": False,
                "can_view_profile": True,
                "disabled_reason": "You have blocked this person. Click here to unblock.",
            }
        return {
            "is_deactivated": False,
            "is_blocked_by_me": False,
            "is_message_blocked_by_me": is_message_blocked_by_me,
            "can_send_message": True,
            "can_view_profile": True,
            "disabled_reason": None,
        }

    @extend_schema_field(serializers.CharField())
    def get_container(self, obj):
        p = self._get_viewer_participant(obj)
        return p.container if p else ConversationContainerEnum.INBOX

    @extend_schema_field(serializers.IntegerField())
    def get_unread_count(self, obj):
        if self._is_pin_locked(obj):
            return 0
        p = self._get_viewer_participant(obj)
        return p.unread_count if p else 0

    @extend_schema_field(serializers.BooleanField())
    def get_is_muted(self, obj):
        p = self._get_viewer_participant(obj)
        return bool(p.is_muted) if p else False

    @extend_schema_field(serializers.BooleanField())
    def get_is_archived(self, obj):
        p = self._get_viewer_participant(obj)
        return bool(p.is_archived) if p else False

    @extend_schema_field(serializers.BooleanField())
    def get_pin_locked(self, obj):
        return self._is_pin_locked(obj)

    @extend_schema_field(serializers.BooleanField())
    def get_can_send_message(self, obj):
        return self._get_ui_flags(obj)["can_send_message"]

    @extend_schema_field(serializers.BooleanField())
    def get_can_view_profile(self, obj):
        return self._get_ui_flags(obj)["can_view_profile"]

    @extend_schema_field(serializers.BooleanField())
    def get_is_blocked_by_me(self, obj):
        return self._get_ui_flags(obj)["is_blocked_by_me"]

    @extend_schema_field(serializers.BooleanField())
    def get_is_message_blocked_by_me(self, obj):
        return self._get_ui_flags(obj)["is_message_blocked_by_me"]

    @extend_schema_field(serializers.BooleanField())
    def get_is_other_user_deactivated(self, obj):
        return self._get_ui_flags(obj)["is_deactivated"]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_disabled_reason(self, obj):
        return self._get_ui_flags(obj)["disabled_reason"]

    @extend_schema_field(serializers.CharField())
    def get_last_message_preview(self, obj):
        if self._is_pin_locked(obj):
            return "🔒 Enter Pin Code to view messages"
        return obj.last_message_preview

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_other_party(self, obj):
        """Helper for frontend UI displaying the other entity's name, type, and interaction state."""
        request = self.context.get("request")
        user = getattr(request, "user", None)
        gym = self.context.get("gym") or getattr(request, "gym", None)

        if obj.conversation_type == ConversationTypeEnum.USER_TO_USER and user:
            other_user = obj.user_b if obj.user_a_id == user.id else obj.user_a
            if other_user:
                flags = self._get_ui_flags(obj)
                if flags["is_deactivated"]:
                    return {
                        "type": "user",
                        "id": str(other_user.id),
                        "user_id": str(other_user.id),
                        "profile_id": None,
                        "avatar_url": None,
                        "name": "Manygym user",
                        "email": None,
                        "is_deactivated": True,
                        "can_view_profile": False,
                        "can_send_message": False,
                        "is_blocked_by_me": flags["is_blocked_by_me"],
                        "is_message_blocked_by_me": flags["is_message_blocked_by_me"],
                        "disabled_reason": flags["disabled_reason"],
                    }
                profile = getattr(other_user, "profile", None)
                return {
                    "type": "user",
                    "id": str(other_user.id),
                    "user_id": str(other_user.id),
                    "profile_id": str(profile.id) if profile else None,
                    "avatar_url": profile.avatar_url if profile else None,
                    "name": f"{other_user.first_name} {other_user.last_name}".strip(),
                    "email": other_user.email,
                    "is_deactivated": False,
                    "can_view_profile": flags["can_view_profile"],
                    "can_send_message": flags["can_send_message"],
                    "is_blocked_by_me": flags["is_blocked_by_me"],
                    "is_message_blocked_by_me": flags["is_message_blocked_by_me"],
                    "disabled_reason": flags["disabled_reason"],
                }
        elif obj.conversation_type == ConversationTypeEnum.USER_TO_GYM:
            if gym and obj.gym_a_id == gym.id:
                other_user = obj.user_a
                if _is_user_deactivated(other_user):
                    return {
                        "type": "user",
                        "id": str(other_user.id),
                        "user_id": str(other_user.id),
                        "profile_id": None,
                        "avatar_url": None,
                        "name": "Manygym user",
                        "email": None,
                        "is_deactivated": True,
                        "can_view_profile": False,
                        "can_send_message": False,
                        "disabled_reason": "You can’t send messages to this user right now.",
                    }
                profile = getattr(other_user, "profile", None)
                return {
                    "type": "user",
                    "id": str(other_user.id),
                    "user_id": str(other_user.id),
                    "profile_id": str(profile.id) if profile else None,
                    "avatar_url": profile.avatar_url if profile else None,
                    "name": f"{other_user.first_name} {other_user.last_name}".strip(),
                    "email": other_user.email,
                    "is_deactivated": False,
                    "can_view_profile": True,
                    "can_send_message": True,
                    "disabled_reason": None,
                }
            else:
                return {
                    "type": "gym",
                    "id": str(obj.gym_a.id),
                    "name": obj.gym_a.name,
                    "profile_picture_url": obj.gym_a.profile_picture_url,
                    "can_view_profile": True,
                    "can_send_message": True,
                }
        elif obj.conversation_type == ConversationTypeEnum.GYM_TO_GYM and gym:
            other_gym = obj.gym_b if obj.gym_a_id == gym.id else obj.gym_a
            if other_gym:
                return {
                    "type": "gym",
                    "id": str(other_gym.id),
                    "name": other_gym.name,
                    "profile_picture_url": other_gym.profile_picture_url,
                    "can_view_profile": True,
                    "can_send_message": True,
                }
        return None


class ConversationCreateSerializer(serializers.Serializer):
    conversation_type = StrictCharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Optional: 'user_to_user', 'user_to_gym', 'gym_to_user', 'gym_to_gym'. Auto-detected if omitted.",
    )
    target_user_id = StrictUUIDField(required=False, allow_null=True)
    target_gym_id = StrictUUIDField(required=False, allow_null=True)
    source_gym_id = StrictUUIDField(required=False, allow_null=True)

    def validate_conversation_type(self, value):
        if not value:
            return ""
        val = value.strip().lower()
        if val in ("user_to_gym", "gym_to_user"):
            return ConversationTypeEnum.USER_TO_GYM
        if val in ("user_to_user", "gym_to_gym"):
            return val
        raise serializers.ValidationError(f"Invalid conversation_type '{value}'.")


class ConversationMoveContainerSerializer(serializers.Serializer):
    container = StrictCharField(
        allow_blank=False,
        help_text="Target container: 'inbox', 'archived', or 'spam'. ('requests' cannot be chosen manually.)",
    )

    def validate_container(self, value):
        val = value.strip().lower()
        if val == ConversationContainerEnum.REQUESTS:
            raise serializers.ValidationError("Conversations cannot be manually transferred to the Requests container.")
        if val not in {
            ConversationContainerEnum.INBOX,
            ConversationContainerEnum.ARCHIVED,
            ConversationContainerEnum.SPAM,
        }:
            raise serializers.ValidationError("Container must be 'inbox', 'archived', or 'spam'.")
        return val


class UserMessageBlockCreateSerializer(serializers.Serializer):
    user_id = StrictUUIDField()


class UserMessageBlockSerializer(serializers.ModelSerializer):
    blocked_user_id = serializers.UUIDField(source="blocked_user.id", read_only=True)
    email = serializers.EmailField(source="blocked_user.email", read_only=True)
    first_name = serializers.CharField(source="blocked_user.first_name", read_only=True)
    last_name = serializers.CharField(source="blocked_user.last_name", read_only=True)
    full_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = UserMessageBlock
        fields = [
            "id",
            "blocked_user_id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "avatar_url",
            "created_at",
        ]

    @extend_schema_field(serializers.CharField())
    def get_full_name(self, obj):
        return f"{obj.blocked_user.first_name} {obj.blocked_user.last_name}".strip()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_avatar_url(self, obj):
        profile = getattr(obj.blocked_user, "profile", None)
        return profile.avatar_url if profile else None


class SendMessageSerializer(serializers.Serializer):
    message = StrictCharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Plaintext message body (allowed only for non-E2EE Gym conversations).",
    )
    plaintext = StrictCharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Alias for 'message' (allowed only for non-E2EE Gym conversations).",
    )
    ciphertext = StrictCharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Base64 ciphertext string (required for Personal E2EE chats).",
    )
    nonce = StrictCharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="Base64 nonce / IV (required for Personal E2EE chats).",
    )
    ephemeral_public_key = StrictCharField(required=False, allow_blank=True, default="")
    recipient_key_fingerprint = StrictCharField(required=False, allow_blank=True, default="")
    sender_device_id = StrictCharField(max_length=100, required=False, allow_blank=True, default="")
    encrypted_keys = serializers.DictField(required=False, default=dict)
    sender_type = serializers.ChoiceField(
        choices=MessageSenderTypeEnum.choices,
        default=MessageSenderTypeEnum.USER,
    )
    sender_gym_id = StrictUUIDField(required=False, allow_null=True)
    search_tokens = serializers.ListField(
        child=StrictCharField(max_length=128, allow_blank=False),
        required=False,
        default=list,
        max_length=200,
        help_text="Optional blinded HMAC-SHA256 keyword tokens for the sender's E2EE chat search.",
    )
    shared_search_tokens = serializers.ListField(
        child=StrictCharField(max_length=128, allow_blank=False),
        required=False,
        default=list,
        max_length=200,
        help_text="Optional blinded HMAC-SHA256 keyword tokens derived from a shared conversation search key.",
    )

    def validate(self, attrs):
        has_cipher = bool((attrs.get("ciphertext") or "").strip()) and bool((attrs.get("nonce") or "").strip())
        has_plain = bool((attrs.get("message") or attrs.get("plaintext") or "").strip())
        if not has_cipher and not has_plain:
            raise serializers.ValidationError(
                "Provide either encrypted ('ciphertext' and 'nonce') or 'message' payload."
            )
        return attrs


class EncryptedMessageSerializer(serializers.ModelSerializer):
    moment_preview = serializers.SerializerMethodField()

    def get_moment_preview(self, obj):
        from django.urls import Resolver404, resolve
        from urllib.parse import urlsplit
        from apps.stories.selectors import list_active_stories
        from apps.stories.rest_api.v1.serializers import StorySerializer

        request = self.context.get("request")
        if obj.is_encrypted or not request:
            return None
        for word in (obj.plaintext or "").split():
            if "/api/v1/moments/" not in word and "/api/v1/stories/" not in word:
                continue
            try:
                link = urlsplit(word)
                if link.netloc and link.netloc.lower() != request.get_host().lower():
                    continue
                if link.scheme and link.scheme not in ("http", "https"):
                    continue
                route = resolve(link.path)
            except (ValueError, Resolver404):
                continue
            if route.url_name not in ("moment-container-detail", "moment-gym-detail", "story-detail"):
                continue
            story = list_active_stories(request.user, user_id=route.kwargs.get("user_id"), gym_id=route.kwargs.get("gym_id")).filter(
                pk=route.kwargs["story_id"]
            ).first()
            if story:
                data = StorySerializer(story, context=self.context).data
                return {key: data[key] for key in (
                    "id", "moment_url", "container_url", "media_type", "media_url",
                    "thumbnail_url", "caption", "expires_at",
                )}
        return None

    sender_gym_name = serializers.CharField(source="sender_gym.name", read_only=True)
    sender_user_full_name = serializers.SerializerMethodField()
    message = serializers.SerializerMethodField()

    class Meta:
        model = EncryptedMessage
        fields = [
            "id",
            "conversation_id",
            "sender_type",
            "sender_user_id",
            "sender_user_full_name",
            "sender_gym_id",
            "sender_gym_name",
            "sender_device_id",
            "is_encrypted",
            "message",
            "moment_preview",
            "ciphertext",
            "nonce",
            "ephemeral_public_key",
            "recipient_key_fingerprint",
            "encrypted_keys",
            "delivery_status",
            "sent_at",
            "delivered_at",
            "read_at",
        ]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_sender_user_full_name(self, obj):
        if obj.sender_user:
            if _is_user_deactivated(obj.sender_user):
                return "Manygym user"
            return f"{obj.sender_user.first_name} {obj.sender_user.last_name}".strip()
        return None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_message(self, obj):
        if obj.nonce == "moment_reply":
            try:
                payload = json.loads(base64.b64decode(obj.ciphertext, validate=True))
            except (ValueError, UnicodeError, RecursionError):
                return None
            if isinstance(payload, dict) and isinstance(payload.get("message"), str):
                return payload["message"]
        if not obj.is_encrypted:
            return obj.plaintext
        return None


class MarkReadSerializer(serializers.Serializer):
    gym_id = StrictUUIDField(required=False, allow_null=True)
    up_to_message_id = StrictUUIDField(required=False, allow_null=True)


class PeopleSearchResultSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    profile_id = serializers.UUIDField(allow_null=True)
    email = serializers.EmailField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    full_name = serializers.CharField()
    avatar_url = serializers.CharField(allow_null=True)
    is_private = serializers.BooleanField()
    is_following = serializers.BooleanField()
    is_follower = serializers.BooleanField()
    relationship = serializers.ChoiceField(choices=["mutual", "following", "follower"])
    can_message = serializers.BooleanField()
    conversation_id = serializers.UUIDField(allow_null=True)
    has_e2ee_keys = serializers.BooleanField()


def _validate_five_digit_pin(value: str, field_label: str = "Pin Code") -> str:
    if not value:
        return ""
    if not value.isdigit() or len(value) != 5:
        raise serializers.ValidationError(f"{field_label} must be a 5-digit number (e.g., '12345').")
    return value


class UserE2EEBackupSetSerializer(serializers.Serializer):
    pin_code = StrictCharField(
        max_length=5,
        required=False,
        allow_blank=True,
        default="",
        help_text="5-digit numeric Pin Code (e.g. '12345').",
    )
    recovery_code = StrictCharField(
        max_length=5,
        required=False,
        allow_blank=True,
        default="",
        help_text="Backward-compatible alias for 'pin_code'.",
    )
    device_id = StrictCharField(max_length=100, required=False, allow_blank=True, default="")
    backup_public_key = StrictCharField(required=False, allow_blank=True, default="")
    encrypted_key_bundle = StrictCharField(required=False, allow_blank=True, default="")
    nonce = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    salt = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    kdf_algorithm = StrictCharField(max_length=32, required=False, default="pbkdf2_sha256")
    kdf_iterations = StrictIntegerField(required=False, default=310000, min_value=10000, max_value=5000000)
    cipher_algorithm = StrictCharField(max_length=32, required=False, default="chacha20_poly1305")
    secret_type = serializers.ChoiceField(
        choices=UserE2EEBackup.SECRET_TYPE_CHOICES,
        required=False,
        default=UserE2EEBackup.SECRET_TYPE_PIN,
    )
    pin_length = StrictIntegerField(required=False, default=5, min_value=5, max_value=5)
    auth_proof = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    recovery_encrypted_bundle = StrictCharField(required=False, allow_blank=True, default="")
    recovery_nonce = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    recovery_salt = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    max_attempts = StrictIntegerField(required=False, default=10, min_value=3, max_value=20)

    def validate_pin_code(self, value):
        return _validate_five_digit_pin(value, "Pin Code")

    def validate_recovery_code(self, value):
        return _validate_five_digit_pin(value, "Pin Code")

    def validate(self, attrs):
        has_code = bool(attrs.get("pin_code") or attrs.get("recovery_code"))
        has_bundle = all(
            bool(attrs.get(f))
            for f in ("backup_public_key", "encrypted_key_bundle", "nonce", "salt")
        )
        if not has_code and not has_bundle:
            raise serializers.ValidationError(
                "Provide either a 5-digit 'pin_code' or complete encrypted backup bundle fields "
                "('backup_public_key', 'encrypted_key_bundle', 'nonce', 'salt')."
            )
        return attrs


class UserE2EEBackupRestoreSerializer(serializers.Serializer):
    pin_code = StrictCharField(
        max_length=5,
        required=False,
        allow_blank=True,
        default="",
        help_text="5-digit numeric Pin Code (e.g. '12345').",
    )
    recovery_code = StrictCharField(
        max_length=5,
        required=False,
        allow_blank=True,
        default="",
        help_text="Backward-compatible alias for 'pin_code'.",
    )
    auth_proof = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    success = StrictBooleanField(required=False, allow_null=True, default=None)
    use_recovery = StrictBooleanField(required=False, default=False)
    # Optional new-device key registration fields to complete restore/activation in 1 request
    device_id = StrictCharField(max_length=100, required=False, allow_blank=True, default="")
    device_name = StrictCharField(max_length=150, required=False, allow_blank=True, default="")
    identity_key = StrictCharField(required=False, allow_blank=True, default="")
    signed_prekey = StrictCharField(required=False, allow_blank=True, default="")
    signed_prekey_signature = StrictCharField(required=False, allow_blank=True, default="")
    one_time_prekeys = serializers.ListField(
        child=StrictCharField(allow_blank=False),
        required=False,
        default=list,
    )

    def validate_pin_code(self, value):
        return _validate_five_digit_pin(value, "Pin Code")

    def validate_recovery_code(self, value):
        return _validate_five_digit_pin(value, "Pin Code")


class UserE2EEBackupChangeCodeSerializer(serializers.Serializer):
    current_pin_code = StrictCharField(max_length=5, required=False, allow_blank=True, default="")
    new_pin_code = StrictCharField(max_length=5, required=False, allow_blank=True, default="")
    current_recovery_code = StrictCharField(max_length=5, required=False, allow_blank=True, default="")
    new_recovery_code = StrictCharField(max_length=5, required=False, allow_blank=True, default="")
    current_auth_proof = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    new_auth_proof = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    encrypted_key_bundle = StrictCharField(required=False, allow_blank=True, default="")
    nonce = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    salt = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    kdf_algorithm = StrictCharField(max_length=32, required=False, default="pbkdf2_sha256")
    kdf_iterations = StrictIntegerField(required=False, default=310000, min_value=10000, max_value=5000000)
    cipher_algorithm = StrictCharField(max_length=32, required=False, default="chacha20_poly1305")
    secret_type = serializers.ChoiceField(
        choices=UserE2EEBackup.SECRET_TYPE_CHOICES,
        required=False,
        allow_null=True,
        default=None,
    )
    backup_public_key = StrictCharField(required=False, allow_blank=True, default="")


class UserPinCodeVerifyResetOTPSerializer(serializers.Serializer):
    otp_code = StrictCharField(max_length=10, allow_blank=False)


class UserPinCodeResetSerializer(serializers.Serializer):
    otp_code = StrictCharField(max_length=10, allow_blank=False)
    new_pin_code = StrictCharField(
        max_length=5,
        required=False,
        allow_blank=True,
        default="",
        help_text="New 5-digit numeric Pin Code (e.g. '12345').",
    )
    pin_code = StrictCharField(
        max_length=5,
        required=False,
        allow_blank=True,
        default="",
        help_text="Alias for 'new_pin_code'.",
    )
    device_id = StrictCharField(max_length=100, required=False, allow_blank=True, default="")
    backup_public_key = StrictCharField(required=False, allow_blank=True, default="")
    encrypted_key_bundle = StrictCharField(required=False, allow_blank=True, default="")
    nonce = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    salt = StrictCharField(max_length=255, required=False, allow_blank=True, default="")
    kdf_algorithm = StrictCharField(max_length=32, required=False, default="pbkdf2_sha256")
    kdf_iterations = StrictIntegerField(required=False, default=310000, min_value=10000, max_value=5000000)
    cipher_algorithm = StrictCharField(max_length=32, required=False, default="chacha20_poly1305")
    auth_proof = StrictCharField(max_length=255, required=False, allow_blank=True, default="")

    def validate_new_pin_code(self, value):
        return _validate_five_digit_pin(value, "New Pin Code")

    def validate_pin_code(self, value):
        return _validate_five_digit_pin(value, "Pin Code")

    def validate(self, attrs):
        has_pin = bool(attrs.get("new_pin_code") or attrs.get("pin_code"))
        has_bundle = all(
            bool(attrs.get(f))
            for f in ("backup_public_key", "encrypted_key_bundle", "nonce", "salt")
        )
        if not has_pin and not has_bundle:
            raise serializers.ValidationError(
                "Provide either a 5-digit 'new_pin_code' or complete encrypted backup bundle fields."
            )
        return attrs


class ChatHistorySearchSerializer(serializers.Serializer):
    tokens = serializers.ListField(
        child=StrictCharField(max_length=128, allow_blank=False),
        required=False,
        default=list,
        max_length=20,
    )
    q = StrictCharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="Plaintext keyword search for non-E2EE Gym conversations.",
    )
    match_mode = serializers.ChoiceField(choices=["all", "any"], required=False, default="all")
    conversation_id = StrictUUIDField(required=False, allow_null=True, default=None)
    gym_id = StrictUUIDField(required=False, allow_null=True, default=None)
    limit = StrictIntegerField(required=False, default=20, min_value=1, max_value=50)
    matches_per_chat = StrictIntegerField(required=False, default=5, min_value=1, max_value=20)

    def validate(self, attrs):
        if not attrs.get("tokens") and not (attrs.get("q") or "").strip():
            raise serializers.ValidationError("Provide either blinded 'tokens' or plaintext keyword 'q'.")
        return attrs


class MessageSearchIndexItemSerializer(serializers.Serializer):
    message_id = StrictUUIDField()
    tokens = serializers.ListField(
        child=StrictCharField(max_length=128, allow_blank=False),
        min_length=1,
        max_length=200,
    )


class MessageSearchIndexBatchSerializer(serializers.Serializer):
    gym_id = StrictUUIDField(required=False, allow_null=True, default=None)
    items = serializers.ListField(
        child=MessageSearchIndexItemSerializer(),
        min_length=1,
        max_length=100,
    )
