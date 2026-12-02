# Messaging Pin Code, Containers, Blocking & Account Lifecycle Frontend Integration Documentation

## 1. General Configuration

- **Base URL:** `/api/v1/messaging/`
- **WebSocket URL:** `ws://<host>/ws/chat/?token=<ACCESS_TOKEN>&gym_id=<OPTIONAL_GYM_UUID>&device_id=<OPTIONAL_DEVICE_ID>`
- **Authentication:** `Authorization: Bearer <access_token>`
- **Request Format:** `application/json`
- **Response Format:** `application/json`
- **Headers:**
  - `Authorization: Bearer <access_token>` (Required)
  - `Accept: application/json`
  - `Content-Type: application/json`
  - `X-Device-Id: <device_id>` (Optional; used for 30-day Pin Code session tracking)
  - `X-Gym-Context: <gym_uuid>` (Optional; rejected on `/keys/backup/*` endpoints)

### Global Error Envelope

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed for domain requirements.",
  "details": {}
}
```

### Status Codes

| Status Code | Error Code | Meaning |
| :--- | :--- | :--- |
| `200 OK` | - | Request succeeded. |
| `201 Created` | - | Resource created successfully. |
| `400 Bad Request` | `VALIDATION_ERROR` | Invalid payload, manual move to `requests`, disabled `change-code`, deactivated recipient, or user blocked by sender. |
| `401 Unauthorized` | `AUTHENTICATION_REQUIRED` | Missing, expired, or invalid JWT token. |
| `403 Forbidden` | `PERMISSION_DENIED` | Invalid Pin Code, Pin Code lockout, or unauthorized conversation access. |
| `404 Not Found` | `RESOURCE_NOT_FOUND` | Resource not found, or target user blocked requester on View Profile. |
| `409 Conflict` | `RESOURCE_CONFLICT` | Pin Code already configured (`set once` rule). |

---

## 2. Pin Code Backup, 30-Day Session & Forgot Pin Code (Mail OTP)

### 2.1. Get Pin Code Status

- **Endpoint:** `GET /api/v1/messaging/keys/backup/status/`
- **Query Parameters:** `device_id` (`string`, optional)

#### Response Fields (`200 OK`)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `has_backup` | `boolean` | No | `true` if active Pin Code backup exists. |
| `has_pin_code` | `boolean` | No | Alias of `has_backup`. |
| `can_set_pin` | `boolean` | No | `true` if Pin Code has not been set yet (`false` once set). |
| `pin_session_active` | `boolean` | No | `true` if no Pin Code is set or current device/token has an active 30-day session. |
| `pin_required` | `boolean` | No | `true` if `has_pin_code` is `true` and `pin_session_active` is `false`. |
| `pin_session_expires_at` | `string (datetime)` | Yes | ISO-8601 expiration timestamp of current 30-day Pin Code session. |
| `pin_session_lifetime_days` | `integer` | No | Pin Code session lifetime in days (`30`). |
| `secret_type` | `string` | Yes | `"pin"` or `"passphrase"`. |
| `pin_length` | `integer` | No | Expected numeric Pin Code length (`5`). |
| `kdf_algorithm` | `string` | Yes | `"pbkdf2_sha256"` or `"argon2id"`. |
| `kdf_iterations` | `integer` | Yes | KDF iteration count. |
| `cipher_algorithm` | `string` | Yes | `"chacha20_poly1305"` or `"aes_256_gcm"`. |
| `salt` | `string` | Yes | Base64 KDF salt. |
| `backup_public_key` | `string` | Yes | Base64 X25519 master/backup public key. |
| `backup_key_fingerprint` | `string` | Yes | SHA-256 fingerprint of `backup_public_key`. |
| `key_version` | `integer` | No | Current backup version (`0` if unset). |
| `failed_attempts` | `integer` | No | Consecutive failed Pin Code attempts. |
| `max_attempts` | `integer` | No | Max attempts before 30-minute lockout. |
| `remaining_attempts` | `integer` | No | Remaining attempts before lockout. |
| `is_locked` | `boolean` | No | `true` if temporarily locked out. |
| `locked_until` | `string (datetime)` | Yes | ISO-8601 unlock timestamp. |
| `requires_auth_proof` | `boolean` | No | `true` if Pin Code / `auth_proof` verification is required. |
| `has_recovery_bundle` | `boolean` | No | `true` if secondary recovery bundle exists. |
| `last_restored_at` | `string (datetime)` | Yes | ISO-8601 timestamp of last verification/restore. |

#### Response Payload (`200 OK`)

```json
{
  "has_backup": true,
  "has_pin_code": true,
  "can_set_pin": false,
  "pin_session_active": false,
  "pin_required": true,
  "pin_session_expires_at": null,
  "pin_session_lifetime_days": 30,
  "secret_type": "pin",
  "pin_length": 5,
  "kdf_algorithm": "pbkdf2_sha256",
  "kdf_iterations": 310000,
  "cipher_algorithm": "chacha20_poly1305",
  "salt": "cmFuZG9tX3NhbHRfMTZfYnl0ZXM=",
  "backup_public_key": "YmFja3VwX3B1YmxpY19rZXk=",
  "backup_key_fingerprint": "f1a2b3c4d5e6f7a8",
  "key_version": 1,
  "failed_attempts": 0,
  "max_attempts": 10,
  "remaining_attempts": 10,
  "is_locked": false,
  "locked_until": null,
  "requires_auth_proof": true,
  "has_recovery_bundle": false,
  "last_restored_at": null
}
```

---

### 2.2. Fetch Pin Code Backup Metadata

- **Endpoint:** `GET /api/v1/messaging/keys/backup/`

#### Response Fields (`200 OK`)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `backup_public_key` | `string` | No | Base64 master/backup public key. |
| `backup_key_fingerprint` | `string` | No | SHA-256 fingerprint of `backup_public_key`. |
| `salt` | `string` | No | Base64 KDF salt. |
| `kdf_algorithm` | `string` | No | KDF algorithm. |
| `kdf_iterations` | `integer` | No | KDF iterations. |
| `cipher_algorithm` | `string` | No | AEAD cipher algorithm. |
| `secret_type` | `string` | No | `"pin"` or `"passphrase"`. |
| `pin_length` | `integer` | No | Expected numeric length (`5`). |
| `key_version` | `integer` | No | Current backup version. |
| `requires_auth_proof` | `boolean` | No | Whether `encrypted_key_bundle` and `nonce` are withheld until verification. |
| `has_recovery_bundle` | `boolean` | No | Whether secondary recovery bundle exists. |
| `failed_attempts` | `integer` | No | Consecutive failed attempts. |
| `max_attempts` | `integer` | No | Max allowed attempts. |
| `remaining_attempts` | `integer` | No | Remaining attempts. |
| `last_restored_at` | `string (datetime)` | Yes | Last verification/restore timestamp. |
| `encrypted_key_bundle` | `string` | Conditional | Included only when `requires_auth_proof` is `false`. |
| `nonce` | `string` | Conditional | Included only when `requires_auth_proof` is `false`. |

#### Response Payload (`200 OK`)

```json
{
  "backup_public_key": "YmFja3VwX3B1YmxpY19rZXk=",
  "backup_key_fingerprint": "f1a2b3c4d5e6f7a8",
  "salt": "cmFuZG9tX3NhbHRfMTZfYnl0ZXM=",
  "kdf_algorithm": "pbkdf2_sha256",
  "kdf_iterations": 310000,
  "cipher_algorithm": "chacha20_poly1305",
  "secret_type": "pin",
  "pin_length": 5,
  "key_version": 1,
  "requires_auth_proof": true,
  "has_recovery_bundle": false,
  "failed_attempts": 0,
  "max_attempts": 10,
  "remaining_attempts": 10,
  "last_restored_at": null
}
```

---

### 2.3. Set Pin Code (Set Once)

- **Endpoint:** `POST /api/v1/messaging/keys/backup/` (or `PUT /api/v1/messaging/keys/backup/`)
- **Rule:** Can be set only once (`409 Conflict` on subsequent calls). Automatically activates a 30-day Pin Code session.

#### Request Payload Fields

| Field | Type | Required | Constraints / Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `pin_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | Primary 5-digit Pin Code. |
| `recovery_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | Backward-compatible alias for `pin_code`. |
| `device_id` | `string` | No | Max `100` chars, default `""` | Device identifier for 30-day session tracking. |
| `backup_public_key` | `string` | Conditional | Default `""` | Base64 X25519 master/backup public key (required in client-bundle mode). |
| `encrypted_key_bundle` | `string` | Conditional | Default `""` | Base64 encrypted key bundle (required in client-bundle mode). |
| `nonce` | `string` | Conditional | Max `255` chars, default `""` | Base64 AEAD nonce (required in client-bundle mode). |
| `salt` | `string` | Conditional | Max `255` chars, default `""` | Base64 KDF salt (required in client-bundle mode). |
| `kdf_algorithm` | `string` | No | `"pbkdf2_sha256"` or `"argon2id"`, default `"pbkdf2_sha256"` | KDF algorithm. |
| `kdf_iterations` | `integer` | No | `10000`–`5000000`, default `310000` | KDF iteration count. |
| `cipher_algorithm` | `string` | No | `"chacha20_poly1305"` or `"aes_256_gcm"`, default `"chacha20_poly1305"` | Symmetric cipher. |
| `secret_type` | `string` | No | `"pin"` or `"passphrase"`, default `"pin"` | Secret type. |
| `pin_length` | `integer` | No | `5`, default `5` | Numeric Pin Code length. |
| `auth_proof` | `string` | No | Max `255` chars, default `""` | Client-derived auth proof. |
| `recovery_encrypted_bundle` | `string` | No | Default `""` | Optional secondary recovery bundle. |
| `recovery_nonce` | `string` | No | Max `255` chars, default `""` | Nonce for `recovery_encrypted_bundle`. |
| `recovery_salt` | `string` | No | Max `255` chars, default `""` | Salt for `recovery_encrypted_bundle`. |
| `max_attempts` | `integer` | No | `3`–`20`, default `10` | Failed attempts before lockout. |

#### Request Payload (JSON)

```json
{
  "pin_code": "58294",
  "device_id": "alice-web-chrome"
}
```

#### Response Fields (`200 OK`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `message` | `string` | Confirmation message. |
| `backup_public_key` | `string` | Base64 X25519 master/backup public key. |
| `backup_key_fingerprint` | `string` | SHA-256 fingerprint of `backup_public_key`. |
| `secret_type` | `string` | `"pin"` or `"passphrase"`. |
| `pin_length` | `integer` | `5`. |
| `key_version` | `integer` | Backup version (`1`). |
| `requires_auth_proof` | `boolean` | Whether verification is required on new devices/sessions. |
| `has_recovery_bundle` | `boolean` | Whether secondary recovery bundle exists. |
| `is_active` | `boolean` | Active flag. |
| `pin_session_active` | `boolean` | `true`. |
| `pin_session_lifetime_days` | `integer` | `30`. |

#### Response Payload (`200 OK`)

```json
{
  "message": "Pin Code configured successfully.",
  "backup_public_key": "YmFja3VwX3B1YmxpY19rZXk=",
  "backup_key_fingerprint": "f1a2b3c4d5e6f7a8",
  "secret_type": "pin",
  "pin_length": 5,
  "key_version": 1,
  "requires_auth_proof": true,
  "has_recovery_bundle": false,
  "is_active": true,
  "pin_session_active": true,
  "pin_session_lifetime_days": 30
}
```

---

### 2.4. Verify Pin Code / Restore E2EE Backup (Activate 30-Day Session)

- **Endpoints:** `POST /api/v1/messaging/keys/backup/verify-pin/` or `POST /api/v1/messaging/keys/backup/restore/`
- **Behavior:** Verifies the 5-digit Pin Code, activates a 30-day session for the device/token, unlocks all pending incoming messages, and broadcasts `pin_activated` over WebSocket.

#### Request Payload Fields

| Field | Type | Required | Constraints / Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `pin_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | User's 5-digit Pin Code. |
| `recovery_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | Backward-compatible alias for `pin_code`. |
| `auth_proof` | `string` | Conditional | Max `255` chars, default `""` | Client-derived auth proof. |
| `success` | `boolean` | No | `boolean` or `null`, default `null` | Client decryption status when `requires_auth_proof` is `false`. |
| `use_recovery` | `boolean` | No | Default `false` | Fetch secondary `recovery_encrypted_bundle` if `true`. |
| `device_id` | `string` | No | Max `100` chars, default `""` | Device ID for 30-day session and optional key registration. |
| `device_name` | `string` | No | Max `150` chars, default `""` | Human-readable device label. |
| `identity_key` | `string` | No | Default `""` | Public identity key for device registration. |
| `signed_prekey` | `string` | No | Default `""` | Public signed pre-key for device registration. |
| `signed_prekey_signature` | `string` | No | Default `""` | Ed25519 signature of `signed_prekey`. |
| `one_time_prekeys` | `array<string>` | No | Default `[]` | One-time public pre-keys. |

#### Request Payload (JSON)

```json
{
  "pin_code": "58294",
  "device_id": "bob-pixel-9",
  "device_name": "Bob Pixel 9",
  "identity_key": "bmV3X2RldmljZV9pZGVudGl0eQ==",
  "signed_prekey": "bmV3X2RldmljZV9wcmVrZXk=",
  "signed_prekey_signature": "bmV3X3NpZw==",
  "one_time_prekeys": ["b3BrMQ=="]
}
```

#### Response Fields (`200 OK` — Standard Mode)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `message` | `string` | No | Confirmation message. |
| `mode` | `string` | No | `"secret"`. |
| `encrypted_key_bundle` | `string` | No | Base64 AEAD ciphertext of key bundle. |
| `nonce` | `string` | No | Base64 AEAD nonce. |
| `salt` | `string` | No | Base64 KDF salt. |
| `kdf_algorithm` | `string` | No | KDF algorithm. |
| `kdf_iterations` | `integer` | No | KDF iteration count. |
| `cipher_algorithm` | `string` | No | Cipher algorithm. |
| `secret_type` | `string` | No | `"pin"` or `"passphrase"`. |
| `pin_length` | `integer` | No | `5`. |
| `backup_public_key` | `string` | No | Base64 master/backup public key. |
| `backup_key_fingerprint` | `string` | No | Key fingerprint. |
| `key_version` | `integer` | No | Backup version. |
| `last_restored_at` | `string (datetime)` | Yes | Timestamp of verification/restore. |
| `pin_session_active` | `boolean` | No | `true`. |
| `pin_session_expires_at` | `string (datetime)` | Yes | ISO-8601 expiration timestamp (`+30 days`). |
| `pin_session_lifetime_days` | `integer` | No | `30`. |
| `registered_device` | `object` | Yes | `{ device_id, device_name, algorithm, is_active }` or `null`. |
| `restored_keys` | `object` | Conditional | Included when `pin_code`/`recovery_code` supplied (`{ master_private_key, master_public_key, search_key }`). |

#### Response Payload (`200 OK` — Standard Mode)

```json
{
  "message": "Pin Code verified and E2EE backup restored successfully.",
  "mode": "secret",
  "encrypted_key_bundle": "ZW5jcnlwdGVkX2J1bmRsZV9jaXBoZXI=",
  "nonce": "MTJfYnl0ZV9ub25jZQ==",
  "salt": "MTZfYnl0ZV9zYWx0",
  "kdf_algorithm": "pbkdf2_sha256",
  "kdf_iterations": 310000,
  "cipher_algorithm": "chacha20_poly1305",
  "secret_type": "pin",
  "pin_length": 5,
  "backup_public_key": "YmFja3VwX3B1YmxpY19rZXk=",
  "backup_key_fingerprint": "f1a2b3c4d5e6f7a8",
  "key_version": 1,
  "last_restored_at": "2026-11-30T09:00:00Z",
  "pin_session_active": true,
  "pin_session_expires_at": "2026-12-30T09:00:00Z",
  "pin_session_lifetime_days": 30,
  "registered_device": {
    "device_id": "bob-pixel-9",
    "device_name": "Bob Pixel 9",
    "algorithm": "x25519",
    "is_active": true
  },
  "restored_keys": {
    "master_private_key": "bWFzdGVyX3ByaXZhdGVfa2V5==",
    "master_public_key": "YmFja3VwX3B1YmxpY19rZXk=",
    "search_key": "c2VhcmNoX2tleV8zMl9ieXRlcw=="
  }
}
```

#### Response Payload (`200 OK` — `use_recovery: true` Mode)

```json
{
  "message": "Recovery key bundle fetched successfully.",
  "mode": "recovery",
  "recovery_encrypted_bundle": "cmVjb3ZlcnlfY2lwaGVydGV4dA==",
  "recovery_nonce": "cmVjb3Zlcnlfbm9uY2U=",
  "recovery_salt": "cmVjb3Zlcnlfc2FsdA==",
  "kdf_algorithm": "pbkdf2_sha256",
  "kdf_iterations": 310000,
  "cipher_algorithm": "chacha20_poly1305",
  "backup_public_key": "YmFja3VwX3B1YmxpY19rZXk=",
  "backup_key_fingerprint": "f1a2b3c4d5e6f7a8",
  "key_version": 1
}
```

#### Error Payload (`403 Forbidden`)

```json
{
  "code": "PERMISSION_DENIED",
  "message": "Invalid 5-digit Pin Code / E2EE backup secret.",
  "details": {
    "failed_attempts": 1,
    "max_attempts": 10,
    "remaining_attempts": 9,
    "is_locked": false,
    "locked_until": null
  }
}
```

---

### 2.5. Forgot Pin Code — Request Mail OTP

- **Endpoint:** `POST /api/v1/messaging/keys/backup/forgot-pin/`

#### Request Payload (JSON)

```json
{}
```

#### Response Payload (`200 OK`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `message` | `string` | Confirmation message. |
| `email` | `string` | Masked recipient email address. |

```json
{
  "message": "Pin Code reset OTP sent to your email.",
  "email": "a***@example.com"
}
```

---

### 2.6. Forgot Pin Code — Verify Mail OTP

- **Endpoint:** `POST /api/v1/messaging/keys/backup/verify-reset-otp/`

#### Request Payload Fields

| Field | Type | Required | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `otp_code` | `string` | Yes | Strict string, max `10` chars, non-blank | 6-digit Mail OTP code. |

#### Request Payload (JSON)

```json
{
  "otp_code": "482910"
}
```

#### Response Payload (`200 OK`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `message` | `string` | Confirmation message. |
| `verified` | `boolean` | `true`. |

```json
{
  "message": "OTP verified successfully.",
  "verified": true
}
```

---

### 2.7. Forgot Pin Code — Reset Pin Code with Mail OTP

- **Endpoint:** `POST /api/v1/messaging/keys/backup/reset-pin/`
- **Behavior:** Consumes Mail OTP, updates Pin Code, invalidates all existing Pin Code sessions on other devices, and activates a new 30-day session for the current device/token.

#### Request Payload Fields

| Field | Type | Required | Constraints / Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `otp_code` | `string` | Yes | Strict string, max `10` chars, non-blank | 6-digit Mail OTP code. |
| `new_pin_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | New 5-digit Pin Code. |
| `pin_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | Alias for `new_pin_code`. |
| `device_id` | `string` | No | Max `100` chars, default `""` | Device ID for 30-day session activation. |
| `backup_public_key` | `string` | Conditional | Default `""` | Base64 master/backup public key (required in client-bundle mode). |
| `encrypted_key_bundle` | `string` | Conditional | Default `""` | Base64 encrypted key bundle (required in client-bundle mode). |
| `nonce` | `string` | Conditional | Max `255` chars, default `""` | Base64 AEAD nonce (required in client-bundle mode). |
| `salt` | `string` | Conditional | Max `255` chars, default `""` | Base64 KDF salt (required in client-bundle mode). |
| `kdf_algorithm` | `string` | No | `"pbkdf2_sha256"` or `"argon2id"`, default `"pbkdf2_sha256"` | KDF algorithm. |
| `kdf_iterations` | `integer` | No | `10000`–`5000000`, default `310000` | KDF iteration count. |
| `cipher_algorithm` | `string` | No | `"chacha20_poly1305"` or `"aes_256_gcm"`, default `"chacha20_poly1305"` | Symmetric cipher. |
| `auth_proof` | `string` | No | Max `255` chars, default `""` | Client-derived auth proof. |

#### Request Payload (JSON)

```json
{
  "otp_code": "482910",
  "new_pin_code": "67890",
  "device_id": "alice-web-chrome"
}
```

#### Response Fields (`200 OK`)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `message` | `string` | No | Confirmation message. |
| `key_version` | `integer` | No | Incremented backup version. |
| `secret_type` | `string` | No | `"pin"`. |
| `pin_length` | `integer` | No | `5`. |
| `backup_public_key` | `string` | No | Base64 master/backup public key. |
| `backup_key_fingerprint` | `string` | No | SHA-256 fingerprint of `backup_public_key`. |
| `pin_session_active` | `boolean` | No | `true`. |
| `pin_session_expires_at` | `string (datetime)` | Yes | ISO-8601 expiration timestamp (`+30 days`). |
| `pin_session_lifetime_days` | `integer` | No | `30`. |

#### Response Payload (`200 OK`)

```json
{
  "message": "Pin Code reset successfully.",
  "key_version": 2,
  "secret_type": "pin",
  "pin_length": 5,
  "backup_public_key": "bmV3X2JhY2t1cF9wdWJsaWNfa2V5==",
  "backup_key_fingerprint": "a1b2c3d4e5f60718",
  "pin_session_active": true,
  "pin_session_expires_at": "2026-12-30T09:15:00Z",
  "pin_session_lifetime_days": 30
}
```

---

### 2.8. Disabled Change Code & Delete Backup

- `POST /api/v1/messaging/keys/backup/change-code/` — Returns `400 Bad Request`:

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Pin Code can only be set once. Use Forgot Pin Code (Mail OTP) to reset your Pin Code.",
  "details": {}
}
```

