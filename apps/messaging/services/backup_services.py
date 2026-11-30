import os
from datetime import timedelta
from typing import Optional, Dict, Any, List, Tuple
from django.contrib.auth.hashers import make_password, check_password
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.authentication.services import hash_token_string
from apps.users.models import User, OTPVerification
from apps.users.services.auth_services import generate_numeric_otp
from apps.users.services.security_services import mask_email
from apps.users.tasks import send_email_task
from apps.messaging.crypto import (
    b64_decode,
    b64_encode,
    calculate_key_fingerprint,
    decrypt_backup_bundle,
    derive_backup_keys,
    encrypt_backup_bundle,
    generate_x25519_keypair,
    validate_pin_code,
)
from apps.messaging.models import UserE2EEBackup, UserDeviceKey, UserPinSession
from apps.messaging.services.device_key_services import broadcast_realtime_event, register_user_device_key
from common.exceptions import (
    DomainValidationError,
    PermissionDeniedError,
    ResourceConflictError,
    ResourceNotFoundError,
)
from common.security import hash_otp


LOCKOUT_MINUTES = 30
PIN_SESSION_LIFETIME_DAYS = 7
ALLOWED_KDF_ALGORITHMS = {"pbkdf2_sha256", "argon2id"}
ALLOWED_CIPHER_ALGORITHMS = {"chacha20_poly1305", "aes_256_gcm"}


def extract_raw_bearer_token(request) -> str:
    """Extracts the raw JWT Bearer token from an HTTP request if present."""
    if request is None:
        return ""
    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if isinstance(auth_header, str) and auth_header.startswith("Bearer "):
        return auth_header.split(" ", 1)[1].strip()
    return ""


def resolve_pin_session_key(
    request=None,
    device_id: str = "",
    raw_token: str = "",
) -> Tuple[str, str]:
    """
    Resolves (session_key, resolved_device_id) for 7-day Pin Code session tracking.
    Priority: explicit device_id -> header X-Device-Id -> query/body device_id -> JWT device_id claim -> token hash.
    """
    resolved_device_id = (device_id or "").strip()

    if not resolved_device_id and request is not None:
        header_dev = request.META.get("HTTP_X_DEVICE_ID", "")
        if isinstance(header_dev, str) and header_dev.strip():
            resolved_device_id = header_dev.strip()

    if not resolved_device_id and request is not None:
        qp = getattr(request, "query_params", None)
        if qp and qp.get("device_id"):
            resolved_device_id = str(qp.get("device_id")).strip()

    if not resolved_device_id and request is not None:
        data = getattr(request, "data", None)
        if isinstance(data, dict) and isinstance(data.get("device_id"), str) and data["device_id"].strip():
            resolved_device_id = data["device_id"].strip()

    if not resolved_device_id and request is not None:
        auth = getattr(request, "auth", None)
        if auth is not None and hasattr(auth, "get"):
            claim_dev = auth.get("device_id", "")
            if isinstance(claim_dev, str) and claim_dev.strip():
                resolved_device_id = claim_dev.strip()

    effective_raw_token = (raw_token or "").strip() or extract_raw_bearer_token(request)

    if resolved_device_id:
        return f"device:{resolved_device_id[:100]}", resolved_device_id[:100]
    if effective_raw_token:
        return f"token:{hash_token_string(effective_raw_token)}", ""
    return "default", ""


def user_has_active_e2ee_backup(user: User) -> bool:
    """Checks whether the user has an active Pin Code E2EE backup (cache-backed, signal-invalidated)."""
    cache_key = f"e2ee_has_backup:{user.id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return bool(cached)
    exists = UserE2EEBackup.objects.filter(user=user, is_active=True).exists()
    cache.set(cache_key, exists, timeout=300)
    return exists


