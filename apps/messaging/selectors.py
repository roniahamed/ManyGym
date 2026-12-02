"""
Read-side queries and selectors for End-to-End Encrypted Messaging.
Provides optimized, N+1-safe queries for conversations, message histories, and public key bundles.
"""

import uuid
from typing import Optional, List, Dict, Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q, QuerySet, Value, Count, Max, Prefetch
from django.db.models.functions import Concat
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.users.models import User, UserProfile, UserFollow, UserBlockedUser
from apps.gyms.models import Gym
from apps.messaging.models import (
    UserDeviceKey,
    GymDeviceKey,
    UserE2EEBackup,
    UserMessageBlock,
    Conversation,
    ConversationParticipant,
    EncryptedMessage,
    MessageSearchToken,
)
from apps.messaging.permissions import assert_can_access_conversation
from apps.messaging.services.backup_services import (
    PIN_SESSION_LIFETIME_DAYS,
    extract_raw_bearer_token,
    get_active_pin_session,
    is_pin_session_active,
    resolve_pin_session_key,
)
from common.enums import (
    ConversationContainerEnum,
    ConversationTypeEnum,
    UserAudienceMessagingEnum,
)
from common.exceptions import DomainValidationError, PermissionDeniedError, ResourceNotFoundError


def resolve_user_instance(identifier: str) -> User:
    """
    Seamlessly resolves a User whether the caller provides:
    - User.id (Account UUID)
    - UserProfile.id (Profile UUID)
    """
    try:
        uuid_val = uuid.UUID(str(identifier))
    except (ValueError, TypeError, AttributeError):
        raise ResourceNotFoundError("Invalid user identifier format.")

    # 1. Match User by primary account id
    user = User.objects.filter(id=uuid_val).first()
    if user:
        return user

    # 2. Match User via linked UserProfile id
    profile = UserProfile.objects.select_related("user").filter(id=uuid_val).first()
    if profile and profile.user:
        return profile.user

    raise ResourceNotFoundError("User not found.")


def get_user_public_key_bundle(user_identifier: str) -> List[Dict[str, Any]]:
    """
    Returns active public cryptographic key bundles for all registered devices of a user.
    Supports either account user_id or profile_id.
    """
    user = resolve_user_instance(user_identifier)
    keys = UserDeviceKey.objects.filter(
        user=user,
        is_active=True,
    ).values(
        "device_id",
        "device_name",
        "algorithm",
        "identity_key",
        "signed_prekey",
        "signed_prekey_signature",
        "one_time_prekeys",
    )
    return list(keys)


def get_user_e2ee_backup_public_key(user_identifier: str) -> Optional[Dict[str, Any]]:
    """
    Returns the user's active E2EE Master/Backup public key metadata (if configured),
    allowing senders to wrap message session keys so the recipient's future new devices can decrypt history.
    """
    user = resolve_user_instance(user_identifier)
    backup = (
        UserE2EEBackup.objects.filter(user=user, is_active=True)
        .values("backup_public_key", "backup_key_fingerprint", "key_version")
        .first()
    )
    return backup