- `DELETE /api/v1/messaging/keys/backup/` — Returns `200 OK`:

```json
{
  "message": "Pin Code backup deleted successfully."
}
```

---

## 3. Conversations, Containers, Requests, Blocking & Account Lifecycle

### 3.1. List Conversations (By Container)

- **Endpoint:** `GET /api/v1/messaging/conversations/`
- **Query Parameters:**
  - `container` (`string`, optional, default `"inbox"`): `"inbox"`, `"archived"`, `"spam"`, `"requests"`, `"all"`
  - `gym_id` (`string (uuid)`, optional)
  - `limit` (`integer`, optional, `1`–`100`)
  - `device_id` (`string`, optional)

#### Response Item Fields (`200 OK` — Array of `Conversation` Objects)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | `string (uuid)` | No | Conversation UUID. |
| `conversation_type` | `string` | No | `"user_to_user"`, `"user_to_gym"`, or `"gym_to_gym"`. |
| `user_a` | `string (uuid)` | Yes | User A UUID. |
| `user_b` | `string (uuid)` | Yes | User B UUID. |
| `gym_a` | `string (uuid)` | Yes | Gym A UUID. |
| `gym_b` | `string (uuid)` | Yes | Gym B UUID. |
| `container` | `string` | No | Viewer's container: `"inbox"`, `"archived"`, `"spam"`, or `"requests"`. |
| `unread_count` | `integer` | No | Viewer's unread count (`0` when `pin_locked` is `true`). |
| `is_muted` | `boolean` | No | Viewer's mute flag. |
| `is_archived` | `boolean` | No | `true` when `container` is `"archived"`. |
| `pin_locked` | `boolean` | No | `true` when personal E2EE chat is locked awaiting 30-day Pin Code activation. |
| `can_send_message` | `boolean` | No | `false` when viewer blocked the peer or peer is deactivated. |
| `can_view_profile` | `boolean` | No | `false` when peer is deactivated (or blocked by viewer). |
| `is_blocked_by_me` | `boolean` | No | `true` if viewer has a full social block (`UserBlockedUser`) on peer. |
| `is_message_blocked_by_me` | `boolean` | No | `true` if viewer enabled message-only block (`UserMessageBlock`) on peer. |
| `is_other_user_deactivated` | `boolean` | No | `true` if peer account is deactivated. |
| `disabled_reason` | `string` | Yes | UI message replacing input box when `can_send_message` is `false`. |
| `last_message_at` | `string (datetime)` | Yes | Timestamp of latest visible message. |
| `last_message_preview` | `string` | No | Preview string (or `"🔒 Enter Pin Code to view messages"` when `pin_locked` is `true`). |
| `created_at` | `string (datetime)` | No | Creation timestamp. |
| `participants` | `array<object>` | No | List of `ConversationParticipant` objects. |
| `other_party` | `object` | Yes | Summary of the opposite user or gym. |