def get_active_pin_session(
    user: User,
    session_key: str = "default",
    raw_token: str = "",
) -> Optional[UserPinSession]:
    """Returns an active non-expired 7-day UserPinSession for the given session_key or token."""
    now = timezone.now()
    keys = [session_key] if session_key else []
    if (not session_key or session_key == "default") and raw_token:
        tok_key = f"token:{hash_token_string(raw_token)}"
        if tok_key not in keys:
            keys.append(tok_key)
    if not keys:
        keys = ["default"]

    return (
        UserPinSession.objects.filter(
            user=user,
            session_key__in=keys,
            is_active=True,
            expires_at__gt=now,
        )
        .order_by("-expires_at")
        .first()
    )


def is_pin_session_active(
    user: User,
    request=None,
    device_id: str = "",
    raw_token: str = "",
    session_key: Optional[str] = None,
) -> bool:
    """
    Returns True if:
    - The user has not configured a Pin Code yet, OR
    - The current device_id/token has an active non-expired (7-day) Pin Code session.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return True

    if not user_has_active_e2ee_backup(user):
        return True

    eff_raw_token = (raw_token or "").strip() or extract_raw_bearer_token(request)
    if session_key is None:
        session_key, _ = resolve_pin_session_key(request=request, device_id=device_id, raw_token=eff_raw_token)

    keys_to_check = [session_key]
    if session_key == "default" and eff_raw_token:
        tok_key = f"token:{hash_token_string(eff_raw_token)}"
        if tok_key not in keys_to_check:
            keys_to_check.append(tok_key)

    now_ts = timezone.now().timestamp()
    for key in keys_to_check:
        c_key = f"e2ee_pin_sess:{user.id}:{key}"
        cached_exp = cache.get(c_key)
        if cached_exp is not None:
            if float(cached_exp) > now_ts:
                return True
            continue

    session = get_active_pin_session(user, session_key=session_key, raw_token=eff_raw_token)
    if session:
        ttl = max(1, min(int((session.expires_at - timezone.now()).total_seconds()), 300))
        cache.set(f"e2ee_pin_sess:{user.id}:{session.session_key}", session.expires_at.timestamp(), timeout=ttl)
        return True

    for key in keys_to_check:
        cache.set(f"e2ee_pin_sess:{user.id}:{key}", 0.0, timeout=60)
    return False


def activate_pin_session(
    user: User,
    session_key: str = "default",
    device_id: str = "",
    raw_token: str = "",
) -> UserPinSession:
    """Activates (or refreshes) a 7-day Pin Code session for the user's device and/or token."""
    now = timezone.now()
    expires_at = now + timedelta(days=PIN_SESSION_LIFETIME_DAYS)
    clean_dev = (device_id or "").strip()[:100]

    keys_to_activate = []
    if clean_dev:
        keys_to_activate.append(f"device:{clean_dev}")
    if raw_token:
        tok_key = f"token:{hash_token_string(raw_token)}"
        if tok_key not in keys_to_activate:
            keys_to_activate.append(tok_key)
    if session_key and session_key not in keys_to_activate:
        keys_to_activate.append(session_key)
    if not keys_to_activate:
        keys_to_activate.append("default")

    primary_session = None
    for key in keys_to_activate:
        sess, _ = UserPinSession.objects.update_or_create(
            user=user,
            session_key=key,
            defaults={
                "device_id": clean_dev,
                "activated_at": now,
                "expires_at": expires_at,
                "is_active": True,
            },
        )
        if primary_session is None:
            primary_session = sess

    return primary_session


def _build_encrypted_bundle_from_pin(
    pin_code: str,
    backup_public_key: str = "",
    encrypted_key_bundle: str = "",
    nonce: str = "",
    salt: str = "",
    kdf_iterations: int = 310000,
    auth_proof: str = "",
) -> Dict[str, Any]:
    """Validates a 5-digit Pin Code and returns encrypted backup bundle fields."""
    validate_pin_code(pin_code)
    if not (encrypted_key_bundle and nonce and salt and backup_public_key):
        master_priv, master_pub = generate_x25519_keypair()
        search_key = os.urandom(32)
        bundle_payload = {
            "master_private_key": b64_encode(master_priv),
            "master_public_key": master_pub,
            "search_key": b64_encode(search_key),
        }
        enc = encrypt_backup_bundle(bundle_payload, secret=pin_code, iterations=kdf_iterations)
        return {
            "backup_public_key": master_pub,
            "encrypted_key_bundle": enc["encrypted_key_bundle"],
            "nonce": enc["nonce"],
            "salt": enc["salt"],
            "kdf_algorithm": enc["kdf_algorithm"],
            "cipher_algorithm": enc["cipher_algorithm"],
            "auth_proof": enc["auth_proof"],
        }

    if not auth_proof:
        _, auth_proof = derive_backup_keys(
            secret=pin_code,
            salt=b64_decode(salt),
            iterations=kdf_iterations,
        )
    return {
        "backup_public_key": backup_public_key,
        "encrypted_key_bundle": encrypted_key_bundle,
        "nonce": nonce,
        "salt": salt,
        "kdf_algorithm": None,
        "cipher_algorithm": None,
        "auth_proof": auth_proof,
    }


