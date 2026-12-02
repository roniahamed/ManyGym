# Messaging frontend integration · Device PIN, history sync and Moment replies

Use a personal access token in `Authorization: Bearer <access_token>` and `Content-Type: application/json` for JSON bodies. Persist one unique `device_id` per installation (up to 100 characters). Send it as `X-Device-Id` on HTTP requests and as `device_id` on the WebSocket. If a request body also supplies the ID, use the same value. Without a device identifier, the API falls back to the access token and a token change can trigger another prompt.

## 1. Check the PIN when opening Messaging

`GET /api/v1/messaging/keys/backup/status/` · No body. Optional query parameter: `device_id`.

| Status | Frontend action |
|---|---|
| `can_set_pin: true` | Offer first-time PIN setup. |
| `pin_required: true` | Hide cached personal chat content and prompt for the five-digit PIN. |
| `is_locked: true` | Wait until `locked_until` before retrying verification. |
| `has_pin_code: true` and `pin_session_active: true` | Show history. Recheck status at `pin_session_expires_at` and on resume. |

**200 · New device with an existing backup**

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

## 2. Set the first PIN

`POST /api/v1/messaging/keys/backup/` · Also accepts `PUT`. Setup activates the current device for 30 days. Repeated setup returns 409.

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

**200 response**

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

## 3. Verify a new or expired device

`POST /api/v1/messaging/keys/backup/verify-pin/` · Alias: `POST /api/v1/messaging/keys/backup/restore/`. Send the PIN as a string to preserve leading zeros. A successful verification starts a fresh 30-day session on this device. Other devices keep their own expiry.

#### Request Payload Fields