#### `participants[]` Object Fields

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | `string (uuid)` | No | Participant record UUID. |
| `participant_type` | `string` | No | `"user"` or `"gym"`. |
| `user` | `string (uuid)` | Yes | User UUID. |
| `user_id` | `string (uuid)` | Yes | User UUID. |
| `profile_id` | `string (uuid)` | Yes | UserProfile UUID (`null` if deactivated). |
| `user_email` | `string` | Yes | User email (`null` if deactivated). |
| `user_full_name` | `string` | Yes | Full name (`"Manygym user"` if deactivated). |
| `avatar_url` | `string` | Yes | Avatar URL (`null` if deactivated). |
| `is_deactivated` | `boolean` | No | `true` if user account is deactivated. |
| `gym` | `string (uuid)` | Yes | Gym UUID. |
| `gym_name` | `string` | Yes | Gym name. |
| `container` | `string` | No | `"inbox"`, `"archived"`, `"spam"`, or `"requests"`. |
| `is_archived` | `boolean` | No | `true` if `container` is `"archived"`. |
| `unread_count` | `integer` | No | Unread count stored for this participant. |
| `last_read_at` | `string (datetime)` | Yes | Last read timestamp. |
| `is_muted` | `boolean` | No | Mute flag. |

#### `other_party` Object Fields (User Peer)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `type` | `string` | No | `"user"`. |
| `id` | `string (uuid)` | No | Peer user UUID. |
| `user_id` | `string (uuid)` | No | Peer user UUID. |
| `profile_id` | `string (uuid)` | Yes | Peer profile UUID (`null` if deactivated). |
| `avatar_url` | `string` | Yes | Peer avatar URL (`null` if deactivated). |
| `name` | `string` | No | Peer full name (`"Manygym user"` if deactivated). |
| `email` | `string` | Yes | Peer email (`null` if deactivated). |
| `is_deactivated` | `boolean` | No | `true` if peer is deactivated. |
| `can_view_profile` | `boolean` | No | Whether View Profile button should be shown. |
| `can_send_message` | `boolean` | No | Whether message input box should be shown. |
| `is_blocked_by_me` | `boolean` | No | Present in `user_to_user` chats. |
| `is_message_blocked_by_me` | `boolean` | No | Present in `user_to_user` chats. |
| `disabled_reason` | `string` | Yes | `"You have blocked this person. Click here to unblock."`, `"You can’t send messages to this user right now."`, or `null`. |

