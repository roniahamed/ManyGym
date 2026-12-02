from datetime import timedelta
from unittest.mock import patch
import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.core import mail
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.authentication.services import issue_context_token
from apps.messaging.consumers import ChatConsumer
from apps.messaging.models import (
    Conversation,
    ConversationParticipant,
    EncryptedMessage,
    UserE2EEBackup,
    UserMessageBlock,
    UserPinSession,
)
from apps.messaging.services import get_or_create_user_to_user_conversation, send_encrypted_message
from apps.users.models import OTPVerification, User, UserBlockedUser, UserFollow, UserProfile
from common.enums import (
    ConversationContainerEnum,
    MessageSenderTypeEnum,
    TokenContextType,
    UserAudienceMessagingEnum,
    UserStatus,
)


def _client_for(user, device_id: str = "") -> APIClient:
    tokens = issue_context_token(user, context_type=TokenContextType.PERSONAL, device_id=device_id)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    return client


@pytest.fixture
def users_pair(db):
    alice = User.objects.create_user(
        email="alice_new@example.com",
        password="Password123!",
        first_name="Alice",
        last_name="One",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=alice, defaults={"avatar_url": "https://cdn.example.com/alice.jpg"})

    bob = User.objects.create_user(
        email="bob_new@example.com",
        password="Password123!",
        first_name="Bob",
        last_name="Two",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=bob, defaults={"avatar_url": "https://cdn.example.com/bob.jpg"})

    charlie = User.objects.create_user(
        email="charlie_new@example.com",
        password="Password123!",
        first_name="Charlie",
        last_name="Three",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=charlie, defaults={"avatar_url": "https://cdn.example.com/charlie.jpg"})
    return alice, bob, charlie


