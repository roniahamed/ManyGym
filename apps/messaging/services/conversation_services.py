import uuid
from typing import Optional, Dict, Any
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.users.models import User, UserFollow
from apps.gyms.models import Gym
from apps.messaging.models import (
    Conversation,
    ConversationParticipant,
    UserDeviceKey,
    UserE2EEBackup,
    UserPinSession,
    UserMessageBlock,
    MessageDeliveryReceipt,
    MessageSearchToken,
)
from apps.messaging.permissions import (
    can_user_message_gym,
    can_user_message_user,
    is_user_authorized_for_gym,
    assert_can_access_conversation,
)
from apps.messaging.services.device_key_services import broadcast_realtime_event
from common.enums import (
    ConversationContainerEnum,
    ConversationTypeEnum,
    MessageSenderTypeEnum,
    MessageDeliveryStatusEnum,
    UserAudienceMessagingEnum,
)
from common.exceptions import (
    DomainValidationError,
    PermissionDeniedError,
    ResourceNotFoundError,
)


def _resolve_user_to_user_recipient_container(sender: User, receiver: User) -> str:
    """
    Determines the initial container for `receiver` in a User-to-User conversation.
    If receiver's who_can_message is 'everyone' and sender is neither followed nor a follower,
    the conversation starts in 'requests' for the receiver.
    """
    setting = receiver.get_settings()
    if setting.who_can_message == UserAudienceMessagingEnum.EVERYONE:
        has_follow_relation = UserFollow.objects.filter(
            Q(follower=sender, followed_user=receiver)
            | Q(follower=receiver, followed_user=sender)
        ).exists()
        if not has_follow_relation:
            return ConversationContainerEnum.REQUESTS
    return ConversationContainerEnum.INBOX


@transaction.atomic
def get_or_create_user_to_user_conversation(user_a: User, user_b: User) -> Conversation:
    """
    Initiates or retrieves a 1-on-1 User-to-User conversation.
    Enforces canonical ordering (min UUID, max UUID) to ensure uniqueness.
    `user_a` is the initiator and `user_b` is the recipient.
    """
    if user_a.id == user_b.id:
        raise DomainValidationError("Cannot create a conversation with yourself.")

    can_user_message_user(user_a, user_b)

    # Canonical order
    first_user, second_user = (user_a, user_b) if user_a.id < user_b.id else (user_b, user_a)

    conversation, created = Conversation.objects.get_or_create(
        conversation_type=ConversationTypeEnum.USER_TO_USER,
        user_a=first_user,
        user_b=second_user,
    )

    if created:
        recipient_container = _resolve_user_to_user_recipient_container(user_a, user_b)
        ConversationParticipant.objects.create(
            conversation=conversation,
            participant_type=MessageSenderTypeEnum.USER,
            user=first_user,
            container=recipient_container if first_user.id == user_b.id else ConversationContainerEnum.INBOX,
        )
        ConversationParticipant.objects.create(
            conversation=conversation,
            participant_type=MessageSenderTypeEnum.USER,
            user=second_user,
            container=recipient_container if second_user.id == user_b.id else ConversationContainerEnum.INBOX,
        )

    return conversation


@transaction.atomic
def get_or_create_user_to_gym_conversation(
    user: User,
    gym: Gym,
    initiated_by: str = "user",
    initiator_user: Optional[User] = None,
) -> Conversation:
    """
    Initiates or retrieves a conversation between an individual User and a Gym (User <-> Gym).
    - If initiated_by == 'user': validates gym messaging policy (EVERYONE, MEMBERS_ONLY) and blocklist.
    - If initiated_by == 'gym': validates initiator_user has staff/owner authorization for the gym.
    """
    if initiated_by == "gym":
        if initiator_user and not is_user_authorized_for_gym(initiator_user, gym, "messaging:send"):
            raise PermissionDeniedError("You are not authorized to initiate conversations for this gym.")
    else:
        can_user_message_gym(user, gym)

    conversation, created = Conversation.objects.get_or_create(
        conversation_type=ConversationTypeEnum.USER_TO_GYM,
        user_a=user,
        gym_a=gym,
    )

    if created:
        ConversationParticipant.objects.create(
            conversation=conversation,
            participant_type=MessageSenderTypeEnum.USER,
            user=user,
        )
        ConversationParticipant.objects.create(
            conversation=conversation,
            participant_type=MessageSenderTypeEnum.GYM,
            gym=gym,
        )

    return conversation