#### `other_party` Object Fields (Gym Peer)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `type` | `string` | No | `"gym"`. |
| `id` | `string (uuid)` | No | Gym UUID. |
| `name` | `string` | No | Gym name. |
| `profile_picture_url` | `string` | Yes | Gym profile picture URL. |
| `can_view_profile` | `boolean` | No | `true`. |
| `can_send_message` | `boolean` | No | `true`. |

#### Response Payload (`200 OK` — Active Peer Example)

```json
[
  {
    "id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
    "conversation_type": "user_to_user",
    "user_a": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
    "user_b": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "gym_a": null,
    "gym_b": null,
    "participants": [
      {
        "id": "11111111-2222-3333-4444-555555555555",
        "participant_type": "user",
        "user": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
        "user_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
        "profile_id": "22222222-3333-4444-5555-666666666666",
        "user_email": "alice@example.com",
        "user_full_name": "Alice Smith",
        "avatar_url": "https://cdn.manygym.com/avatars/alice.jpg",
        "is_deactivated": false,
        "gym": null,
        "gym_name": null,
        "container": "inbox",
        "is_archived": false,
        "unread_count": 1,
        "last_read_at": null,
        "is_muted": false
      },
      {
        "id": "33333333-4444-5555-6666-777777777777",
        "participant_type": "user",
        "user": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
        "user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
        "profile_id": "44444444-5555-6666-7777-888888888888",
        "user_email": "bob@example.com",
        "user_full_name": "Bob Builder",
        "avatar_url": "https://cdn.manygym.com/avatars/bob.jpg",
        "is_deactivated": false,
        "gym": null,
        "gym_name": null,
        "container": "inbox",
        "is_archived": false,
        "unread_count": 0,
        "last_read_at": "2026-11-30T08:00:00Z",
        "is_muted": false
      }
    ],
    "other_party": {
      "type": "user",
      "id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
      "user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
      "profile_id": "44444444-5555-6666-7777-888888888888",
      "avatar_url": "https://cdn.manygym.com/avatars/bob.jpg",
      "name": "Bob Builder",
      "email": "bob@example.com",
      "is_deactivated": false,
      "can_view_profile": true,
      "can_send_message": true,
      "is_blocked_by_me": false,
      "is_message_blocked_by_me": false,
      "disabled_reason": null
    },
    "container": "inbox",
    "unread_count": 1,
    "is_muted": false,
    "is_archived": false,
    "pin_locked": false,
    "can_send_message": true,
    "can_view_profile": true,
    "is_blocked_by_me": false,
    "is_message_blocked_by_me": false,
    "is_other_user_deactivated": false,
    "disabled_reason": null,
    "last_message_at": "2026-11-30T08:30:00Z",
    "last_message_preview": "🔒 Encrypted Message",
    "created_at": "2026-11-30T07:00:00Z"
  }
]
```