@pytest.mark.django_db
class TestPinCodeSetOnceSessionAndOtpReset:
    """Tests Pin Code set-once enforcement, 30-day session gating, pending backup, and Mail OTP reset."""

    def test_pin_code_set_once_and_forgot_pin_mail_otp_reset(
        self, users_pair, settings, django_capture_on_commit_callbacks
    ):
        alice, _, _ = users_pair
        settings.CELERY_TASK_ALWAYS_EAGER = True
        client_dev1 = _client_for(alice, device_id="dev-1")
        client_dev2 = _client_for(alice, device_id="dev-2")

        # 1. Set Pin Code once on dev-1
        res_set = client_dev1.post(
            "/api/v1/messaging/keys/backup/",
            {"pin_code": "12345", "kdf_iterations": 10000},
            format="json",
        )
        assert res_set.status_code == status.HTTP_200_OK
        assert res_set.data["pin_session_active"] is True
        assert res_set.data["pin_session_lifetime_days"] == 30

        # 2. Setting Pin Code a second time is rejected (can be set only once)
        res_dup = client_dev1.post(
            "/api/v1/messaging/keys/backup/",
            {"pin_code": "54321", "kdf_iterations": 10000},
            format="json",
        )
        assert res_dup.status_code == status.HTTP_409_CONFLICT

        # 3. Change-code endpoint is disabled
        res_chg = client_dev1.post(
            "/api/v1/messaging/keys/backup/change-code/",
            {"current_pin_code": "12345", "new_pin_code": "54321"},
            format="json",
        )
        assert res_chg.status_code == status.HTTP_400_BAD_REQUEST

        # 4. Status reflects can_set_pin=False and dev-2 requires PIN activation
        st1 = client_dev1.get("/api/v1/messaging/keys/backup/status/")
        assert st1.data["has_pin_code"] is True
        assert st1.data["can_set_pin"] is False
        assert st1.data["pin_session_active"] is True
        assert st1.data["pin_required"] is False

        st2 = client_dev2.get("/api/v1/messaging/keys/backup/status/")
        assert st2.data["has_pin_code"] is True
        assert st2.data["pin_session_active"] is False
        assert st2.data["pin_required"] is True

        # 5. Forgot Pin Code sends Mail OTP
        mail.outbox.clear()
        with django_capture_on_commit_callbacks(execute=True):
            forgot_res = client_dev2.post("/api/v1/messaging/keys/backup/forgot-pin/", {}, format="json")
            assert forgot_res.status_code == status.HTTP_200_OK
        assert len(mail.outbox) == 1
        assert "Pin Code" in mail.outbox[0].subject
        otp_record = OTPVerification.objects.filter(
            email=alice.email,
            purpose=OTPVerification.Purpose.PIN_CODE_RESET,
            is_used=False,
        ).first()
        assert otp_record is not None
        raw_otp = otp_record.otp_code

        # 6. Wrong OTP fails and tracks attempts; correct OTP verifies
        bad_verify = client_dev2.post(
            "/api/v1/messaging/keys/backup/verify-reset-otp/",
            {"otp_code": "000000"},
            format="json",
        )
        assert bad_verify.status_code == status.HTTP_400_BAD_REQUEST

        ok_verify = client_dev2.post(
            "/api/v1/messaging/keys/backup/verify-reset-otp/",
            {"otp_code": raw_otp},
            format="json",
        )
        assert ok_verify.status_code == status.HTTP_200_OK
        assert ok_verify.data["verified"] is True

        # 7. Reset Pin Code with Mail OTP -> sets new PIN, activates dev-2 session, invalidates dev-1 session
        reset_res = client_dev2.post(
            "/api/v1/messaging/keys/backup/reset-pin/",
            {"otp_code": raw_otp, "new_pin_code": "67890", "kdf_iterations": 10000},
            format="json",
        )
        assert reset_res.status_code == status.HTTP_200_OK
        assert reset_res.data["key_version"] == 2
        assert reset_res.data["pin_session_active"] is True

        # dev-1 was invalidated and must enter new PIN
        st1_after = client_dev1.get("/api/v1/messaging/keys/backup/status/")
        assert st1_after.data["pin_session_active"] is False
        assert st1_after.data["pin_required"] is True

        # Old PIN fails, new PIN works on dev-1
        assert client_dev1.post("/api/v1/messaging/keys/backup/verify-pin/", {"pin_code": "12345"}, format="json").status_code == 403
        assert client_dev1.post("/api/v1/messaging/keys/backup/verify-pin/", {"pin_code": "67890"}, format="json").status_code == 200

    def test_30_day_session_hides_messages_until_pin_activated_then_delivers_pending(self, users_pair):
        alice, bob, _ = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        UserFollow.objects.create(follower=bob, followed_user=alice)

        alice_client = _client_for(alice, device_id="alice-web")
        bob_dev1 = _client_for(bob, device_id="bob-phone")
        bob_dev2 = _client_for(bob, device_id="bob-laptop")

        # Bob sets PIN on bob-phone
        bob_dev1.post("/api/v1/messaging/keys/backup/", {"pin_code": "24680", "kdf_iterations": 10000}, format="json")

        # Alice initiates conversation and sends message while bob-laptop has NOT activated PIN
        conv = get_or_create_user_to_user_conversation(alice, bob)
        send_res = alice_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "c_pending_1==", "nonce": "n_1=="},
            format="json",
        )
        assert send_res.status_code == status.HTTP_201_CREATED

        # bob-laptop (PIN unactivated) sees NO messages, pin_locked=True, badge=0
        msgs_locked = bob_dev2.get(f"/api/v1/messaging/conversations/{conv.id}/messages/")
        assert msgs_locked.status_code == status.HTTP_200_OK
        assert msgs_locked.data == []

        conv_list_locked = bob_dev2.get("/api/v1/messaging/conversations/")
        assert conv_list_locked.data[0]["pin_locked"] is True
        assert conv_list_locked.data[0]["unread_count"] == 0
        assert "Pin Code" in conv_list_locked.data[0]["last_message_preview"]

        badge_locked = bob_dev2.get("/api/v1/messaging/unread-count/")
        assert badge_locked.data["unread_conversations_count"] == 0
        assert badge_locked.data["browser_tab_title"] == "Manygym"
        assert badge_locked.data["pin_locked"] is True

        # bob-laptop activates PIN -> pending incoming message comes immediately!
        verify_res = bob_dev2.post(
            "/api/v1/messaging/keys/backup/verify-pin/",
            {"pin_code": "24680"},
            format="json",
        )
        assert verify_res.status_code == status.HTTP_200_OK
        assert verify_res.data["pin_session_active"] is True

        msgs_unlocked = bob_dev2.get(f"/api/v1/messaging/conversations/{conv.id}/messages/")
        assert len(msgs_unlocked.data) == 1
        assert msgs_unlocked.data[0]["ciphertext"] == "c_pending_1=="

        badge_unlocked = bob_dev2.get("/api/v1/messaging/unread-count/")
        assert badge_unlocked.data["unread_conversations_count"] == 1
        assert badge_unlocked.data["browser_tab_title"] == "Manygym (1)"
        assert badge_unlocked.data["pin_locked"] is False

        # Simulate 30 days passing -> session expires -> messages hidden again until PIN re-activated
        sess_laptop = UserPinSession.objects.get(user=bob, session_key="device:bob-laptop")
        assert sess_laptop.expires_at - sess_laptop.activated_at == timedelta(days=30)
        sess_laptop.expires_at = timezone.now() - timedelta(minutes=1)
        sess_laptop.save()
        # Send another pending message while expired
        alice_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "c_pending_2==", "nonce": "n_2=="},
            format="json",
        )
        assert bob_dev2.get(f"/api/v1/messaging/conversations/{conv.id}/messages/").data == []

        # Re-activate PIN -> both old and new pending messages appear instantly
        bob_dev2.post("/api/v1/messaging/keys/backup/verify-pin/", {"pin_code": "24680"}, format="json")
        msgs_after_reactivate = bob_dev2.get(f"/api/v1/messaging/conversations/{conv.id}/messages/")
        assert len(msgs_after_reactivate.data) == 2

        # A page boundary can fall between two messages with the same timestamp.
        EncryptedMessage.objects.filter(conversation=conv).update(sent_at=timezone.now())
        history_url = f"/api/v1/messaging/conversations/{conv.id}/messages/"
        first = bob_dev2.get(history_url, {"limit": 1}).data[0]
        following = bob_dev2.get(history_url, {"after": first["id"]}).data
        assert {row["id"] for row in [first, *following]} == {row["id"] for row in msgs_after_reactivate.data}
        assert len(following) == 1