@transaction.atomic
def get_or_create_gym_to_gym_conversation(sender_user: User, gym_a: Gym, gym_b: Gym) -> Conversation:
    """
    Initiates or retrieves a B2B Gym-to-Gym conversation.
    Enforces that sender is authorized for gym_a and gyms are distinct.
    """
    if gym_a.id == gym_b.id:
        raise DomainValidationError("Cannot initiate conversation between the same gym.")

    if not is_user_authorized_for_gym(sender_user, gym_a, "messaging:send"):
        raise PermissionDeniedError("You are not authorized to initiate messaging for Gym A.")

    # Canonical order
    first_gym, second_gym = (gym_a, gym_b) if gym_a.id < gym_b.id else (gym_b, gym_a)

    conversation, created = Conversation.objects.get_or_create(
        conversation_type=ConversationTypeEnum.GYM_TO_GYM,
        gym_a=first_gym,
        gym_b=second_gym,
    )

    if created:
        ConversationParticipant.objects.create(
            conversation=conversation,
            participant_type=MessageSenderTypeEnum.GYM,
            gym=first_gym,
        )
        ConversationParticipant.objects.create(
            conversation=conversation,
            participant_type=MessageSenderTypeEnum.GYM,
            gym=second_gym,
        )

    return conversation


@transaction.atomic
def initiate_conversation(
    initiator_user: User,
    validated_data: Dict[str, Any],
    gym_context: Optional[Gym] = None,
) -> Conversation:
    """
    Orchestrates conversation creation and entity channel resolution.
    Supports user_to_user, user_to_gym, gym_to_user, and gym_to_gym channels.
    Auto-detects channel type if omitted based on provided target identifiers.
    """
    from apps.messaging.selectors import resolve_user_instance

    source_gym_id = validated_data.get("source_gym_id") or getattr(gym_context, "id", None)
    target_user_id = validated_data.get("target_user_id")
    target_gym_id = validated_data.get("target_gym_id")
    conv_type = validated_data.get("conversation_type", "")

    # Auto-detect conversation_type if omitted
    if not conv_type:
        if source_gym_id and target_gym_id:
            conv_type = ConversationTypeEnum.GYM_TO_GYM
        elif (source_gym_id and target_user_id) or target_gym_id:
            conv_type = ConversationTypeEnum.USER_TO_GYM
        elif target_user_id:
            conv_type = ConversationTypeEnum.USER_TO_USER
        else:
            raise DomainValidationError("Please provide target_user_id or target_gym_id to start a conversation.")

    if conv_type == ConversationTypeEnum.USER_TO_USER:
        if not target_user_id:
            raise DomainValidationError("target_user_id is required for User to User messaging.")
        target_user = resolve_user_instance(target_user_id)
        return get_or_create_user_to_user_conversation(initiator_user, target_user)

    elif conv_type == ConversationTypeEnum.USER_TO_GYM:
        if source_gym_id and target_user_id:
            # Gym initiating chat with User (Gym -> User)
            try:
                source_gym = Gym.objects.get(id=source_gym_id)
            except Gym.DoesNotExist:
                raise ResourceNotFoundError("Gym not found.")
            target_user = resolve_user_instance(target_user_id)
            return get_or_create_user_to_gym_conversation(
                user=target_user,
                gym=source_gym,
                initiated_by="gym",
                initiator_user=initiator_user,
            )
        elif target_gym_id:
            # User initiating chat with Gym (User -> Gym)
            try:
                target_gym = Gym.objects.get(id=target_gym_id)
            except Gym.DoesNotExist:
                raise ResourceNotFoundError("Target gym not found.")
            return get_or_create_user_to_gym_conversation(
                user=initiator_user,
                gym=target_gym,
                initiated_by="user",
                initiator_user=initiator_user,
            )
        else:
            raise DomainValidationError(
                "Either 'target_gym_id' (for User -> Gym) or 'source_gym_id' with 'target_user_id' (for Gym -> User) must be provided."
            )

    elif conv_type == ConversationTypeEnum.GYM_TO_GYM:
        if not source_gym_id or not target_gym_id:
            raise DomainValidationError("source_gym_id and target_gym_id are required for Gym to Gym messaging.")

        try:
            source_gym = Gym.objects.get(id=source_gym_id)
            target_gym = Gym.objects.get(id=target_gym_id)
        except Gym.DoesNotExist:
            raise ResourceNotFoundError("Gym not found.")

        return get_or_create_gym_to_gym_conversation(initiator_user, source_gym, target_gym)

    else:
        raise DomainValidationError(f"Unsupported conversation type: {conv_type}")