def get_user_e2ee_backup_status(
    user: User,
    request=None,
    device_id: str = "",
    raw_token: str = "",
) -> Dict[str, Any]:
    """Returns personal user Pin Code / E2EE backup status, KDF parameters, and 30-day session status."""
    backup = UserE2EEBackup.objects.filter(user=user, is_active=True).first()
    if not backup:
        return {
            "has_backup": False,
            "has_pin_code": False,
            "can_set_pin": True,
            "pin_session_active": True,
            "pin_required": False,
            "pin_session_expires_at": None,
            "pin_session_lifetime_days": PIN_SESSION_LIFETIME_DAYS,
            "secret_type": None,
            "pin_length": 5,
            "kdf_algorithm": None,
            "kdf_iterations": None,
            "cipher_algorithm": None,
            "salt": None,
            "backup_public_key": None,
            "backup_key_fingerprint": None,
            "key_version": 0,
            "failed_attempts": 0,
            "max_attempts": 10,
            "remaining_attempts": 10,
            "is_locked": False,
            "locked_until": None,
            "requires_auth_proof": False,
            "has_recovery_bundle": False,
            "last_restored_at": None,
        }

    eff_raw_token = (raw_token or "").strip() or extract_raw_bearer_token(request)
    session_key, _ = resolve_pin_session_key(request=request, device_id=device_id, raw_token=eff_raw_token)
    active_session = get_active_pin_session(user, session_key=session_key, raw_token=eff_raw_token)
    pin_session_active = active_session is not None

    now = timezone.now()
    is_locked = bool(backup.locked_until and backup.locked_until > now)
    remaining = 0 if is_locked else max(0, backup.max_attempts - backup.failed_attempts)
    return {
        "has_backup": True,
        "has_pin_code": True,
        "can_set_pin": False,
        "pin_session_active": pin_session_active,
        "pin_required": not pin_session_active,
        "pin_session_expires_at": active_session.expires_at if active_session else None,
        "pin_session_lifetime_days": PIN_SESSION_LIFETIME_DAYS,
        "secret_type": backup.secret_type,
        "pin_length": backup.pin_length,
        "kdf_algorithm": backup.kdf_algorithm,
        "kdf_iterations": backup.kdf_iterations,
        "cipher_algorithm": backup.cipher_algorithm,
        "salt": backup.salt,
        "backup_public_key": backup.backup_public_key,
        "backup_key_fingerprint": backup.backup_key_fingerprint,
        "key_version": backup.key_version,
        "failed_attempts": backup.failed_attempts,
        "max_attempts": backup.max_attempts,
        "remaining_attempts": remaining,
        "is_locked": is_locked,
        "locked_until": backup.locked_until,
        "requires_auth_proof": bool(backup.verifier_hash),
        "has_recovery_bundle": bool(backup.recovery_encrypted_bundle),
        "last_restored_at": backup.last_restored_at,
    }


def get_user_e2ee_backup_for_fetch(user: User) -> UserE2EEBackup:
    """Fetches the personal user's active Pin Code / E2EE backup record, enforcing lockout checks."""
    backup = UserE2EEBackup.objects.filter(user=user, is_active=True).first()
    if not backup:
        raise ResourceNotFoundError("No active Pin Code backup found for this account.")
    if backup.locked_until and backup.locked_until > timezone.now():
        raise PermissionDeniedError(
            "Pin Code backup is temporarily locked due to too many failed attempts.",
            details={
                "is_locked": True,
                "locked_until": backup.locked_until.isoformat(),
            },
        )
    return backup