#### Response Payload (`200 OK` — Deactivated Peer & "I Blocked Someone" States)

Deactivated peer (`other_party` and top-level flags):

```json
{
  "other_party": {
    "type": "user",
    "id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "profile_id": null,
    "avatar_url": null,
    "name": "Manygym user",
    "email": null,
    "is_deactivated": true,
    "can_view_profile": false,
    "can_send_message": false,
    "is_blocked_by_me": false,
    "is_message_blocked_by_me": false,
    "disabled_reason": "You can’t send messages to this user right now."
  },
  "can_send_message": false,
  "can_view_profile": false,
  "is_other_user_deactivated": true,
  "disabled_reason": "You can’t send messages to this user right now."
}
```

When the authenticated user blocked the peer (`is_blocked_by_me: true`):

```json
{
  "can_send_message": false,
  "can_view_profile": true,
  "is_blocked_by_me": true,
  "is_other_user_deactivated": false,
  "disabled_reason": "You have blocked this person. Click here to unblock."
}
```

---

### 3.2. Create / Retrieve Conversation & Get Conversation Detail

- **Create / Retrieve:** `POST /api/v1/messaging/conversations/`
  - Request fields: `conversation_type` (`""`, `"user_to_user"`, `"user_to_gym"`, `"gym_to_user"`, `"gym_to_gym"`), `target_user_id` (UUID), `target_gym_id` (UUID), `source_gym_id` (UUID)
  - Response (`201 Created`): Single `Conversation` object (same shape as Section 3.1).
