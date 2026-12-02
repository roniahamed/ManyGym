from django.urls import path
from apps.messaging.rest_api.v1.views import (
    UserDeviceKeyRegisterView,
    GymDeviceKeyRegisterView,
    UserPublicKeyBundleView,
    GymPublicKeyBundleView,
    UserE2EEBackupStatusView,
    UserE2EEBackupView,
    UserE2EEBackupRestoreView,
    UserE2EEBackupChangeCodeView,
    UserPinCodeForgotView,
    UserPinCodeVerifyResetOTPView,
    UserPinCodeResetView,
    ConversationListCreateView,
    ConversationDetailView,
    ConversationMoveContainerView,
    ConversationAcceptRequestView,
    UnreadConversationsCountView,
    UserMessageBlockListCreateView,
    UserMessageBlockDetailView,
    ConversationBlockMessagesView,
    FindPeopleToMessageView,
    ConversationMessagesView,
    ConversationMarkReadView,
    ChatHistorySearchView,
    ChatSearchIndexView,
)

urlpatterns = [
    # E2EE Public Key Registry & 5-Digit Pin Code Backup
    path("keys/register/", UserDeviceKeyRegisterView.as_view(), name="user-key-register"),
    path("keys/gym/register/", GymDeviceKeyRegisterView.as_view(), name="gym-key-register"),
    path("keys/user/<uuid:user_id>/", UserPublicKeyBundleView.as_view(), name="user-key-bundle"),
    path("keys/gym/<uuid:gym_id>/", GymPublicKeyBundleView.as_view(), name="gym-key-bundle"),
    # Personal E2EE Pin Code Backup & 30-Day Session (Personal profiles only)
    path("keys/backup/status/", UserE2EEBackupStatusView.as_view(), name="user-e2ee-backup-status"),
    path("keys/backup/", UserE2EEBackupView.as_view(), name="user-e2ee-backup"),
    path("keys/backup/restore/", UserE2EEBackupRestoreView.as_view(), name="user-e2ee-backup-restore"),
    path("keys/backup/verify-pin/", UserE2EEBackupRestoreView.as_view(), name="user-e2ee-backup-verify-pin"),
    path("keys/backup/change-code/", UserE2EEBackupChangeCodeView.as_view(), name="user-e2ee-backup-change-code"),
    # Forgot Pin Code (Mail OTP Reset)
    path("keys/backup/forgot-pin/", UserPinCodeForgotView.as_view(), name="user-pin-forgot"),
    path("keys/backup/verify-reset-otp/", UserPinCodeVerifyResetOTPView.as_view(), name="user-pin-verify-reset-otp"),
    path("keys/backup/reset-pin/", UserPinCodeResetView.as_view(), name="user-pin-reset"),

    # Find People to Message (Follows + Followers only, for offcanvas/modal)
    path("people/search/", FindPeopleToMessageView.as_view(), name="messaging-people-search"),

    # Unread Conversations Badge Count (Browser Tab / Message Menu Icon)
    path("unread-count/", UnreadConversationsCountView.as_view(), name="messaging-unread-count"),

    # Block on Getting Messages (Message-Only Block)
    path("message-blocks/", UserMessageBlockListCreateView.as_view(), name="messaging-block-list-create"),
    path("message-blocks/<uuid:user_id>/", UserMessageBlockDetailView.as_view(), name="messaging-block-detail"),

    # Conversations, Containers & Message History
    path("conversations/", ConversationListCreateView.as_view(), name="conversation-list-create"),
    path("conversations/<uuid:conversation_id>/", ConversationDetailView.as_view(), name="conversation-detail"),
    path("conversations/<uuid:conversation_id>/move/", ConversationMoveContainerView.as_view(), name="conversation-move"),
    path("conversations/<uuid:conversation_id>/container/", ConversationMoveContainerView.as_view(), name="conversation-container"),
    path("conversations/<uuid:conversation_id>/accept-request/", ConversationAcceptRequestView.as_view(), name="conversation-accept-request"),
    path("conversations/<uuid:conversation_id>/block-messages/", ConversationBlockMessagesView.as_view(), name="conversation-block-messages"),
    path("conversations/<uuid:conversation_id>/messages/", ConversationMessagesView.as_view(), name="conversation-messages"),
    path("conversations/<uuid:conversation_id>/read/", ConversationMarkReadView.as_view(), name="conversation-mark-read"),

    # WhatsApp-style E2EE Chat History Search
    path("messages/search/", ChatHistorySearchView.as_view(), name="messaging-chat-search"),
    path("search/index/", ChatSearchIndexView.as_view(), name="messaging-chat-search-index"),
]