@pytest.mark.django_db
class TestContainersRequestsAndBadgeCount:
    """Tests Archived/Spam/Requests containers, notification suppression, who_can_message=everyone, and badge count."""

    def test_containers_transfer_rules_and_notification_suppression(self, users_pair):
        alice, bob, charlie = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        UserFollow.objects.create(follower=bob, followed_user=alice)
        UserFollow.objects.create(follower=alice, followed_user=charlie)
        UserFollow.objects.create(follower=charlie, followed_user=alice)

        alice_client = _client_for(alice)
        bob_client = _client_for(bob)
        charlie_client = _client_for(charlie)

        conv_ab = get_or_create_user_to_user_conversation(alice, bob)
        conv_ac = get_or_create_user_to_user_conversation(alice, charlie)

        # Cannot manually move a conversation into 'requests'
        bad_move = alice_client.post(
            f"/api/v1/messaging/conversations/{conv_ab.id}/move/",
            {"container": "requests"},
            format="json",
        )
        assert bad_move.status_code == status.HTTP_400_BAD_REQUEST

        # Alice moves conv_ab to 'archived' and conv_ac to 'spam'
        assert alice_client.post(
            f"/api/v1/messaging/conversations/{conv_ab.id}/move/",
            {"container": "archived"},
            format="json",
        ).status_code == status.HTTP_200_OK

        assert alice_client.post(
            f"/api/v1/messaging/conversations/{conv_ac.id}/move/",
            {"container": "spam"},
            format="json",
        ).status_code == status.HTTP_200_OK

        # Default inbox listing excludes archived and spam
        assert len(alice_client.get("/api/v1/messaging/conversations/").data) == 0
        assert len(alice_client.get("/api/v1/messaging/conversations/?container=archived").data) == 1
        assert len(alice_client.get("/api/v1/messaging/conversations/?container=spam").data) == 1

        # Bob and Charlie send messages -> messages STILL arrive, but push notification is SUPPRESSED
        with patch("apps.notifications.services.send_message_push_notification") as mock_push:
            bob_client.post(
                f"/api/v1/messaging/conversations/{conv_ab.id}/messages/",
                {"ciphertext": "arch_msg==", "nonce": "n1=="},
                format="json",
            )
            charlie_client.post(
                f"/api/v1/messaging/conversations/{conv_ac.id}/messages/",
                {"ciphertext": "spam_msg==", "nonce": "n2=="},
                format="json",
            )
            assert mock_push.call_count == 0

        # Messages are stored and readable in those containers
        assert len(alice_client.get(f"/api/v1/messaging/conversations/{conv_ab.id}/messages/").data) == 1
        assert len(alice_client.get(f"/api/v1/messaging/conversations/{conv_ac.id}/messages/").data) == 1

        # Badge count excludes Archived and Spam
        badge = alice_client.get("/api/v1/messaging/unread-count/")
        assert badge.data["unread_conversations_count"] == 0
        assert badge.data["browser_tab_title"] == "Manygym"

        # Move conv_ab back to inbox -> badge count becomes 1
        alice_client.post(
            f"/api/v1/messaging/conversations/{conv_ab.id}/move/",
            {"container": "inbox"},
            format="json",
        )
        badge2 = alice_client.get("/api/v1/messaging/unread-count/")
        assert badge2.data["unread_conversations_count"] == 1
        assert badge2.data["browser_tab_title"] == "Manygym (1)"

    def test_who_can_message_everyone_non_follower_goes_to_requests(self, users_pair):
        alice, bob, charlie = users_pair
        # Bob sets who_can_message = everyone; Alice & Bob do NOT follow each other
        bob_settings = bob.get_settings()
        bob_settings.who_can_message = UserAudienceMessagingEnum.EVERYONE
        bob_settings.save()

        alice_client = _client_for(alice)
        bob_client = _client_for(bob)
        charlie_client = _client_for(charlie)

        conv_res = alice_client.post(
            "/api/v1/messaging/conversations/",
            {"target_user_id": str(bob.id)},
            format="json",
        )
        assert conv_res.status_code == status.HTTP_201_CREATED
        conv_id = conv_res.data["id"]

        # First message arrives in Bob's 'requests' container without push notification
        with patch("apps.notifications.services.send_message_push_notification") as mock_push:
            alice_client.post(
                f"/api/v1/messaging/conversations/{conv_id}/messages/",
                {"ciphertext": "hi_stranger==", "nonce": "n_s=="},
                format="json",
            )
            assert mock_push.call_count == 0

        assert len(bob_client.get("/api/v1/messaging/conversations/?container=inbox").data) == 0
        reqs = bob_client.get("/api/v1/messaging/conversations/?container=requests").data
        assert len(reqs) == 1
        assert reqs[0]["id"] == conv_id
        assert bob_client.get("/api/v1/messaging/unread-count/").data["unread_conversations_count"] == 0

        # Bob accepts the request -> moves to inbox and counts toward badge until read
        acc_res = bob_client.post(f"/api/v1/messaging/conversations/{conv_id}/accept-request/", {}, format="json")
        assert acc_res.status_code == status.HTTP_200_OK
        assert len(bob_client.get("/api/v1/messaging/conversations/?container=inbox").data) == 1
        assert bob_client.get("/api/v1/messaging/unread-count/").data["unread_conversations_count"] == 1

        # Charlie (mutual follower) also messages Bob -> total conversations with unread = 2 -> Manygym (2)
        UserFollow.objects.create(follower=charlie, followed_user=bob)
        conv_cb = get_or_create_user_to_user_conversation(charlie, bob)
        charlie_client.post(
            f"/api/v1/messaging/conversations/{conv_cb.id}/messages/",
            {"ciphertext": "msg1==", "nonce": "n1=="},
            format="json",
        )
        charlie_client.post(
            f"/api/v1/messaging/conversations/{conv_cb.id}/messages/",
            {"ciphertext": "msg2==", "nonce": "n2=="},
            format="json",
        )
        badge_two = bob_client.get("/api/v1/messaging/unread-count/")
        assert badge_two.data["unread_conversations_count"] == 2
        assert badge_two.data["browser_tab_title"] == "Manygym (2)"