- **Detail:** `GET /api/v1/messaging/conversations/{conversation_id}/`
  - Query Parameters: `gym_id` (UUID, optional), `device_id` (string, optional)
  - Response (`200 OK`): Single `Conversation` object (same shape as Section 3.1).

---

### 3.3. Move Conversation Container (`inbox`, `archived`, `spam`)

- **Endpoints:** `POST /api/v1/messaging/conversations/{conversation_id}/move/` or `PATCH /api/v1/messaging/conversations/{conversation_id}/container/`
- **Query Parameters:** `gym_id` (`string (uuid)`, optional)

#### Request Payload Fields

| Field | Type | Required | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `container` | `string` | Yes | `"inbox"`, `"archived"`, or `"spam"` | Target container. `"requests"` is rejected (`400 Bad Request`). |

#### Request Payload (JSON)

```json
{
  "container": "archived"
}
```

#### Response Payload (`200 OK`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `message` | `string` | Confirmation message. |
| `conversation_id` | `string (uuid)` | Conversation UUID. |
| `container` | `string` | Updated container (`"inbox"`, `"archived"`, or `"spam"`). |
| `is_archived` | `boolean` | `true` if `container` is `"archived"`. |

```json
{
  "message": "Conversation moved to archived.",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
  "container": "archived",
  "is_archived": true
}
```

---

### 3.4. Accept Message Request

- **Endpoint:** `POST /api/v1/messaging/conversations/{conversation_id}/accept-request/`

#### Request Payload (JSON)

```json
{}
```

#### Response Payload (`200 OK`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `message` | `string` | Confirmation message. |
| `conversation_id` | `string (uuid)` | Conversation UUID. |
| `container` | `string` | `"inbox"`. |