def search_people_to_message(
    user: User,
    query: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """
    Searches people to message strictly from the authenticated user's Follows + Followers.
    Deduplicates mutual connections, excludes self, blocked users, and deleted/deactivated accounts,
    and enriches results with existing conversation IDs and E2EE readiness in constant queries.
    """
    if query is not None and "\x00" in query:
        raise DomainValidationError("Null characters are not allowed in search query.")

    safe_limit = min(max(int(limit or 20), 1), 50)

    follow_pairs = UserFollow.objects.filter(
        Q(follower=user) | Q(followed_user=user)
    ).values_list("follower_id", "followed_user_id")

    following_ids = set()
    follower_ids = set()
    for f_id, t_id in follow_pairs:
        if f_id == user.id and t_id != user.id:
            following_ids.add(t_id)
        if t_id == user.id and f_id != user.id:
            follower_ids.add(f_id)

    candidate_ids = following_ids | follower_ids

    if not candidate_ids:
        return []

    blocked_pairs = UserBlockedUser.objects.filter(
        Q(blocker=user, blocked_user_id__in=candidate_ids)
        | Q(blocked_user=user, blocker_id__in=candidate_ids)
    ).values_list("blocker_id", "blocked_user_id")
    blocked_ids = set()
    for blocker_id, blocked_user_id in blocked_pairs:
        if blocker_id != user.id:
            blocked_ids.add(blocker_id)
        if blocked_user_id != user.id:
            blocked_ids.add(blocked_user_id)

    allowed_ids = candidate_ids - blocked_ids
    if not allowed_ids:
        return []

    qs = (
        User.objects.filter(id__in=allowed_ids, is_active=True)
        .exclude(settings__is_deleted=True)
        .exclude(settings__is_deactivated=True)
        .select_related("profile", "settings")
        .only(
            "id",
            "email",
            "first_name",
            "last_name",
            "profile__id",
            "profile__avatar_url",
            "profile__is_private",
            "settings__id",
            "settings__who_can_message",
        )
    )

    if query and query.strip():
        q = query.strip()
        qs = qs.annotate(
            full_name_concat=Concat("first_name", Value(" "), "last_name")
        ).filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(full_name_concat__icontains=q)
            | Q(email__icontains=q)
        )

    matched_users = list(qs.order_by("first_name", "last_name")[:safe_limit])
    if not matched_users:
        return []

    matched_ids = [u.id for u in matched_users]

    # Batch-resolve existing 1-on-1 conversations
    conv_rows = Conversation.objects.filter(
        conversation_type=ConversationTypeEnum.USER_TO_USER
    ).filter(
        Q(user_a=user, user_b_id__in=matched_ids)
        | Q(user_b=user, user_a_id__in=matched_ids)
    ).values_list("id", "user_a_id", "user_b_id")

    conv_by_peer: Dict[uuid.UUID, str] = {}
    for conv_id, ua_id, ub_id in conv_rows:
        peer_id = ub_id if ua_id == user.id else ua_id
        conv_by_peer[peer_id] = str(conv_id)

    # Batch-resolve E2EE readiness (device key or backup public key)
    device_key_user_ids = set(
        UserDeviceKey.objects.filter(user_id__in=matched_ids, is_active=True)
        .values_list("user_id", flat=True)
    )
    backup_key_user_ids = set(
        UserE2EEBackup.objects.filter(user_id__in=matched_ids, is_active=True)
        .values_list("user_id", flat=True)
    )

    results: List[Dict[str, Any]] = []
    for target in matched_users:
        is_following = target.id in following_ids
        is_follower = target.id in follower_ids
        if is_following and is_follower:
            relationship = "mutual"
        elif is_following:
            relationship = "following"
        else:
            relationship = "follower"

        setting = getattr(target, "settings", None)
        policy = getattr(setting, "who_can_message", UserAudienceMessagingEnum.FOLLOWERS)
        if policy == UserAudienceMessagingEnum.NO_ONE:
            can_message = False
        elif policy == UserAudienceMessagingEnum.FOLLOWERS:
            can_message = is_following
        else:
            can_message = True

        profile = getattr(target, "profile", None)
        full_name = f"{target.first_name} {target.last_name}".strip()
        results.append(
            {
                "user_id": str(target.id),
                "profile_id": str(profile.id) if profile else None,
                "email": target.email,
                "first_name": target.first_name,
                "last_name": target.last_name,
                "full_name": full_name,
                "avatar_url": getattr(profile, "avatar_url", None),
                "is_private": getattr(profile, "is_private", False),
                "is_following": is_following,
                "is_follower": is_follower,
                "relationship": relationship,
                "can_message": can_message,
                "conversation_id": conv_by_peer.get(target.id),
                "has_e2ee_keys": (target.id in device_key_user_ids) or (target.id in backup_key_user_ids),
            }
        )

    return results


def get_gym_public_key_bundle(gym_id: str) -> List[Dict[str, Any]]:
    """
    Returns active public cryptographic key bundles for a gym entity.
    Validates UUID format and verifies gym existence.
    """
    try:
        uuid_val = uuid.UUID(str(gym_id))
    except (ValueError, TypeError, AttributeError):
        raise ResourceNotFoundError("Invalid gym identifier format.")

    if not Gym.objects.filter(id=uuid_val).exists():
        raise ResourceNotFoundError("Gym not found.")

    keys = GymDeviceKey.objects.filter(
        gym_id=uuid_val,
        is_active=True,
    ).values(
        "device_id",
        "device_name",
        "algorithm",
        "identity_key",
        "signed_prekey",
        "signed_prekey_signature",
        "one_time_prekeys",
    )
    return list(keys)