@transaction.atomic
def move_conversation_to_container(
    conversation: Conversation,
    user: User,
    container: str,
    gym: Optional[Gym] = None,
) -> ConversationParticipant:
    """
    Transfers a participant's conversation between containers ('inbox', 'archived', 'spam').
    Users CANNOT manually transfer a conversation into the 'requests' container.
    """
    assert_can_access_conversation(user, conversation, gym_context=gym)

    normalized = (container or "").strip().lower()
    if normalized == ConversationContainerEnum.REQUESTS:
        raise DomainValidationError("Conversations cannot be manually transferred to the Requests container.")

    allowed = {
        ConversationContainerEnum.INBOX,
        ConversationContainerEnum.ARCHIVED,
        ConversationContainerEnum.SPAM,
    }
    if normalized not in allowed:
        raise DomainValidationError(
            f"Invalid container '{container}'. Choose 'inbox', 'archived', or 'spam'."
        )

    if gym:
        participant = ConversationParticipant.objects.filter(conversation=conversation, gym=gym).first()
    else:
        participant = ConversationParticipant.objects.filter(conversation=conversation, user=user).first()

    if not participant:
        raise ResourceNotFoundError("Conversation participant record not found.")

    participant.container = normalized
    participant.is_archived = normalized == ConversationContainerEnum.ARCHIVED
    participant.save(update_fields=["container", "is_archived", "updated_at"])

    if not gym:
        broadcast_realtime_event(
            f"chat_user_{user.id}",
            "chat_unread_count",
            {"conversation_id": str(conversation.id)},
        )

    return participant


@transaction.atomic
def accept_message_request(
    conversation: Conversation,
    user: User,
    gym: Optional[Gym] = None,
) -> ConversationParticipant:
    """Moves a conversation from 'requests' into 'inbox'."""
    assert_can_access_conversation(user, conversation, gym_context=gym)

    if gym:
        participant = ConversationParticipant.objects.filter(conversation=conversation, gym=gym).first()
    else:
        participant = ConversationParticipant.objects.filter(conversation=conversation, user=user).first()

    if not participant:
        raise ResourceNotFoundError("Conversation participant record not found.")

    if participant.container != ConversationContainerEnum.REQUESTS:
        raise DomainValidationError("This conversation is not in Requests.")

    participant.container = ConversationContainerEnum.INBOX
    participant.is_archived = False
    participant.save(update_fields=["container", "is_archived", "updated_at"])

    if not gym:
        broadcast_realtime_event(
            f"chat_user_{user.id}",
            "chat_unread_count",
            {"conversation_id": str(conversation.id)},
        )

    return participant