```json
{
  "message": "Message request accepted.",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
  "container": "inbox"
}
```

---

### 3.5. Get Unread Conversations Count (Browser Tab & Message Menu Badge)

- **Endpoint:** `GET /api/v1/messaging/unread-count/`
- **Query Parameters:** `gym_id` (`string (uuid)`, optional), `device_id` (`string`, optional)
- **Calculation:** Total `inbox` conversations with `unread_count > 0`. Excludes `archived`, `spam`, `requests`, and locked E2EE conversations.

#### Response Payload (`200 OK`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `unread_conversations_count` | `integer` | Number of unread `inbox` conversations. |
| `unread_conversations` | `integer` | Alias of `unread_conversations_count`. |
| `browser_tab_title` | `string` | `"Manygym (<count>)"` when `> 0`, or `"Manygym"` when `0`. |
| `pin_locked` | `boolean` | `true` if personal E2EE Pin Code session is locked. |

```json
{
  "unread_conversations_count": 1,
  "unread_conversations": 1,
  "browser_tab_title": "Manygym (1)",
  "pin_locked": false
}
```

---

### 3.6. Block on Getting Messages (Message-Only Block)

#### List Message-Blocked Users

- **Endpoint:** `GET /api/v1/messaging/message-blocks/`

```json
[
  {
    "id": "e1f2a3b4-c5d6-7890-1234-567890abcdef",
    "blocked_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "email": "bob@example.com",
    "first_name": "Bob",
    "last_name": "Builder",
    "full_name": "Bob Builder",
    "avatar_url": "https://cdn.manygym.com/avatars/bob.jpg",
    "created_at": "2026-11-30T08:00:00Z"
  }
]
```

#### Block User on Getting Messages (Global)

- **Endpoint:** `POST /api/v1/messaging/message-blocks/`

```json
{
  "user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901"
}
```

Response (`201 Created`):

```json
{
  "id": "e1f2a3b4-c5d6-7890-1234-567890abcdef",
  "blocked_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
  "email": "bob@example.com",
  "first_name": "Bob",
  "last_name": "Builder",
  "full_name": "Bob Builder",
  "avatar_url": "https://cdn.manygym.com/avatars/bob.jpg",
  "created_at": "2026-11-30T08:00:00Z"
}
```

#### Unblock User on Getting Messages (Global)

- **Endpoint:** `DELETE /api/v1/messaging/message-blocks/{user_id}/`

```json
{
  "message": "User unblocked on getting messages."
}
```

#### Block / Unblock Messages from Conversation Peer

- **Block:** `POST /api/v1/messaging/conversations/{conversation_id}/block-messages/`
  - Request: `{}`
  - Response (`200 OK`):

```json
{
  "message": "Blocked incoming messages from this user.",
  "blocked_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
  "is_message_blocked_by_me": true
}
```

- **Unblock:** `DELETE /api/v1/messaging/conversations/{conversation_id}/block-messages/`
  - Response (`200 OK`):

```json
{
  "message": "Unblocked incoming messages from this user.",
  "blocked_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
  "is_message_blocked_by_me": false
}
```

---

### 3.7. Get & Send Conversation Messages

- **Get Messages:** `GET /api/v1/messaging/conversations/{conversation_id}/messages/`
  - Query Parameters: `limit` (`1`–`100`, default `50`), `before` (UUID or ISO datetime), `after` (UUID or ISO datetime), `order` (`"asc"` or `"desc"`), `gym_id` (UUID), `device_id` (string)
  - Returns `[]` for `user_to_user` conversations when `pin_session_active` is `false`. Excludes messages hidden for the viewer. Preserves history when peer is deactivated (with `sender_user_full_name: "Manygym user"`).
- **Send Message:** `POST /api/v1/messaging/conversations/{conversation_id}/messages/`
  - Request Fields: `message`, `plaintext`, `ciphertext`, `nonce`, `ephemeral_public_key`, `recipient_key_fingerprint`, `sender_device_id`, `encrypted_keys`, `sender_type`, `sender_gym_id`, `search_tokens`, `shared_search_tokens`

#### Message Object Fields (`200 OK` Array / `201 Created`)

| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | `string (uuid)` | No | Message UUID. |
| `conversation_id` | `string (uuid)` | No | Conversation UUID. |
| `sender_type` | `string` | No | `"user"` or `"gym"`. |
| `sender_user_id` | `string (uuid)` | Yes | Sender user UUID. |
| `sender_user_full_name` | `string` | Yes | Sender full name (`"Manygym user"` if deactivated). |
| `sender_gym_id` | `string (uuid)` | Yes | Sender gym UUID. |
| `sender_gym_name` | `string` | Yes | Sender gym name. |
| `sender_device_id` | `string` | No | Sender device ID. |
| `is_encrypted` | `boolean` | No | `true` for E2EE personal messages; `false` for plaintext gym messages. |
| `message` | `string` | Yes | Plaintext body when `is_encrypted` is `false`; `null` when `true`. |
| `ciphertext` | `string` | No | Base64 ciphertext. |
| `nonce` | `string` | No | Base64 nonce. |
| `ephemeral_public_key` | `string` | No | Base64 ephemeral X25519 public key. |
| `recipient_key_fingerprint` | `string` | No | Recipient key fingerprint. |
| `encrypted_keys` | `object` | No | Wrapped session keys map. |
| `delivery_status` | `string` | No | `"sent"`, `"delivered"`, or `"read"`. |
| `sent_at` | `string (datetime)` | No | Sent timestamp. |
| `delivered_at` | `string (datetime)` | Yes | Delivered timestamp. |
| `read_at` | `string (datetime)` | Yes | Read timestamp. |