def list_conversations_for_entity(
    user: User,
    gym: Optional[Gym] = None,
    limit: Optional[int] = None,
    container: Optional[str] = ConversationContainerEnum.INBOX,
) -> QuerySet[Conversation]:
    """
    Retrieves conversations for an entity filtered by container ('inbox', 'archived', 'spam', 'requests', or 'all')
    with zero N+1 queries.
    """
    normalized_container = (container or ConversationContainerEnum.INBOX).strip().lower()
    if normalized_container == "all":
        base_filter = (
            Q(participants__gym=gym)
            if gym
            else Q(participants__user=user)
        )
    else:
        valid_containers = {
            ConversationContainerEnum.INBOX,
            ConversationContainerEnum.ARCHIVED,
            ConversationContainerEnum.SPAM,
            ConversationContainerEnum.REQUESTS,
        }
        if normalized_container not in valid_containers:
            raise DomainValidationError(
                f"Invalid container '{container}'. Choose 'inbox', 'archived', 'spam', 'requests', or 'all'."
            )
        base_filter = (
            Q(participants__gym=gym, participants__container=normalized_container)
            if gym
            else Q(participants__user=user, participants__container=normalized_container)
        )

    qs = (
        Conversation.objects.filter(base_filter)
        .distinct()
        .select_related(
            "user_a",
            "user_a__profile",
            "user_a__settings",
            "user_b",
            "user_b__profile",
            "user_b__settings",
            "gym_a",
            "gym_b",
        )
        .prefetch_related(
            Prefetch(
                "participants",
                queryset=ConversationParticipant.objects.select_related(
                    "user__profile",
                    "user__settings",
                    "gym",
                ),
            )
        )
        .order_by("-last_message_at", "-created_at")
    )

    if limit is not None and limit > 0:
        qs = qs[:limit]

    return qs


def get_conversation_block_context(
    user: User,
    conversations: List[Conversation],
    gym: Optional[Gym] = None,
) -> Dict[str, set]:
    """
    Batch-resolves which peer users in `conversations` are blocked by `user`
    (via full UserBlockedUser or message-only UserMessageBlock) in at most 2 queries.
    """
    if gym or not user or not getattr(user, "is_authenticated", False):
        return {"blocked_user_ids": set(), "message_blocked_user_ids": set()}

    peer_ids = set()
    for conv in conversations:
        if conv.conversation_type == ConversationTypeEnum.USER_TO_USER:
            peer_id = conv.user_b_id if conv.user_a_id == user.id else conv.user_a_id
            if peer_id:
                peer_ids.add(peer_id)

    if not peer_ids:
        return {"blocked_user_ids": set(), "message_blocked_user_ids": set()}

    blocked_user_ids = set(
        UserBlockedUser.objects.filter(blocker=user, blocked_user_id__in=peer_ids)
        .values_list("blocked_user_id", flat=True)
    )
    message_blocked_user_ids = set(
        UserMessageBlock.objects.filter(blocker=user, blocked_user_id__in=peer_ids)
        .values_list("blocked_user_id", flat=True)
    )
    return {
        "blocked_user_ids": blocked_user_ids,
        "message_blocked_user_ids": message_blocked_user_ids,
    }