@transaction.atomic
def set_user_e2ee_backup(
    user: User,
    backup_public_key: str = "",
    encrypted_key_bundle: str = "",
    nonce: str = "",
    salt: str = "",
    kdf_algorithm: str = "pbkdf2_sha256",
    kdf_iterations: int = 310000,
    cipher_algorithm: str = "chacha20_poly1305",
    secret_type: str = UserE2EEBackup.SECRET_TYPE_PIN,
    auth_proof: str = "",
    pin_code: str = "",
    recovery_code: str = "",
    pin_length: int = 5,
    recovery_encrypted_bundle: str = "",
    recovery_nonce: str = "",
    recovery_salt: str = "",
    max_attempts: int = 10,
    session_key: str = "default",
    device_id: str = "",
    raw_token: str = "",
) -> UserE2EEBackup:
    """
    Sets a Personal profile's 5-digit Pin Code / E2EE key backup.
    Enforces 'Pin Code can be set only once': once configured, subsequent calls raise ResourceConflictError.
    Also activates a 7-day Pin Code session for the setting device/token.
    """
    if kdf_algorithm not in ALLOWED_KDF_ALGORITHMS:
        raise DomainValidationError(f"Unsupported kdf_algorithm '{kdf_algorithm}'.")
    if cipher_algorithm not in ALLOWED_CIPHER_ALGORITHMS:
        raise DomainValidationError(f"Unsupported cipher_algorithm '{cipher_algorithm}'.")
    if kdf_iterations < 10000:
        raise DomainValidationError("kdf_iterations must be at least 10000 for security.")
    if max_attempts < 3 or max_attempts > 20:
        raise DomainValidationError("max_attempts must be between 3 and 20.")

    existing = UserE2EEBackup.objects.select_for_update().filter(user=user).first()
    if existing and existing.is_active:
        raise ResourceConflictError(
            "Pin Code has already been set and can only be set once. Use Forgot Pin Code to reset it via Mail OTP."
        )

    effective_pin = pin_code or recovery_code
    if effective_pin:
        secret_type = UserE2EEBackup.SECRET_TYPE_PIN
        pin_length = 5
        built = _build_encrypted_bundle_from_pin(
            pin_code=effective_pin,
            backup_public_key=backup_public_key,
            encrypted_key_bundle=encrypted_key_bundle,
            nonce=nonce,
            salt=salt,
            kdf_iterations=kdf_iterations,
            auth_proof=auth_proof,
        )
        backup_public_key = built["backup_public_key"]
        encrypted_key_bundle = built["encrypted_key_bundle"]
        nonce = built["nonce"]
        salt = built["salt"]
        if built["kdf_algorithm"]:
            kdf_algorithm = built["kdf_algorithm"]
        if built["cipher_algorithm"]:
            cipher_algorithm = built["cipher_algorithm"]
        auth_proof = built["auth_proof"]

    if not (backup_public_key and encrypted_key_bundle and nonce and salt):
        raise DomainValidationError(
            "Provide either a 5-digit 'pin_code' or complete encrypted backup bundle fields."
        )

    fingerprint = calculate_key_fingerprint(backup_public_key)
    verifier_hash = make_password(auth_proof) if auth_proof else ""

    if existing:
        existing.backup_public_key = backup_public_key
        existing.backup_key_fingerprint = fingerprint
        existing.encrypted_key_bundle = encrypted_key_bundle
        existing.nonce = nonce
        existing.salt = salt
        existing.kdf_algorithm = kdf_algorithm
        existing.kdf_iterations = kdf_iterations
        existing.cipher_algorithm = cipher_algorithm
        existing.secret_type = secret_type
        existing.pin_length = pin_length
        existing.verifier_hash = verifier_hash
        existing.recovery_encrypted_bundle = recovery_encrypted_bundle or ""
        existing.recovery_nonce = recovery_nonce or ""
        existing.recovery_salt = recovery_salt or ""
        existing.key_version = existing.key_version + 1
        existing.failed_attempts = 0
        existing.max_attempts = max_attempts
        existing.locked_until = None
        existing.is_active = True
        existing.save()
        backup = existing
    else:
        backup = UserE2EEBackup.objects.create(
            user=user,
            backup_public_key=backup_public_key,
            backup_key_fingerprint=fingerprint,
            encrypted_key_bundle=encrypted_key_bundle,
            nonce=nonce,
            salt=salt,
            kdf_algorithm=kdf_algorithm,
            kdf_iterations=kdf_iterations,
            cipher_algorithm=cipher_algorithm,
            secret_type=secret_type,
            pin_length=pin_length,
            verifier_hash=verifier_hash,
            recovery_encrypted_bundle=recovery_encrypted_bundle or "",
            recovery_nonce=recovery_nonce or "",
            recovery_salt=recovery_salt or "",
            key_version=1,
            failed_attempts=0,
            max_attempts=max_attempts,
            is_active=True,
        )

    activate_pin_session(
        user=user,
        session_key=session_key,
        device_id=device_id,
        raw_token=raw_token,
    )
    return backup