@pytest.mark.django_db
class TestMessageBlocksUserBlocksDeletionAndDeactivation:
    """Tests message-only block, full user block (blocker vs blocked), account deletion, and deactivation."""

    def test_block_on_getting_messages_flow(self, users_pair):
        alice, bob, _ = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        UserFollow.objects.create(follower=bob, followed_user=alice)
        conv = get_or_create_user_to_user_conversation(alice, bob)

        alice_client = _client_for(alice)
        bob_client = _client_for(bob)

        # Pre-block message is visible to both
        bob_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "before_block==", "nonce": "n1=="},
            format="json",
        )
        assert len(alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/messages/").data) == 1

        # Alice enables 'Block on getting messages' against Bob
        blk_res = alice_client.post(f"/api/v1/messaging/conversations/{conv.id}/block-messages/", {}, format="json")
        assert blk_res.status_code == status.HTTP_200_OK
        assert blk_res.data["is_message_blocked_by_me"] is True

        # Bob can still view Alice's profile (not an original user block!)
        assert bob_client.get(f"/api/v1/users/{alice.id}/profile/about/").status_code == status.HTTP_200_OK

        # Bob can still send messages (no error), but Alice NEVER receives them
        with patch("apps.notifications.services.send_message_push_notification") as mock_push:
            send_res = bob_client.post(
                f"/api/v1/messaging/conversations/{conv.id}/messages/",
                {"ciphertext": "while_blocked==", "nonce": "n2=="},
                format="json",
            )
            assert send_res.status_code == status.HTTP_201_CREATED
            assert mock_push.call_count == 0

        # Bob sees his sent messages; Alice only sees the pre-block message
        assert len(bob_client.get(f"/api/v1/messaging/conversations/{conv.id}/messages/").data) == 2
        alice_msgs = alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/messages/").data
        assert len(alice_msgs) == 1
        assert alice_msgs[0]["ciphertext"] == "before_block=="

        # Alice unblocks Bob -> future messages arrive, old blocked message stays hidden
        assert alice_client.delete(f"/api/v1/messaging/conversations/{conv.id}/block-messages/").status_code == 200
        bob_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "after_unblock==", "nonce": "n3=="},
            format="json",
        )
        alice_msgs_after = alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/messages/").data
        assert [m["ciphertext"] for m in alice_msgs_after] == ["before_block==", "after_unblock=="]

    def test_someone_blocked_me_and_i_blocked_someone(self, users_pair):
        alice, bob, _ = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        UserFollow.objects.create(follower=bob, followed_user=alice)
        conv = get_or_create_user_to_user_conversation(alice, bob)

        alice_client = _client_for(alice)
        bob_client = _client_for(bob)

        # Alice performs a full user block on Bob
        assert alice_client.post("/api/v1/users/settings/blocked-users/", {"user_id": str(bob.id)}, format="json").status_code == 201

        # Alice ('I blocked someone'): conversation disables input box with exact unblock message
        alice_conv = alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/").data
        assert alice_conv["can_send_message"] is False
        assert alice_conv["is_blocked_by_me"] is True
        assert alice_conv["disabled_reason"] == "You have blocked this person. Click here to unblock."

        alice_send = alice_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "blocked_send==", "nonce": "n1=="},
            format="json",
        )
        assert alice_send.status_code == status.HTTP_400_BAD_REQUEST

        # Bob ('Someone blocked me'): same flow as Block on getting messages + View Profile returns 404 broken link
        bob_conv = bob_client.get(f"/api/v1/messaging/conversations/{conv.id}/").data
        assert bob_conv["can_send_message"] is True
        assert bob_conv["is_blocked_by_me"] is False

        bob_send = bob_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "bob_sends_into_void==", "nonce": "n2=="},
            format="json",
        )
        assert bob_send.status_code == status.HTTP_201_CREATED
        assert len(alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/messages/").data) == 0

        # Clicking 'View profile' returns 404 (broken page link)
        assert bob_client.get(f"/api/v1/users/{alice.id}/profile/about/").status_code == status.HTTP_404_NOT_FOUND
        assert bob_client.get(f"/api/v1/users/{alice.id}/profile/media/").status_code == status.HTTP_404_NOT_FOUND

    def test_deactivated_account_preserves_history_and_masks_user(self, users_pair):
        alice, bob, _ = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        conv = get_or_create_user_to_user_conversation(alice, bob)
        send_encrypted_message(
            conversation=conv,
            sender_user=bob,
            sender_type=MessageSenderTypeEnum.USER,
            ciphertext="old_msg==",
            nonce="n1==",
        )

        alice_client = _client_for(alice)
        bob_client = _client_for(bob)

        # Bob deactivates his account
        assert bob_client.post("/api/v1/users/settings/access-control/", {"action": "deactivate"}, format="json").status_code == 200

        # Conversation history is preserved!
        hist = alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/messages/")
        assert hist.status_code == status.HTTP_200_OK
        assert len(hist.data) == 1
        assert hist.data[0]["sender_user_full_name"] == "Manygym user"

        # Opposite user sees blank photo, 'Manygym user', no View Profile button, no input box, and disabled reason
        conv_detail = alice_client.get(f"/api/v1/messaging/conversations/{conv.id}/").data
        assert conv_detail["is_other_user_deactivated"] is True
        assert conv_detail["can_view_profile"] is False
        assert conv_detail["can_send_message"] is False
        assert conv_detail["disabled_reason"] == "You can’t send messages to this user right now."
        assert conv_detail["other_party"]["name"] == "Manygym user"
        assert conv_detail["other_party"]["avatar_url"] is None
        assert conv_detail["other_party"]["profile_id"] is None

        # Attempting to send message fails
        send_fail = alice_client.post(
            f"/api/v1/messaging/conversations/{conv.id}/messages/",
            {"ciphertext": "new_msg==", "nonce": "n2=="},
            format="json",
        )
        assert send_fail.status_code == status.HTTP_400_BAD_REQUEST

    def test_deleted_account_deletes_all_conversations_and_messages(self, users_pair):
        alice, bob, _ = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        conv = get_or_create_user_to_user_conversation(alice, bob)
        send_encrypted_message(
            conversation=conv,
            sender_user=bob,
            sender_type=MessageSenderTypeEnum.USER,
            ciphertext="to_be_deleted==",
            nonce="n1==",
        )

        alice_client = _client_for(alice)
        bob_client = _client_for(bob)

        del_res = bob_client.post(
            "/api/v1/users/settings/access-control/",
            {"action": "delete", "password": "Password123!", "confirmation": "delete"},
            format="json",
        )
        assert del_res.status_code == status.HTTP_200_OK

        assert not Conversation.objects.filter(id=conv.id).exists()
        assert not EncryptedMessage.objects.filter(conversation_id=conv.id).exists()
        assert alice_client.get("/api/v1/messaging/conversations/").data == []


@pytest.mark.django_db(transaction=True)
class TestWebSocketPinGatingAndBlockedDelivery:
    """Tests WebSocket Pin Code withholding + hidden blocked message filtering."""

    def test_ws_pin_gating_and_blocked_message_suppression(self, users_pair):
        alice, bob, _ = users_pair
        UserFollow.objects.create(follower=alice, followed_user=bob)
        UserFollow.objects.create(follower=bob, followed_user=alice)
        conv = get_or_create_user_to_user_conversation(alice, bob)

        alice_client = _client_for(alice, device_id="alice-ws")
        bob_dev1 = _client_for(bob, device_id="bob-ws-1")
        bob_dev1.post("/api/v1/messaging/keys/backup/", {"pin_code": "13579", "kdf_iterations": 10000}, format="json")

        # Bob connects WS on an unverified device (bob-ws-2)
        bob_tokens = issue_context_token(bob, context_type=TokenContextType.PERSONAL, device_id="bob-ws-2")
        alice_tokens = issue_context_token(alice, context_type=TokenContextType.PERSONAL, device_id="alice-ws")

        @async_to_sync
        async def run_ws():
            bob_ws = WebsocketCommunicator(
                ChatConsumer.as_asgi(),
                f"/ws/chat/?token={bob_tokens['access']}&device_id=bob-ws-2",
            )
            connected, _ = await bob_ws.connect()
            assert connected is True
            init = await bob_ws.receive_json_from()
            assert init["pin_locked"] is True

            await bob_ws.send_json_to({"action": "join_conversation", "conversation_id": str(conv.id)})
            joined = await bob_ws.receive_json_from()
            assert joined["type"] == "joined_conversation"

            # Alice sends message -> bob-ws-2 receives 'pin_required', NOT 'new_message'
            await bob_ws.send_json_to({"action": "ping"})
            await bob_ws.receive_json_from()

            await _send_msg_async(conv, alice)
            ev1 = await bob_ws.receive_json_from()
            assert ev1["type"] == "pin_required"

            await bob_ws.disconnect()

            # Now test message block suppression on an unlocked WS session
            await _activate_pin_async(bob, "bob-ws-2")
            await _block_msg_async(bob, alice)

            bob_ws2 = WebsocketCommunicator(
                ChatConsumer.as_asgi(),
                f"/ws/chat/?token={bob_tokens['access']}&device_id=bob-ws-2",
            )
            alice_ws = WebsocketCommunicator(
                ChatConsumer.as_asgi(),
                f"/ws/chat/?token={alice_tokens['access']}&device_id=alice-ws",
            )
            await bob_ws2.connect()
            await bob_ws2.receive_json_from()
            await bob_ws2.send_json_to({"action": "join_conversation", "conversation_id": str(conv.id)})
            await bob_ws2.receive_json_from()

            await alice_ws.connect()
            await alice_ws.receive_json_from()
            await alice_ws.send_json_to({"action": "join_conversation", "conversation_id": str(conv.id)})
            await alice_ws.receive_json_from()

            await _send_msg_async(conv, alice)
            alice_ev = await alice_ws.receive_json_from()
            assert alice_ev["type"] == "new_message"
            assert "hidden_for_user_id" not in alice_ev["message"]

            # Bob must receive NOTHING
            assert await bob_ws2.receive_nothing(timeout=0.3) is True

            await alice_ws.disconnect()
            await bob_ws2.disconnect()

        run_ws()


from channels.db import database_sync_to_async


@database_sync_to_async
def _send_msg_async(conv, sender):
    return send_encrypted_message(
        conversation=conv,
        sender_user=sender,
        sender_type=MessageSenderTypeEnum.USER,
        ciphertext="ws_cipher==",
        nonce="ws_nonce==",
    )


@database_sync_to_async
def _activate_pin_async(user, device_id):
    from apps.messaging.services import activate_pin_session
    return activate_pin_session(user, session_key=f"device:{device_id}", device_id=device_id)


@database_sync_to_async
def _block_msg_async(blocker, target):
    from apps.messaging.services import block_user_on_messages
    return block_user_on_messages(blocker, str(target.id))
