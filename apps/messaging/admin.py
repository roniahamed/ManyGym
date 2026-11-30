from django.contrib import admin
from apps.messaging.models import (
    UserDeviceKey,
    GymDeviceKey,
    UserE2EEBackup,
    UserPinSession,
    UserMessageBlock,
    Conversation,
    ConversationParticipant,
    EncryptedMessage,
    MessageDeliveryReceipt,
    MessageSearchToken,
)


@admin.register(UserDeviceKey)
class UserDeviceKeyAdmin(admin.ModelAdmin):
    list_display = ("user", "device_id", "algorithm", "is_active", "created_at")
    search_fields = ("user__email", "device_id")
    list_filter = ("algorithm", "is_active")


@admin.register(GymDeviceKey)
class GymDeviceKeyAdmin(admin.ModelAdmin):
    list_display = ("gym", "device_id", "algorithm", "is_active", "created_at")
    search_fields = ("gym__name", "device_id")
    list_filter = ("algorithm", "is_active")


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation_type", "user_a", "user_b", "gym_a", "gym_b", "last_message_at")
    list_filter = ("conversation_type",)
    search_fields = ("id", "user_a__email", "user_b__email", "gym_a__name", "gym_b__name")


@admin.register(ConversationParticipant)
class ConversationParticipantAdmin(admin.ModelAdmin):
    list_display = ("conversation", "participant_type", "user", "gym", "container", "unread_count", "last_read_at")
    list_filter = ("participant_type", "container")


@admin.register(EncryptedMessage)
class EncryptedMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "sender_type", "sender_user", "sender_gym", "is_encrypted", "delivery_status", "sent_at")
    list_filter = ("sender_type", "is_encrypted", "delivery_status")
    search_fields = ("id", "sender_user__email", "sender_gym__name")


@admin.register(MessageDeliveryReceipt)
class MessageDeliveryReceiptAdmin(admin.ModelAdmin):
    list_display = ("message", "user", "gym", "status", "timestamp")
    list_filter = ("status",)


@admin.register(UserE2EEBackup)
class UserE2EEBackupAdmin(admin.ModelAdmin):
    list_display = ("user", "secret_type", "key_version", "failed_attempts", "is_active", "last_restored_at")
    search_fields = ("user__email", "backup_key_fingerprint")
    list_filter = ("secret_type", "is_active")


@admin.register(MessageSearchToken)
class MessageSearchTokenAdmin(admin.ModelAdmin):
    list_display = ("message", "conversation", "owner_user", "owner_gym", "created_at")
    search_fields = ("token_hash", "conversation__id")


@admin.register(UserPinSession)
class UserPinSessionAdmin(admin.ModelAdmin):
    list_display = ("user", "session_key", "device_id", "activated_at", "expires_at", "is_active")
    search_fields = ("user__email", "session_key", "device_id")
    list_filter = ("is_active",)


@admin.register(UserMessageBlock)
class UserMessageBlockAdmin(admin.ModelAdmin):
    list_display = ("blocker", "blocked_user", "created_at")
    search_fields = ("blocker__email", "blocked_user__email")