def _record_failed_attempt_and_raise(backup: UserE2EEBackup, message: str) -> None:
    """Increments failed Pin Code verification attempts and locks if max_attempts is reached."""
    backup.failed_attempts += 1
    now = timezone.now()
    if backup.failed_attempts >= backup.max_attempts:
        backup.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
    backup.save(update_fields=["failed_attempts", "locked_until", "updated_at"])

    remaining = max(0, backup.max_attempts - backup.failed_attempts)
    raise PermissionDeniedError(
        message,
        details={
            "failed_attempts": backup.failed_attempts,
            "max_attempts": backup.max_attempts,
            "remaining_attempts": remaining,
            "is_locked": backup.locked_until is not None and backup.locked_until > now,
            "locked_until": backup.locked_until.isoformat() if backup.locked_until else None,
        },
    )


def _assert_not_locked(backup: UserE2EEBackup) -> None:
    now = timezone.now()
    if backup.locked_until and backup.locked_until > now:
        raise PermissionDeniedError(
            "Pin Code verification is temporarily locked due to too many failed attempts.",
            details={
                "is_locked": True,
                "locked_until": backup.locked_until.isoformat(),
                "failed_attempts": backup.failed_attempts,
                "max_attempts": backup.max_attempts,
                "remaining_attempts": 0,
            },
        )
    if backup.locked_until and backup.locked_until <= now:
        backup.locked_until = None
        backup.failed_attempts = 0
        backup.save(update_fields=["locked_until", "failed_attempts", "updated_at"])