@transaction.atomic
def block_user_on_messages(blocker: User, target_user_id: str) -> UserMessageBlock:
    """
    Blocks a user solely from delivering new messages to `blocker` ('Block on getting messages').
    Not a full social user block: the opposite user can still view profiles and send messages,
    but those new messages will never be received by `blocker`.
    """
    from apps.messaging.selectors import resolve_user_instance

    target_user = resolve_user_instance(str(target_user_id))
    if target_user.id == blocker.id:
        raise DomainValidationError("You cannot block yourself from messages.")

    block_obj, _ = UserMessageBlock.objects.get_or_create(
        blocker=blocker,
        blocked_user=target_user,
    )
    return block_obj


@transaction.atomic
def unblock_user_on_messages(blocker: User, target_user_id: str) -> bool:
    """Removes a message-only block ('Block on getting messages') for `blocker`."""
    try:
        target_uuid = uuid.UUID(str(target_user_id))
    except (ValueError, TypeError, AttributeError):
        raise DomainValidationError("Invalid user_id.")

    deleted_count, _ = UserMessageBlock.objects.filter(
        blocker=blocker,
        blocked_user_id=target_uuid,
    ).delete()
    if deleted_count == 0:
        raise ResourceNotFoundError("Message block record not found.")
    return True


@transaction.atomic
def delete_user_messaging_data(user: User) -> int:
    """
    Deletes all conversations and message history involving `user`,
    along with their E2EE device keys, Pin Code backups, PIN sessions, and message blocks.
    Called immediately when a user deletes their account.
    """
    deleted_convs, _ = Conversation.objects.filter(
        Q(user_a=user) | Q(user_b=user)
    ).delete()

    UserDeviceKey.objects.filter(user=user).delete()
    UserE2EEBackup.objects.filter(user=user).delete()
    UserPinSession.objects.filter(user=user).delete()
    UserMessageBlock.objects.filter(Q(blocker=user) | Q(blocked_user=user)).delete()
    MessageSearchToken.objects.filter(owner_user=user).delete()
    MessageDeliveryReceipt.objects.filter(user=user).delete()
    return deleted_convs


@transaction.atomic
def mark_conversation_as_read(
    conversation: Conversation,
    user: User,
    gym: Optional[Gym] = None,
    up_to_message_id: Optional[str] = None,
) -> int:
    """
    Marks messages in a conversation as read by the user (or gym context).
    Resets participant unread count and creates delivery receipts.
    Broadcasts real-time read receipt to conversation participants.
    """
    assert_can_access_conversation(user, conversation, gym_context=gym)

    now = timezone.now()

    if gym:
        participant = ConversationParticipant.objects.filter(conversation=conversation, gym=gym).first()
    else:
        participant = ConversationParticipant.objects.filter(conversation=conversation, user=user).first()

    if participant:
        participant.unread_count = 0
        participant.last_read_at = now
        if up_to_message_id:
            participant.last_read_message_id = up_to_message_id
        participant.save(update_fields=["unread_count", "last_read_at", "last_read_message_id", "updated_at"])

    # Update unread messages sent by others (excluding hidden messages)
    messages_qs = conversation.messages.filter(
        delivery_status__in=[MessageDeliveryStatusEnum.SENT, MessageDeliveryStatusEnum.DELIVERED]
    ).exclude(hidden_for_user=user)
    if gym:
        messages_qs = messages_qs.exclude(sender_gym=gym)
    else:
        messages_qs = messages_qs.exclude(sender_user=user)

    updated_count = messages_qs.update(
        delivery_status=MessageDeliveryStatusEnum.READ,
        read_at=now,
    )

    # Realtime notification of read receipt
    receipt_data = {
        "conversation_id": str(conversation.id),
        "read_by_user_id": str(user.id),
        "read_by_gym_id": str(gym.id) if gym else None,
        "timestamp": now.isoformat(),
        "read_count": updated_count,
    }
    broadcast_realtime_event(
        f"chat_conversation_{conversation.id}",
        "chat_read_receipt",
        receipt_data,
    )

    if not gym:
        broadcast_realtime_event(
            f"chat_user_{user.id}",
            "chat_unread_count",
            {"conversation_id": str(conversation.id)},
        )

    return updated_count