```json
[
  {
    "id": "e4f5a6b7-c8d9-0123-ef01-234567890123",
    "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
    "sender_type": "user",
    "sender_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "sender_user_full_name": "Manygym user",
    "sender_gym_id": null,
    "sender_gym_name": null,
    "sender_device_id": "bob-pixel-9",
    "is_encrypted": true,
    "message": null,
    "ciphertext": "aGVsbG8gd29ybGQgZW5jcnlwdGVkIQ==",
    "nonce": "bm9uY2V2YWx1ZQ==",
    "ephemeral_public_key": "ZXBoZW1lcmFsX2tleQ==",
    "recipient_key_fingerprint": "f1a2b3c4d5e6f7a8",
    "encrypted_keys": {},
    "delivery_status": "read",
    "sent_at": "2026-11-30T08:15:00Z",
    "delivered_at": null,
    "read_at": "2026-11-30T08:16:00Z"
  }
]
```

---

### 3.8. Related User Endpoints (Social Block, View Profile & Account Lifecycle)

- **Social Block User ("I blocked someone"):**
  - `POST /api/v1/users/settings/blocked-users/`
    - Request: `{"user_id": "<uuid>", "reason": "<optional string>"}`
    - Response (`201 Created`): `{ "id", "blocked_user_id", "email", "first_name", "last_name", "full_name", "avatar_url", "reason", "created_at" }`
  - `DELETE /api/v1/users/settings/blocked-users/{user_id}/` -> `200 OK` `{"message": "User unblocked successfully."}`
- **View Profile ("Someone blocked me"):**
  - `GET /api/v1/users/{user_id}/profile/about/` and `GET /api/v1/users/{user_id}/profile/media/`
  - Response when target user blocked requester (`404 Not Found`):

```json
{
  "code": "RESOURCE_NOT_FOUND",
  "message": "This page isn't available.",
  "details": {}
}
```

- **Account Deactivation / Deletion:**
  - `POST /api/v1/users/settings/access-control/`
  - Deactivate request: `{"action": "deactivate"}` (preserves conversations & history; displays peer as `"Manygym user"`).
  - Delete request: `{"action": "delete", "password": "<password>", "confirmation": "delete"}` (immediately deletes all conversations and message history for that user).

---

## 4. Real-Time WebSocket Events

- **URL:** `ws://<host>/ws/chat/?token=<ACCESS_TOKEN>&gym_id=<OPTIONAL_GYM_UUID>&device_id=<OPTIONAL_DEVICE_ID>`

### 4.1. `connection_established`

```json
{
  "type": "connection_established",
  "user_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "email": "alice@example.com",
  "gym_id": null,
  "unread_conversations_count": 1,
  "browser_tab_title": "Manygym (1)",
  "pin_locked": false
}
```

### 4.2. `new_message`

```json
{
  "type": "new_message",
  "message": {
    "id": "e4f5a6b7-c8d9-0123-ef01-234567890123",
    "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
    "conversation_type": "user_to_user",
    "sender_type": "user",
    "sender_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "sender_gym_id": null,
    "sender_gym_name": null,
    "sender_device_id": "bob-pixel-9",
    "is_encrypted": true,
    "message": null,
    "ciphertext": "aGVsbG8gd29ybGQgZW5jcnlwdGVkIQ==",
    "nonce": "bm9uY2V2YWx1ZQ==",
    "ephemeral_public_key": "ZXBoZW1lcmFsX2tleQ==",
    "recipient_key_fingerprint": "f1a2b3c4d5e6f7a8",
    "encrypted_keys": {},
    "delivery_status": "sent",
    "sent_at": "2026-11-30T09:00:00Z"
  }
}
```

### 4.3. `incoming_notification`

Not dispatched for `archived`, `spam`, `requests`, muted chats, or blocked incoming messages.

```json
{
  "type": "incoming_notification",
  "message": {
    "id": "e4f5a6b7-c8d9-0123-ef01-234567890123",
    "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
    "conversation_type": "user_to_user",
    "sender_type": "user",
    "sender_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "sender_gym_id": null,
    "sender_gym_name": null,
    "sender_device_id": "bob-pixel-9",
    "is_encrypted": true,
    "message": null,
    "ciphertext": "aGVsbG8gd29ybGQgZW5jcnlwdGVkIQ==",
    "nonce": "bm9uY2V2YWx1ZQ==",
    "ephemeral_public_key": "ZXBoZW1lcmFsX2tleQ==",
    "recipient_key_fingerprint": "f1a2b3c4d5e6f7a8",
    "encrypted_keys": {},
    "delivery_status": "sent",
    "sent_at": "2026-11-30T09:00:00Z"
  },
  "unread_conversations_count": 1,
  "browser_tab_title": "Manygym (1)"
}
```

### 4.4. `pin_required`

Sent instead of `new_message` / `incoming_notification` when `user_to_user` messages arrive while the 30-day Pin Code session is inactive or expired.

```json
{
  "type": "pin_required",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef"
}
```

### 4.5. `pin_activated`

```json
{
  "type": "pin_activated",
  "data": {
    "user_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
    "session_key": "device:alice-web-chrome",
    "expires_at": "2026-12-30T09:00:00Z"
  },
  "unread_conversations_count": 1,
  "browser_tab_title": "Manygym (1)"
}
```

### 4.6. `unread_count_update`

```json
{
  "type": "unread_count_update",
  "data": {
    "unread_conversations_count": 1,
    "unread_conversations": 1,
    "browser_tab_title": "Manygym (1)",
    "pin_locked": false
  }
}
```