def restore_user_e2ee_backup(
    user: User,
    auth_proof: str = "",
    pin_code: str = "",
    recovery_code: str = "",
    success: Optional[bool] = None,
    use_recovery: bool = False,
    device_id: str = "",
    device_name: str = "",
    identity_key: str = "",
    signed_prekey: str = "",
    signed_prekey_signature: str = "",
    one_time_prekeys: Optional[List[str]] = None,
    session_key: str = "default",
    raw_token: str = "",
) -> Dict[str, Any]:
    """
    Verifies the user's 5-digit Pin Code (or client auth_proof), enforces attempt lockouts,
    activates a 7-day Pin Code session for the current device/token, unlocks pending incoming
    messages, returns the encrypted backup bundle (plus decrypted keys when pin_code is supplied),
    and optionally registers the device.
    """
    backup = UserE2EEBackup.objects.filter(user=user, is_active=True).first()
    if not backup:
        raise ResourceNotFoundError("No active Pin Code backup found for this account.")

    _assert_not_locked(backup)

    if use_recovery:
        if not backup.recovery_encrypted_bundle:
            raise ResourceNotFoundError("No secondary recovery bundle is configured for this account.")
        return {
            "backup": backup,
            "device_key": None,
            "restored_keys": None,
            "pin_session": None,
            "mode": "recovery",
        }

    effective_pin = pin_code or recovery_code
    if effective_pin:
        validate_pin_code(effective_pin)
        if not auth_proof:
            _, auth_proof = derive_backup_keys(
                secret=effective_pin,
                salt=b64_decode(backup.salt),
                iterations=backup.kdf_iterations,
            )

    if backup.verifier_hash:
        if not auth_proof or not check_password(auth_proof, backup.verifier_hash):
            _record_failed_attempt_and_raise(
                backup,
                "Invalid 5-digit Pin Code / E2EE backup secret.",
            )
    elif success is False:
        _record_failed_attempt_and_raise(
            backup,
            "E2EE backup decryption failed on client.",
        )

    restored_keys: Optional[Dict[str, Any]] = None
    if effective_pin:
        try:
            restored_keys = decrypt_backup_bundle(
                encrypted_bundle_b64=backup.encrypted_key_bundle,
                nonce_b64=backup.nonce,
                salt_b64=backup.salt,
                secret=effective_pin,
                iterations=backup.kdf_iterations,
                cipher_algorithm=backup.cipher_algorithm,
            )
        except Exception:
            _record_failed_attempt_and_raise(
                backup,
                "Invalid 5-digit Pin Code / E2EE backup secret.",
            )

    device_key: Optional[UserDeviceKey] = None
    with transaction.atomic():
        backup.failed_attempts = 0
        backup.locked_until = None
        backup.last_restored_at = timezone.now()
        backup.save(update_fields=["failed_attempts", "locked_until", "last_restored_at", "updated_at"])

        if device_id and identity_key and signed_prekey:
            device_key = register_user_device_key(
                user=user,
                device_id=device_id,
                identity_key=identity_key,
                signed_prekey=signed_prekey,
                signed_prekey_signature=signed_prekey_signature,
                one_time_prekeys=one_time_prekeys or [],
                device_name=device_name,
            )

        pin_session = activate_pin_session(
            user=user,
            session_key=session_key,
            device_id=device_id,
            raw_token=raw_token,
        )

    # Notify connected WebSocket sessions for this user that Pin Code is now activated
    broadcast_realtime_event(
        f"chat_user_{user.id}",
        "chat_pin_activated",
        {
            "user_id": str(user.id),
            "session_key": pin_session.session_key,
            "expires_at": pin_session.expires_at.isoformat(),
        },
    )

    return {
        "backup": backup,
        "device_key": device_key,
        "restored_keys": restored_keys,
        "pin_session": pin_session,
        "mode": "secret",
    }


def change_user_e2ee_backup_secret(*args, **kwargs) -> UserE2EEBackup:
    """
    Disabled: Pin Code can only be set once. Users must use Forgot Pin Code (Mail OTP) to reset.
    """
    raise DomainValidationError(
        "Pin Code can only be set once. Use Forgot Pin Code (Mail OTP) to reset your Pin Code."
    )