def get_conversation_by_id(
    conversation_id: str,
    user: User,
    gym: Optional[Gym] = None,
    prefetch_participants: bool = True,
) -> Conversation:
    """
    Retrieves a single conversation, verifying that the requesting user/gym has access.
    Handles UUID format validation safely.
    Allows skipping prefetching participants when only validating access or dispatching messages.
    """
    try:
        uuid_val = uuid.UUID(str(conversation_id))
    except (ValueError, TypeError, AttributeError):
        raise ResourceNotFoundError("Conversation not found.")

    try:
        qs = Conversation.objects.select_related("gym_a", "gym_b")
        if prefetch_participants:
            qs = qs.select_related(
                "user_a",
                "user_a__profile",
                "user_a__settings",
                "user_b",
                "user_b__profile",
                "user_b__settings",
            ).prefetch_related(
                Prefetch(
                    "participants",
                    queryset=ConversationParticipant.objects.select_related(
                        "user__profile",
                        "user__settings",
                        "gym",
                    ),
                )
            )
        else:
            qs = qs.only("id", "conversation_type", "user_a_id", "user_b_id", "gym_a_id", "gym_b_id")

        conversation = qs.get(id=uuid_val)
    except (Conversation.DoesNotExist, DjangoValidationError, ValueError):
        raise ResourceNotFoundError("Conversation not found.")

    assert_can_access_conversation(user, conversation, gym_context=gym)
    return conversation


def _message_cursor_filter(conversation: Conversation, cursor_value: str, lookup: str):
    """Resolves either a message UUID or an ISO-8601 datetime string into a timestamp cursor."""
    if not cursor_value:
        return None
    val = str(cursor_value).strip()
    try:
        msg_uuid = uuid.UUID(val)
        msg_ts = (
            EncryptedMessage.objects.filter(conversation=conversation, id=msg_uuid)
            .values_list("sent_at", flat=True)
            .first()
        )
        if msg_ts is None:
            raise ResourceNotFoundError("Cursor message not found in this conversation.")
        return Q(**{f"sent_at__{lookup}": msg_ts}) | Q(sent_at=msg_ts, **{f"id__{lookup}": msg_uuid})
    except (ValueError, TypeError):
        dt = parse_datetime(val)
        if dt is None:
            raise DomainValidationError("Invalid cursor format. Provide a message UUID or ISO-8601 timestamp.")
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_current_timezone())
        return Q(**{f"sent_at__{lookup}": dt})


def list_conversation_messages(
    conversation_id: str,
    user: User,
    gym: Optional[Gym] = None,
    limit: int = 50,
    before: Optional[str] = None,
    after: Optional[str] = None,
    order: str = "asc",
    pin_session_active: Optional[bool] = None,
) -> QuerySet[EncryptedMessage]:
    """
    Retrieves encrypted messages for a conversation for client decryption & new-device history sync.
    - Excludes messages hidden for the requesting user (block on getting messages / user block).
    - If the conversation is personal E2EE (user_to_user) and the user's 30-day Pin Code session is not active,
      withholds all E2EE message history and new messages until Pin Code is activated.
    """
    conversation = get_conversation_by_id(conversation_id, user, gym=gym, prefetch_participants=False)

    if conversation.conversation_type == ConversationTypeEnum.USER_TO_USER and not gym:
        if pin_session_active is None:
            pin_session_active = is_pin_session_active(user)
        if not pin_session_active:
            return EncryptedMessage.objects.none()

    qs = (
        EncryptedMessage.objects.filter(conversation=conversation)
        .select_related("sender_user", "sender_user__settings", "sender_gym")
        .only(
            "id",
            "conversation_id",
            "sender_type",
            "sender_user_id",
            "sender_user__id",
            "sender_user__first_name",
            "sender_user__last_name",
            "sender_user__status",
            "sender_user__settings__is_deactivated",
            "sender_gym_id",
            "sender_gym__id",
            "sender_gym__name",
            "sender_device_id",
            "is_encrypted",
            "plaintext",
            "ciphertext",
            "nonce",
            "ephemeral_public_key",
            "recipient_key_fingerprint",
            "encrypted_keys",
            "delivery_status",
            "sent_at",
            "delivered_at",
            "read_at",
        )
    )

    if not gym:
        qs = qs.exclude(hidden_for_user=user)

    if before:
        qs = qs.filter(_message_cursor_filter(conversation, before, "lt"))
    if after:
        qs = qs.filter(_message_cursor_filter(conversation, after, "gt"))

    ordering = "-sent_at" if str(order).lower() == "desc" else "sent_at"
    return qs.order_by(ordering, "-id" if ordering == "-sent_at" else "id")[:limit]