| Field | Type | Required | Constraints / Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `pin_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | User's 5-digit Pin Code. |
| `recovery_code` | `string` | Conditional | 5 digits (`^\d{5}$`), default `""` | Backward-compatible alias for `pin_code`. |
| `auth_proof` | `string` | Conditional | Max `255` chars, default `""` | Client-derived auth proof. |
| `success` | `boolean` | No | `boolean` or `null`, default `null` | Optional client result. A backup without a verifier requires a PIN that decrypts the bundle. |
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

**200 · Verified device**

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

`registered_device` is null unless registration includes a device ID, identity key and signed prekey. `restored_keys` is present when the server decrypts the bundle with the PIN. Its fields depend on the saved bundle. A client using proof-only verification decrypts the returned bundle locally.

**Secondary recovery request**

```json
{
  "use_recovery": true
}
```

**200 · Recovery bundle only**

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

Fetching this bundle leaves the PIN session locked. Use PIN verification to start history sync.

**403 · Incorrect PIN**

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

## 4. Sync conversation history

`GET /api/v1/messaging/conversations/?container=all` · No body. Omit `limit` for the complete list. Optional query fields: `container` (default `inbox`, also `requests`, `archived`, `spam`, `all`), `limit` (1–100), `device_id`, `gym_id` (gym context).

**200 · Conversation list**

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

For a gym peer, `other_party` contains `type`, `id`, `name`, `profile_picture_url`, `can_view_profile` and `can_send_message`. It can also be null. In a gym inbox, a user peer omits the two block flags.

`GET /api/v1/messaging/conversations/{conversation_id}/messages/` · No body.

| Query field | Accepted value |
|---|---|
| `order` | `asc` (default) or `desc`. |
| `limit` | Default 50, maximum 100. |
| `after`, `before` | Exclusive message UUID or ISO-8601 timestamp. Use UUIDs for pagination so tied timestamps are retained. |
| `device_id` | Current installation ID. |
| `gym_id` | Optional gym context UUID for a gym conversation. |

On a new installation, request the first ascending page without a cursor for every conversation. Save each page, then request the next with `after` set to its last message ID. Continue until the response is an empty array. On reconnect, resume from the last saved cursor for each conversation. Merge live events by message ID. A locked personal thread also returns `[]`; keep its cursor and resume after verification.

**200 · History page containing a Moment reply**

```json
[
  {
    "id": "e4f5a6b7-c8d9-0123-ef01-234567890123",
    "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
    "sender_type": "user",
    "sender_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "sender_user_full_name": "Bob Builder",
    "sender_gym_id": null,
    "sender_gym_name": null,
    "sender_device_id": "",
    "is_encrypted": true,
    "message": "Great session!",
    "ciphertext": "eyJ0eXBlIjoibW9tZW50X3JlcGx5Iiwic3RvcnlfaWQiOiIwMDAwMDAwMC0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwMDMiLCJtb21lbnRfaWQiOiIwMDAwMDAwMC0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwMDMiLCJtZWRpYV91cmwiOiJodHRwczovL2FwaS5leGFtcGxlLmNvbS9tZWRpYS9zZXNzaW9uLm1wNCIsInRodW1ibmFpbF91cmwiOiJodHRwczovL2FwaS5leGFtcGxlLmNvbS9tZWRpYS9zZXNzaW9uLm1wNCIsImNhcHRpb24iOiJNb3JuaW5nIHNlc3Npb24iLCJtZXNzYWdlIjoiR3JlYXQgc2Vzc2lvbiEifQ==",
    "nonce": "moment_reply",
    "ephemeral_public_key": "",
    "recipient_key_fingerprint": "",
    "encrypted_keys": {},
    "delivery_status": "sent",
    "sent_at": "2026-12-02T08:00:00Z",
    "delivered_at": null,
    "read_at": null,
    "moment_preview": null
  }
]
```

For ordinary personal messages, decrypt the ciphertext using the recovered keys. For a Moment reply, display `message` when `nonce` is `moment_reply`. For supported plaintext Moment links, `moment_preview` can contain `id`, `moment_url`, `container_url`, `media_type`, `media_url`, `thumbnail_url`, `caption` and `expires_at`.

## 5. Send a Moment reply or comment

`POST /api/v1/moments/{moment_id}/reply/` · Equivalent collection paths: `replies/`, `comments/`, `message/`. The Moment must be visible and active. Submit once per user per Moment. The active profile determines the sender.

**Reply request** · One nonblank message per signed-in user per Moment, up to 1,000 characters. Accepted text keys in priority order are `message`, `comment`, `comment_text`, `text`. Optional `media_url` accepts up to 1,000 characters.

```json
{
  "message": "Great session!",
  "media_url": null
}
```

**201 · Created reply**

```json
{
  "id": "00000000-0000-4000-8000-000000000006",
  "story_id": "00000000-0000-4000-8000-000000000003",
  "user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
  "user_name": "Bob Builder",
  "user_avatar_url": null,
  "owner_type": "user",
  "gym_id": null,
  "gym_name": null,
  "gym_avatar_url": null,
  "message": "Great session!",
  "media_url": "",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
  "created_at": "2026-12-02T08:00:00Z",
  "updated_at": "2026-12-02T08:00:00Z"
}
```

Open the chat identified by `conversation_id` when present. The server creates the chat entry with the reply; sending a second message would duplicate it. Check Message Requests as well as the inbox. The reply attachment is in the reply response; the chat preview refers to the original Moment.

**Decoded Moment payload from the history example**

```json
{
  "type": "moment_reply",
  "story_id": "00000000-0000-4000-8000-000000000003",
  "moment_id": "00000000-0000-4000-8000-000000000003",
  "media_url": "https://api.example.com/media/session.mp4",
  "thumbnail_url": "https://api.example.com/media/session.mp4",
  "caption": "Morning session",
  "message": "Great session!"
}
```

## 6. Receive live updates

`/ws/chat/?token=<access_token>&device_id=<device_id>` · Optional `gym_id` selects a gym inbox. Join an open thread to receive its live messages.

**Join request and response**

```json
{
  "action": "join_conversation",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef"
}
```

```json
{
  "type": "joined_conversation",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef"
}
```

**Locked device · Show the PIN prompt**

```json
{
  "type": "pin_required",
  "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef"
}
```

**Verified device · Resume history sync**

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

**Open conversation · Moment reply**

```json
{
  "type": "new_message",
  "message": {
    "id": "e4f5a6b7-c8d9-0123-ef01-234567890123",
    "conversation_id": "c1d2e3f4-a5b6-7890-1234-567890abcdef",
    "sender_type": "user",
    "sender_user_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
    "sender_gym_id": null,
    "sender_gym_name": null,
    "sender_device_id": "",
    "is_encrypted": true,
    "message": "Great session!",
    "ciphertext": "eyJ0eXBlIjoibW9tZW50X3JlcGx5Iiwic3RvcnlfaWQiOiIwMDAwMDAwMC0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwMDMiLCJtb21lbnRfaWQiOiIwMDAwMDAwMC0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwMDMiLCJtZWRpYV91cmwiOiJodHRwczovL2FwaS5leGFtcGxlLmNvbS9tZWRpYS9zZXNzaW9uLm1wNCIsInRodW1ibmFpbF91cmwiOiJodHRwczovL2FwaS5leGFtcGxlLmNvbS9tZWRpYS9zZXNzaW9uLm1wNCIsImNhcHRpb24iOiJNb3JuaW5nIHNlc3Npb24iLCJtZXNzYWdlIjoiR3JlYXQgc2Vzc2lvbiEifQ==",
    "nonce": "moment_reply",
    "ephemeral_public_key": "",
    "recipient_key_fingerprint": "",
    "encrypted_keys": {},
    "delivery_status": "sent",
    "sent_at": "2026-12-02T08:00:00Z",
    "conversation_type": "user_to_user",
    "story_id": "00000000-0000-4000-8000-000000000003"
  }
}
```

An inbox notification uses the same nested `message` object, with `type: "incoming_notification"` and two additional top-level fields: `unread_conversations_count` (integer) and `browser_tab_title` (string). Muted, archived, spam and request conversations suppress this notification. History sync still follows the conversation’s visibility rules.