@transaction.atomic
def request_pin_code_reset(user: User) -> Dict[str, Any]:
    """
    Initiates Forgot Pin Code flow by sending a 6-digit Mail OTP to the user's email address.
    """
    backup = UserE2EEBackup.objects.filter(user=user, is_active=True).first()
    if not backup:
        raise ResourceNotFoundError("No active Pin Code found for this account.")

    email_clean = user.email.lower().strip()
    OTPVerification.objects.filter(
        email=email_clean,
        purpose=OTPVerification.Purpose.PIN_CODE_RESET,
        is_used=False,
    ).update(is_used=True)

    otp_code = generate_numeric_otp(6)
    expires_at = timezone.now() + timedelta(minutes=15)
    OTPVerification.objects.create(
        email=email_clean,
        otp_code=otp_code,
        purpose=OTPVerification.Purpose.PIN_CODE_RESET,
        expires_at=expires_at,
    )

    subject = "Many Gym - Pin Code Reset Verification Code"
    message = (
        f"Hello {user.first_name},\n\n"
        f"You requested to reset your messaging Pin Code.\n"
        f"Your OTP verification code is: {otp_code}\n"
        f"This code will expire in 15 minutes.\n\n"
        f"If you did not request this, please ignore this email.\n\n"
        f"Regards,\nMany Gym Team"
    )
    html_message = (
        f"<h3>Hello {user.first_name},</h3>"
        f"<p>You requested to reset your messaging <strong>Pin Code</strong>.</p>"
        f"<p>Your verification OTP is: <strong style='font-size:24px;color:#2563eb;'>{otp_code}</strong></p>"
        f"<p>This code will expire in 15 minutes.</p>"
        f"<br><p>Regards,<br>The Many Gym Team</p>"
    )
    transaction.on_commit(lambda: send_email_task.delay(subject, [email_clean], message, html_message))

    return {
        "message": "Pin Code reset OTP sent to your email.",
        "email": mask_email(email_clean),
    }


def verify_pin_code_reset_otp(user: User, otp_code: str, consume: bool = False) -> OTPVerification:
    """
    Validates a Mail OTP for Pin Code reset, enforcing a 5-attempt brute-force limit.
    """
    email_clean = user.email.lower().strip()
    otp_record = (
        OTPVerification.objects.filter(
            email=email_clean,
            purpose=OTPVerification.Purpose.PIN_CODE_RESET,
            is_used=False,
        )
        .order_by("-created_at")
        .first()
    )

    if not otp_record or not otp_record.is_valid() or cache.get(f"pin_reset_otp_burned:{otp_record.id}"):
        raise DomainValidationError("Invalid or expired Pin Code reset OTP.")

    cache_key = f"pin_reset_otp_failed:{otp_record.id}"
    failed_attempts = cache.get(cache_key, 0)
    if failed_attempts >= 5 or cache.get(f"pin_reset_otp_burned:{otp_record.id}"):
        OTPVerification.objects.filter(id=otp_record.id).update(is_used=True)
        cache.set(f"pin_reset_otp_burned:{otp_record.id}", True, timeout=900)
        raise DomainValidationError(
            "Too many failed attempts. This OTP has been invalidated. Please request a new code."
        )

    cleaned_otp = str(otp_code or "").strip()
    hashed_otp = hash_otp(email_clean, cleaned_otp)
    is_valid_otp = (
        otp_record.check_otp(cleaned_otp)
        or (otp_record.otp_code == hashed_otp)
        or (otp_record.otp_code == cleaned_otp)
    )

    if not is_valid_otp:
        failed_attempts += 1
        cache.set(cache_key, failed_attempts, timeout=900)
        if failed_attempts >= 5:
            OTPVerification.objects.filter(id=otp_record.id).update(is_used=True)
            cache.set(f"pin_reset_otp_burned:{otp_record.id}", True, timeout=900)
            raise DomainValidationError(
                "Too many failed attempts. This OTP has been invalidated. Please request a new code."
            )
        remaining = 5 - failed_attempts
        raise DomainValidationError(f"Invalid Pin Code reset OTP. {remaining} attempt(s) remaining.")

    if consume:
        otp_record.is_used = True
        otp_record.save(update_fields=["is_used"])
        cache.delete(cache_key)
        cache.delete(f"pin_reset_otp_burned:{otp_record.id}")

    return otp_record


