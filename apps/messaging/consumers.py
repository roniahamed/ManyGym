"""
Django Channels WebSocket Consumer for Real-time End-to-End Encrypted Messaging.
Supports JWT authentication, room multiplexing, typing indicators, read receipts,
30-day Pin Code session gating, hidden/blocked message filtering, and unread badge updates.
"""

from urllib.parse import parse_qs
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.db import database_sync_to_async
from rest_framework_simplejwt.tokens import AccessToken

from apps.users.models import User
from apps.gyms.models import Gym
from apps.messaging.services import (
    send_encrypted_message,
    mark_conversation_as_read,
    is_pin_session_active,
    resolve_pin_session_key,
)
from apps.messaging.selectors import get_conversation_by_id, get_unread_conversations_count
from apps.messaging.permissions import is_user_authorized_for_gym
from common.enums import ConversationTypeEnum, MessageSenderTypeEnum


class ChatConsumer(AsyncJsonWebsocketConsumer):
    """
    WebSocket consumer handling real-time encrypted messaging, delivery receipts, and typing indicators.
    """

    async def connect(self):
        # 1. Parse JWT Token & optional device_id from query string or headers
        query_string = self.scope.get("query_string", b"").decode("utf-8")
        query_params = parse_qs(query_string)
        token_list = query_params.get("token", [])

        headers = dict(self.scope.get("headers", []))
        if not token_list:
            auth_header = headers.get(b"authorization", b"").decode("utf-8")
            if auth_header.startswith("Bearer "):
                token_list = [auth_header.split(" ")[1]]

        if not token_list:
            await self.close(code=4001)
            return

        token_str = token_list[0]
        auth_result = await self.authenticate_token(token_str)
        if not auth_result:
            await self.close(code=4003)
            return

        user, token_device_id = auth_result
        self.user = user
        self.scope["user"] = user
        self.raw_token = token_str

        qs_device_id = (query_params.get("device_id", [""])[0] or "").strip()
        header_device_id = headers.get(b"x-device-id", b"").decode("utf-8").strip()
        effective_device_id = qs_device_id or header_device_id or token_device_id or ""
        self.pin_session_key, self.device_id = resolve_pin_session_key(
            device_id=effective_device_id,
            raw_token=token_str,
        )

        # 2. Check gym context if requested
        gym_id_list = query_params.get("gym_id", [])
        self.active_gym = None
        if gym_id_list:
            gym = await self.resolve_gym(gym_id_list[0], self.user)
            if gym:
                self.active_gym = gym

        await self.accept()

        # 3. Add to user's personal push group
        self.user_group_name = f"chat_user_{self.user.id}"
        await self.channel_layer.group_add(self.user_group_name, self.channel_name)

        # 4. If gym context, add to gym's group
        if self.active_gym:
            self.gym_group_name = f"chat_gym_{self.active_gym.id}"
            await self.channel_layer.group_add(self.gym_group_name, self.channel_name)

        self.active_conversations = set()

        badge_info = await self.fetch_unread_badge_info()

        # Send connection established event
        await self.send_json({
            "type": "connection_established",
            "user_id": str(self.user.id),
            "email": self.user.email,
            "gym_id": str(self.active_gym.id) if self.active_gym else None,
            "unread_conversations_count": badge_info["unread_conversations_count"],
            "browser_tab_title": badge_info["browser_tab_title"],
            "pin_locked": badge_info["pin_locked"],
        })

    async def disconnect(self, close_code):
        if hasattr(self, "user_group_name"):
            await self.channel_layer.group_discard(self.user_group_name, self.channel_name)
        if hasattr(self, "gym_group_name"):
            await self.channel_layer.group_discard(self.gym_group_name, self.channel_name)

        if hasattr(self, "active_conversations"):
            for conv_id in list(self.active_conversations):
                await self.channel_layer.group_discard(f"chat_conversation_{conv_id}", self.channel_name)

    async def receive_json(self, content, **kwargs):
        action = content.get("action")

        if action == "join_conversation":
            conv_id = content.get("conversation_id")
            if conv_id:
                has_access = await self.verify_conversation_access(conv_id)
                if has_access:
                    group = f"chat_conversation_{conv_id}"
                    await self.channel_layer.group_add(group, self.channel_name)
                    self.active_conversations.add(conv_id)
                    await self.send_json({"type": "joined_conversation", "conversation_id": conv_id})
                else:
                    await self.send_json({"type": "error", "message": "Unauthorized conversation access."})

        elif action == "leave_conversation":
            conv_id = content.get("conversation_id")
            if conv_id in self.active_conversations:
                group = f"chat_conversation_{conv_id}"
                await self.channel_layer.group_discard(group, self.channel_name)
                self.active_conversations.remove(conv_id)
                await self.send_json({"type": "left_conversation", "conversation_id": conv_id})

        elif action == "send_message":
            await self.handle_send_message(content)

        elif action == "typing":
            conv_id = content.get("conversation_id")
            is_typing = bool(content.get("is_typing", True))
            if conv_id and conv_id in self.active_conversations:
                await self.channel_layer.group_send(
                    f"chat_conversation_{conv_id}",
                    {
                        "type": "chat_typing",
                        "data": {
                            "conversation_id": conv_id,
                            "user_id": str(self.user.id),
                            "sender_name": f"{self.user.first_name} {self.user.last_name}",
                            "gym_id": str(self.active_gym.id) if self.active_gym else None,
                            "is_typing": is_typing,
                        },
                    },
                )

        elif action == "mark_read":
            conv_id = content.get("conversation_id")
            if conv_id:
                await self.handle_mark_read(conv_id)

        elif action == "ping":
            await self.send_json({"type": "pong"})

    # --- Async Handlers ---

    async def handle_send_message(self, content):
        conv_id = content.get("conversation_id")
        plaintext = content.get("message") or content.get("plaintext") or ""
        ciphertext = content.get("ciphertext", "")
        nonce = content.get("nonce", "")
        ephemeral_public_key = content.get("ephemeral_public_key", "")
        recipient_key_fingerprint = content.get("recipient_key_fingerprint", "")
        sender_device_id = content.get("sender_device_id", "")
        encrypted_keys = content.get("encrypted_keys", {})
        sender_type = content.get("sender_type", MessageSenderTypeEnum.USER)
        search_tokens = content.get("search_tokens", [])
        shared_search_tokens = content.get("shared_search_tokens", [])

        if not conv_id or (not plaintext and (not ciphertext or not nonce)):
            await self.send_json({"type": "error", "message": "conversation_id and message (or ciphertext and nonce) are required."})
            return

        try:
            msg = await self.save_message_async(
                conv_id=conv_id,
                ciphertext=ciphertext,
                nonce=nonce,
                ephemeral_public_key=ephemeral_public_key,
                recipient_key_fingerprint=recipient_key_fingerprint,
                sender_device_id=sender_device_id,
                encrypted_keys=encrypted_keys,
                sender_type=sender_type,
                search_tokens=search_tokens,
                shared_search_tokens=shared_search_tokens,
                plaintext=plaintext,
            )
            await self.send_json({
                "type": "message_sent_ack",
                "message_id": str(msg.id),
                "conversation_id": conv_id,
                "sent_at": msg.sent_at.isoformat(),
            })
        except Exception as exc:
            await self.send_json({"type": "error", "message": str(exc)})

    async def handle_mark_read(self, conv_id):
        try:
            await self.mark_read_async(conv_id)
        except Exception as exc:
            await self.send_json({"type": "error", "message": str(exc)})

    # --- Group Message Receivers ---

    async def chat_message(self, event):
        """Dispatched when a new encrypted message is posted in the conversation room."""
        msg_data = dict(event["data"])
        hidden_for_user_id = msg_data.pop("hidden_for_user_id", None)
        if hidden_for_user_id and str(self.user.id) == str(hidden_for_user_id):
            return

        if msg_data.get("conversation_type") == ConversationTypeEnum.USER_TO_USER:
            if not await self.check_pin_session_active():
                await self.send_json({
                    "type": "pin_required",
                    "conversation_id": msg_data.get("conversation_id"),
                })
                return

        await self.send_json({
            "type": "new_message",
            "message": msg_data,
        })

    async def incoming_notification(self, event):
        """Deliver an in-app notification to the connected client."""
        await self.send_json({"type": "notification.alert", "notification": event["data"]})

    async def chat_incoming(self, event):
        """Dispatched to personal or gym room to notify of an incoming message."""
        msg_data = dict(event["data"])
        if msg_data.get("conversation_type") == ConversationTypeEnum.USER_TO_USER:
            if not await self.check_pin_session_active():
                await self.send_json({
                    "type": "pin_required",
                    "conversation_id": msg_data.get("conversation_id"),
                })
                return

        badge_info = await self.fetch_unread_badge_info()
        await self.send_json({
            "type": "incoming_notification",
            "message": msg_data,
            "unread_conversations_count": badge_info["unread_conversations_count"],
            "browser_tab_title": badge_info["browser_tab_title"],
        })

    async def chat_pin_activated(self, event):
        """Dispatched when the user activates their 30-day Pin Code session."""
        if event["data"].get("session_key") != self.pin_session_key:
            return
        badge_info = await self.fetch_unread_badge_info()
        await self.send_json({
            "type": "pin_activated",
            "data": event["data"],
            "unread_conversations_count": badge_info["unread_conversations_count"],
            "browser_tab_title": badge_info["browser_tab_title"],
        })

    async def chat_unread_count(self, event):
        """Dispatched when unread conversation badge count changes."""
        badge_info = await self.fetch_unread_badge_info()
        await self.send_json({
            "type": "unread_count_update",
            "data": badge_info,
        })

    async def chat_typing(self, event):
        """Dispatched when another participant is typing."""
        if event["data"].get("user_id") != str(self.user.id):
            await self.send_json({
                "type": "typing_indicator",
                "data": event["data"],
            })

    async def chat_read_receipt(self, event):
        """Dispatched when messages are marked as read."""
        await self.send_json({
            "type": "read_receipt",
            "data": event["data"],
        })

    # --- Database Sync to Async Bridges ---

    @database_sync_to_async
    def authenticate_token(self, token_str: str):
        try:
            token = AccessToken(token_str)
            user_id = token.get("user_id")
            user = User.objects.filter(id=user_id, is_active=True).first()
            if not user:
                return None
            return user, str(token.get("device_id") or "")
        except Exception:
            return None

    @database_sync_to_async
    def check_pin_session_active(self) -> bool:
        return is_pin_session_active(
            self.user,
            session_key=self.pin_session_key,
            raw_token=self.raw_token,
        )

    @database_sync_to_async
    def fetch_unread_badge_info(self):
        pin_active = True if self.active_gym else is_pin_session_active(
            self.user,
            session_key=self.pin_session_key,
            raw_token=self.raw_token,
        )
        return get_unread_conversations_count(
            user=self.user,
            gym=self.active_gym,
            pin_session_active=pin_active,
        )

    @database_sync_to_async
    def resolve_gym(self, gym_id: str, user: User):
        try:
            gym = Gym.objects.get(id=gym_id)
            if is_user_authorized_for_gym(user, gym, "messaging:read"):
                return gym
        except Exception:
            pass
        return None

    @database_sync_to_async
    def verify_conversation_access(self, conv_id: str) -> bool:
        try:
            get_conversation_by_id(conv_id, self.user, gym=self.active_gym)
            return True
        except Exception:
            return False

    @database_sync_to_async
    def save_message_async(self, conv_id, ciphertext, nonce, ephemeral_public_key, recipient_key_fingerprint, sender_device_id, encrypted_keys, sender_type, search_tokens=None, shared_search_tokens=None, plaintext=""):
        conv = get_conversation_by_id(conv_id, self.user, gym=self.active_gym)
        sender_gym = self.active_gym if sender_type == MessageSenderTypeEnum.GYM else None
        return send_encrypted_message(
            conversation=conv,
            sender_user=self.user,
            sender_type=sender_type,
            ciphertext=ciphertext,
            nonce=nonce,
            ephemeral_public_key=ephemeral_public_key,
            recipient_key_fingerprint=recipient_key_fingerprint,
            sender_device_id=sender_device_id,
            encrypted_keys=encrypted_keys,
            sender_gym=sender_gym,
            search_tokens=search_tokens,
            shared_search_tokens=shared_search_tokens,
            plaintext=plaintext,
        )

    @database_sync_to_async
    def mark_read_async(self, conv_id: str):
        conv = get_conversation_by_id(conv_id, self.user, gym=self.active_gym)
        return mark_conversation_as_read(
            conversation=conv,
            user=self.user,
            gym=self.active_gym,
        )