def get_unread_conversations_count(
    user: User,
    gym: Optional[Gym] = None,
    pin_session_active: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Calculates the browser tab and message menu badge indication:
    Number of message indication = total user conversations (in Inbox) with new/unread messages.
    Excludes Archived, Spam, and Requests containers.
    Excludes personal E2EE conversations while the user's Pin Code session is locked.
    """
    if gym:
        qs = ConversationParticipant.objects.filter(
            gym=gym,
            container=ConversationContainerEnum.INBOX,
            unread_count__gt=0,
        )
        pin_locked = False
    else:
        if pin_session_active is None:
            pin_session_active = is_pin_session_active(user)
        pin_locked = not pin_session_active
        qs = ConversationParticipant.objects.filter(
            user=user,
            container=ConversationContainerEnum.INBOX,
            unread_count__gt=0,
        )
        if pin_locked:
            qs = qs.exclude(conversation__conversation_type=ConversationTypeEnum.USER_TO_USER)

    count = qs.count()
    return {
        "unread_conversations_count": count,
        "unread_conversations": count,
        "browser_tab_title": f"Manygym ({count})" if count > 0 else "Manygym",
        "pin_locked": pin_locked,
    }


def list_message_blocked_users(user: User) -> QuerySet[UserMessageBlock]:
    """Lists users blocked solely from delivering messages to `user`."""
    return (
        UserMessageBlock.objects.filter(blocker=user)
        .select_related("blocked_user", "blocked_user__profile")
        .order_by("-created_at")
    )


def search_chat_history(
    user: User,
    tokens: Optional[List[str]] = None,
    query: Optional[str] = None,
    gym: Optional[Gym] = None,
    conversation_id: Optional[str] = None,
    match_mode: str = "all",
    limit: int = 20,
    matches_per_chat: int = 5,
    pin_session_active: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    WhatsApp-style chat history search across conversations:
    - Personal E2EE chats: matches blinded HMAC-SHA256 keyword `tokens`.
    - Non-E2EE Gym chats (user_to_gym, gym_to_gym): also supports plain keyword `query` (`q`).
    Respects Pin Code session lock and hidden messages.
    """
    cleaned_tokens: List[str] = []
    seen = set()
    for tok in tokens or []:
        if not isinstance(tok, str):
            raise DomainValidationError("Each search token must be a string.")
        val = tok.strip()
        if not val:
            continue
        if len(val) > 128:
            raise DomainValidationError("Search token exceeds maximum length of 128 characters.")
        if val not in seen:
            seen.add(val)
            cleaned_tokens.append(val)
        if len(cleaned_tokens) >= 20:
            break

    clean_query = query.strip() if isinstance(query, str) else ""
    if "\x00" in clean_query:
        raise DomainValidationError("Null characters are not allowed in search query.")

    if not cleaned_tokens and not clean_query:
        raise DomainValidationError("Provide at least one blinded search token or a plaintext keyword 'q'.")

    safe_limit = min(max(int(limit or 20), 1), 50)
    safe_matches_per_chat = min(max(int(matches_per_chat or 5), 1), 20)
    normalized_mode = (match_mode or "all").strip().lower()
    if normalized_mode not in ("all", "any"):
        raise DomainValidationError("match_mode must be 'all' or 'any'.")

    target_conv = None
    if conversation_id:
        target_conv = get_conversation_by_id(str(conversation_id), user, gym=gym, prefetch_participants=False)

    if not gym and pin_session_active is None:
        pin_session_active = is_pin_session_active(user)

    # Scope to conversations accessible by the user (or active gym context)
    if gym:
        conv_access_q = (
            Q(conversation__gym_a=gym)
            | Q(conversation__gym_b=gym)
            | Q(conversation__participants__gym=gym)
        )
        owner_q = Q(owner_gym=gym) | Q(owner_user__isnull=True, owner_gym__isnull=True)
    else:
        conv_access_q = (
            Q(conversation__user_a=user)
            | Q(conversation__user_b=user)
            | Q(conversation__participants__user=user)
        )
        owner_q = Q(owner_user=user) | Q(owner_user__isnull=True, owner_gym__isnull=True)

    matching_id_filter = Q()
    if cleaned_tokens:
        token_qs = MessageSearchToken.objects.filter(
            conv_access_q,
            owner_q,
            token_hash__in=cleaned_tokens,
        )
        if target_conv:
            token_qs = token_qs.filter(conversation=target_conv)

        if normalized_mode == "all" and len(cleaned_tokens) > 1:
            matching_msg_ids_qs = (
                token_qs.values("message_id")
                .annotate(tok_cnt=Count("token_hash", distinct=True))
                .filter(tok_cnt=len(cleaned_tokens))
                .values("message_id")
            )
        else:
            matching_msg_ids_qs = token_qs.values("message_id").distinct()
        matching_id_filter |= Q(id__in=matching_msg_ids_qs)

    if clean_query:
        plain_qs = EncryptedMessage.objects.filter(
            conv_access_q,
            is_encrypted=False,
            plaintext__icontains=clean_query,
        )
        if target_conv:
            plain_qs = plain_qs.filter(conversation=target_conv)
        matching_id_filter |= Q(id__in=plain_qs.values("id"))

    base_msg_qs = EncryptedMessage.objects.filter(matching_id_filter)
    if not gym:
        base_msg_qs = base_msg_qs.exclude(hidden_for_user=user)
        if not pin_session_active:
            base_msg_qs = base_msg_qs.exclude(conversation__conversation_type=ConversationTypeEnum.USER_TO_USER)

    # Aggregate matches per conversation ordered by latest match timestamp
    conv_aggs = list(
        base_msg_qs.values("conversation_id")
        .annotate(
            match_count=Count("id", distinct=True),
            latest_match_at=Max("sent_at"),
        )
        .order_by("-latest_match_at")[:safe_limit]
    )

    if not conv_aggs:
        return {
            "total_conversations": 0,
            "total_matches": 0,
            "results": [],
        }

    top_conv_ids = [row["conversation_id"] for row in conv_aggs]

    # Fetch conversation objects with N+1-safe prefetching
    conv_objs = (
        Conversation.objects.filter(id__in=top_conv_ids)
        .select_related(
            "user_a",
            "user_a__profile",
            "user_a__settings",
            "user_b",
            "user_b__profile",
            "user_b__settings",
            "gym_a",
            "gym_b",
        )
        .prefetch_related(
            Prefetch(
                "participants",
                queryset=ConversationParticipant.objects.select_related(
                    "user__profile",
                    "user__settings",
                    "gym",
                ),
            )
        )
    )
    conv_map = {c.id: c for c in conv_objs}

    # Fetch matching messages across the top conversations in 1 query
    matched_messages = list(
        base_msg_qs.filter(conversation_id__in=top_conv_ids)
        .select_related("sender_user", "sender_user__settings", "sender_gym")
        .order_by("-sent_at")
    )

    msgs_by_conv: Dict[uuid.UUID, List[EncryptedMessage]] = {cid: [] for cid in top_conv_ids}
    for msg in matched_messages:
        bucket = msgs_by_conv.get(msg.conversation_id)
        if bucket is not None and len(bucket) < safe_matches_per_chat:
            bucket.append(msg)

    total_matches = sum(row["match_count"] for row in conv_aggs)
    results = []
    for row in conv_aggs:
        cid = row["conversation_id"]
        conv_obj = conv_map.get(cid)
        if not conv_obj:
            continue
        results.append(
            {
                "conversation": conv_obj,
                "match_count": row["match_count"],
                "latest_match_at": row["latest_match_at"],
                "matches": msgs_by_conv.get(cid, []),
            }
        )

    return {
        "total_conversations": len(results),
        "total_matches": total_matches,
        "results": results,
    }