@transaction.atomic
def reset_pin_code_with_otp(
    user: User,
    otp_code: str,
    new_pin_code: str = "",
    backup_public_key: str = "",
    encrypted_key_bundle: str = "",
    nonce: str = "",
    salt: str = "",
    kdf_algorithm: str = "pbkdf2_sha256",
    kdf_iterations: int = 310000,
    cipher_algorithm: str = "chacha20_poly1305",
    auth_proof: str = "",
    session_key: str = "default",
    device_id: str = "",
    raw_token: str = "",
) -> Dict[str, Any]:
    """
    Resets the user's Pin Code after verifying the Mail OTP, invalidates prior PIN sessions,
    and activates a fresh 7-day PIN session for the current device/token.
    """
    if kdf_algorithm not in ALLOWED_KDF_ALGORITHMS:
        raise DomainValidationError(f"Unsupported kdf_algorithm '{kdf_algorithm}'.")
    if cipher_algorithm not in ALLOWED_CIPHER_ALGORITHMS:
        raise DomainValidationError(f"Unsupported cipher_algorithm '{cipher_algorithm}'.")
    if kdf_iterations < 10000:
        raise DomainValidationError("kdf_iterations must be at least 10000 for security.")

    backup = UserE2EEBackup.objects.select_for_update().filter(user=user, is_active=True).first()
    if not backup:
        raise ResourceNotFoundError("No active Pin Code found for this account.")

    verify_pin_code_reset_otp(user, otp_code=otp_code, consume=True)

    if new_pin_code:
        built = _build_encrypted_bundle_from_pin(
            pin_code=new_pin_code,
            backup_public_key=backup_public_key,
            encrypted_key_bundle=encrypted_key_bundle,
            nonce=nonce,
            salt=salt,
            kdf_iterations=kdf_iterations,
            auth_proof=auth_proof,
        )
        backup_public_key = built["backup_public_key"]
        encrypted_key_bundle = built["encrypted_key_bundle"]
        nonce = built["nonce"]
        salt = built["salt"]
        if built["kdf_algorithm"]:
            kdf_algorithm = built["kdf_algorithm"]
        if built["cipher_algorithm"]:
            cipher_algorithm = built["cipher_algorithm"]
        auth_proof = built["auth_proof"]

    if not (backup_public_key and encrypted_key_bundle and nonce and salt):
        raise DomainValidationError(
            "Provide either a 5-digit 'new_pin_code' or complete encrypted backup bundle fields."
        )

    backup.backup_public_key = backup_public_key
    backup.backup_key_fingerprint = calculate_key_fingerprint(backup_public_key)
    backup.encrypted_key_bundle = encrypted_key_bundle
    backup.nonce = nonce
    backup.salt = salt
    backup.kdf_algorithm = kdf_algorithm
    backup.kdf_iterations = kdf_iterations
    backup.cipher_algorithm = cipher_algorithm
    backup.secret_type = UserE2EEBackup.SECRET_TYPE_PIN
    backup.pin_length = 5
    backup.verifier_hash = make_password(auth_proof) if auth_proof else ""
    backup.key_version += 1
    backup.failed_attempts = 0
    backup.locked_until = None
    backup.is_active = True
    backup.save()

    # Invalidate old sessions across other devices so they re-verify with the new Pin Code
    old_sessions = list(UserPinSession.objects.filter(user=user).values_list("session_key", flat=True))
    UserPinSession.objects.filter(user=user).delete()
    for sk in old_sessions:
        cache.delete(f"e2ee_pin_sess:{user.id}:{sk}")

    pin_session = activate_pin_session(
        user=user,
        session_key=session_key,
        device_id=device_id,
        raw_token=raw_token,
    )

    return {
        "backup": backup,
        "pin_session": pin_session,
    }


@transaction.atomic
def delete_user_e2ee_backup(user: User) -> None:
    """Deletes the personal user's E2EE backup and associated Pin Code sessions."""
    old_sessions = list(UserPinSession.objects.filter(user=user).values_list("session_key", flat=True))
    deleted_count, _ = UserE2EEBackup.objects.filter(user=user).delete()
    if not deleted_count:
        raise ResourceNotFoundError("No E2EE Pin Code backup found to delete.")
    UserPinSession.objects.filter(user=user).delete()
    for sk in old_sessions:
        cache.delete(f"e2ee_pin_sess:{user.id}:{sk}")
