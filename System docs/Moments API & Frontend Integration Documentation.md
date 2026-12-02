# Moments API · Frontend integration

Personal and gym profiles use `/api/v1/moments/`. The legacy base `/api/v1/stories/` serves the same routes. Paths below are relative to the Moments base unless they start with `/api/`. Send `Authorization: Bearer <access_token>` for authenticated operations. For public reads, include the token to get the viewer’s own access, reply, view and reaction state. Use JSON for requests and responses, and multipart form data for binary uploads. GET requests have no body.

## Publish, read and manage Moments

| Method and path | Access | Request | Success response |
|---|---|---|---|
| POST base | Signed in | Create payload below | 201 Moment |
| GET base | Public read | Optional query: `owner_type` (user/gym), `user_id`, `gym_id`, `privacy`, `feed_type` (all/followed/connected/public), `page`, `page_size` | 200 page of Moments, newest first |
| GET `my/` | Active profile | Optional `include_expired` (default false), `include_archived` (default true), `page`, `page_size` | 200 page of owned Moments |
| GET `{moment_id}/` | Viewer with access | Optional `mark_viewed=true` records an authenticated view | 200 Moment |
| PATCH `{moment_id}/` | Owner or gym manager | Update payload below | 200 updated Moment |
| DELETE `{moment_id}/` | Owner or gym manager | No body | 200 deletion response |

**Create request**

```json
{
  "media_url": "https://api.example.com/media/session.mp4",
  "thumbnail_url": null,
  "file_size_bytes": 250000,
  "duration_seconds": 12.5,
  "source_post_id": "00000000-0000-4000-8000-000000000004",
  "caption": "Morning session",
  "background_color": "#111827",
  "privacy": "public",
  "lifetime_hours": 18
}
```

| Input | Accepted value |
|---|---|
| `file` | One multipart image (JPG/JPEG, PNG or WebP, up to 10 MB) or video (MP4 or MOV, up to 200 MB). File aliases include `media_file`, `media`, `files`. |
| `media_url`, `thumbnail_url` | Strings up to 1,000 characters. Supply either a file or a media URL. The thumbnail is optional. |
| `source_post_id` | Optional accessible post UUID. A source post with supported media can supply the attachment when both file and URL are omitted. |
| `file_size_bytes`, `duration_seconds` | Optional nonnegative integer bytes (default 0) and number of seconds (nullable). |
| `caption`, `background_color` | Optional nullable strings. Caption limit 500 characters. Use a hex color such as `#111827`. |
| `privacy` | Default `public`. Both profiles accept `public`, `followers`, `private`. Gyms also accept `members_only` (alias `gym_members_only`). |
| `lifetime_hours`, `lifetime` | Hours as an integer or supported hour string, e.g. `18h`. Allowed hours: 6, 12, 18 (default), 24, 48. Both names must agree if supplied. |

The authenticated context supplies the uploader and owning profile. The backend detects `media_type`. Gym management requires the owner or an authorized manager with `stories:manage` or `posts:manage`.

**PATCH request** · All fields are optional. Omission keeps the current value. Send null to clear the caption or color. A lifetime change recalculates expiry from publication.

```json
{
  "caption": null,
  "background_color": null,
  "privacy": "followers",
  "lifetime_hours": 24,
  "is_archived": false
}
```

**Moment response** · The same object appears in lists, tray buckets and containers.

```json
{
  "id": "00000000-0000-4000-8000-000000000003",
  "container_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/",
  "moment_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/00000000-0000-4000-8000-000000000003/",
  "owner_type": "gym",
  "user_id": "00000000-0000-4000-8000-000000000001",
  "user_name": "Alex Lee",
  "user_avatar_url": null,
  "gym_id": "00000000-0000-4000-8000-000000000002",
  "gym_name": "North Gym",
  "gym_avatar_url": null,
  "source_post_id": "00000000-0000-4000-8000-000000000004",
  "source_post": {
    "id": "00000000-0000-4000-8000-000000000004",
    "owner_type": "gym",
    "gym_id": "00000000-0000-4000-8000-000000000002",
    "gym_name": "North Gym",
    "author_user_id": "00000000-0000-4000-8000-000000000001",
    "author_name": "Alex Lee",
    "content_text": "Morning session",
    "privacy": "public",
    "is_repost": false,
    "source_post_id": null,
    "published_at": "2026-12-02T08:00:00Z"
  },
  "media_url": "https://api.example.com/media/session.mp4",
  "original_url": "https://api.example.com/media/session.mp4",
  "optimized_url": null,
  "thumbnail_url": null,
  "media_type": "video",
  "processing_status": "completed",
  "file_size_bytes": 250000,
  "width": 720,
  "height": 1280,
  "duration_seconds": 12.5,
  "caption": "Morning session",
  "background_color": "#111827",
  "lifetime_hours": 18,
  "lifetime_label": "18 hours",
  "privacy": "public",
  "published_at": "2026-12-02T08:00:00Z",
  "expires_at": "2026-12-03T02:00:00Z",
  "is_expired": false,
  "is_archived": false,
  "views_count": 1,
  "reactions_count": 1,
  "replies_count": 1,
  "comments_count": 1,
  "has_viewed": true,
  "has_replied": true,
  "my_reply": "Great session!",
  "created_at": "2026-12-02T08:00:00Z",
  "updated_at": "2026-12-02T08:00:00Z"
}
```

Personal Moments have null gym fields. `source_post_id` and `source_post` are null for standalone uploads. Avatars, alternate media URLs, dimensions, duration, caption and color can be absent in the media record and returned as null. `media_type` is `picture` or `video`. Processing states are `pending`, `processing`, `completed`, `failed`. Play/pause and sound are local video controls. `comments_count` mirrors `replies_count`.

**DELETE response**

```json
{
  "message": "Story deleted successfully."
}
```

**Paginated response** · Pages start at 1. Default size 20, maximum 100. Each endpoint defines its own result item.

```json
{
  "count": 0,
  "total_pages": 1,
  "current_page": 1,
  "next": null,
  "previous": null,
  "results": []
}
```

## Tray, containers and shared links

| GET path | Query | 200 response |
|---|---|---|
| `tray/` | Optional `owner_type`, `feed_type` | Array of tray buckets |
| `containers/{user_id}/` | None | Personal container |
| `containers/gyms/{gym_id}/` | None | Gym container |
| `containers/{user_id}/{moment_id}/` | None | One visible active Moment |
| `containers/gyms/{gym_id}/{moment_id}/` | None | One visible active Moment |

These reads accept anonymous viewers where the audience permits. Copy the returned `moment_url` or `container_url`. Access uses the opening viewer’s identity. Containers exclude expired and archived Moments. A mismatched profile and Moment ID returns 404.

**Tray response** · Each `stories` entry is a full Moment. Own buckets come first, followed by unviewed buckets and then recency. Play each bucket oldest first.

```json
[
  {
    "container_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/",
    "owner_type": "gym",
    "owner_id": "00000000-0000-4000-8000-000000000002",
    "owner_name": "North Gym",
    "owner_avatar_url": null,
    "latest_story_at": "2026-12-02T08:00:00Z",
    "has_unviewed": false,
    "stories_count": 1,
    "is_self": true,
    "stories": [
      {
        "id": "00000000-0000-4000-8000-000000000003",
        "container_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/",
        "moment_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/00000000-0000-4000-8000-000000000003/",
        "owner_type": "gym",
        "user_id": "00000000-0000-4000-8000-000000000001",
        "user_name": "Alex Lee",
        "user_avatar_url": null,
        "gym_id": "00000000-0000-4000-8000-000000000002",
        "gym_name": "North Gym",
        "gym_avatar_url": null,
        "source_post_id": "00000000-0000-4000-8000-000000000004",
        "source_post": {
          "id": "00000000-0000-4000-8000-000000000004",
          "owner_type": "gym",
          "gym_id": "00000000-0000-4000-8000-000000000002",
          "gym_name": "North Gym",
          "author_user_id": "00000000-0000-4000-8000-000000000001",
          "author_name": "Alex Lee",
          "content_text": "Morning session",
          "privacy": "public",
          "is_repost": false,
          "source_post_id": null,
          "published_at": "2026-12-02T08:00:00Z"
        },
        "media_url": "https://api.example.com/media/session.mp4",
        "original_url": "https://api.example.com/media/session.mp4",
        "optimized_url": null,
        "thumbnail_url": null,
        "media_type": "video",
        "processing_status": "completed",
        "file_size_bytes": 250000,
        "width": 720,
        "height": 1280,
        "duration_seconds": 12.5,
        "caption": "Morning session",
        "background_color": "#111827",
        "lifetime_hours": 18,
        "lifetime_label": "18 hours",
        "privacy": "public",
        "published_at": "2026-12-02T08:00:00Z",
        "expires_at": "2026-12-03T02:00:00Z",
        "is_expired": false,
        "is_archived": false,
        "views_count": 1,
        "reactions_count": 1,
        "replies_count": 1,
        "comments_count": 1,
        "has_viewed": true,
        "has_replied": true,
        "my_reply": "Great session!",
        "created_at": "2026-12-02T08:00:00Z",
        "updated_at": "2026-12-02T08:00:00Z"
      }
    ]
  }
]
```

**Container response** · An empty visible collection returns an empty array. Each populated entry in `moments` is a full Moment. Exactly one profile ID is populated.

```json
{
  "user_id": null,
  "gym_id": "00000000-0000-4000-8000-000000000002",
  "container_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/",
  "moments": []
}
```

## Profile audience

`GET audience/` returns the active profile’s settings. `PUT audience/` replaces them and returns the saved settings. Both require authentication. A gym-context token selects the gym’s followers. Personal settings use the user’s followers. Changes apply to existing Moments.

| Required `mode` | Eligible audience |
|---|---|
| `everyone` (initial default) | Anyone allowed by the Moment and profile privacy |
| `followers` | Current followers |
| `except_followers` | Current followers outside the selection |
| `only_followers` | Current followers inside the selection |

`follower_ids` is an optional array of current follower **user UUIDs**, defaulting to empty. Only the two selection modes accept a nonempty array. Per-Moment privacy, blocks and applicable gym restrictions also apply.

**PUT request and 200 GET/PUT response**

```json
{
  "mode": "only_followers",
  "follower_ids": [
    "00000000-0000-4000-8000-000000000005"
  ]
}
```

## Collaboration requests

Use the current profile’s token. `POST collaborations/` invites a profile to an active Moment owned by the sender profile. `moment_id` and `recipient_id` are required UUIDs. Optional `recipient_type` is `user` (default) or `gym`. An invitation grants no additional viewing rights.

**POST request**

```json
{
  "moment_id": "00000000-0000-4000-8000-000000000003",
  "recipient_type": "user",
  "recipient_id": "00000000-0000-4000-8000-000000000005"
}
```

**POST response** · 201 for a new invitation, 200 for an existing invitation. The invitation ID is an integer.

```json
{
  "id": 42
}
```

**GET collaborations/ · 200 response** · Sent and received invitations, newest first. Match profile type and ID to determine direction. The API supports sending and listing invitations.

```json
[
  {
    "id": 42,
    "moment_id": "00000000-0000-4000-8000-000000000003",
    "sender_type": "gym",
    "sender_id": "00000000-0000-4000-8000-000000000002",
    "recipient_type": "user",
    "recipient_id": "00000000-0000-4000-8000-000000000005",
    "created_at": "2026-12-02T08:00:00Z"
  }
]
```

## Views and replies

| Method and path | Access and request | Success response |
|---|---|---|
| POST `{moment_id}/view/` | Signed in, no body | 200 view receipt |
| GET `{moment_id}/viewers/` | Owner or gym manager, optional `page`, `page_size` | 200 page of viewers |
| POST `{moment_id}/reply/` | Signed in, active visible Moment, reply payload | 201 reply |
| GET `{moment_id}/replies/` | Signed in, optional `page`, `page_size` | 200 page of replies. Managers see all; other viewers see their own. |
| DELETE `{moment_id}/replies/{reply_id}/` | Reply author, owner or authorized manager, no body | 200 deletion receipt |

The collection names `reply/`, `replies/`, `comments/`, and `message/` all accept GET and POST. Reply deletion also accepts `comments/{reply_id}/`.

**View receipt** · Repeat views return `newly_viewed: false` and the message `Story already viewed.`

```json
{
  "message": "Story view recorded.",
  "views_count": 1,
  "newly_viewed": true
}
```

**Viewer item**

```json
{
  "id": "00000000-0000-4000-8000-000000000006",
  "viewer_user_id": "00000000-0000-4000-8000-000000000005",
  "viewer_name": "Sam Park",
  "viewer_avatar_url": null,
  "viewed_at": "2026-12-02T08:00:00Z"
}
```

**Reply request** · One nonblank message per signed-in user per Moment, up to 1,000 characters. Accepted text keys in priority order are `message`, `comment`, `comment_text`, `text`. Optional `media_url` accepts up to 1,000 characters.

```json
{
  "message": "Great session!",
  "media_url": null
}
```

**Reply response and list item**

```json
{
  "id": "00000000-0000-4000-8000-000000000006",
  "story_id": "00000000-0000-4000-8000-000000000003",
  "user_id": "00000000-0000-4000-8000-000000000005",
  "user_name": "Sam Park",
  "user_avatar_url": null,
  "owner_type": "user",
  "gym_id": null,
  "gym_name": null,
  "gym_avatar_url": null,
  "message": "Great session!",
  "media_url": "",
  "conversation_id": "00000000-0000-4000-8000-000000000007",
  "created_at": "2026-12-02T08:00:00Z",
  "updated_at": "2026-12-02T08:00:00Z"
}
```

After success, replace the input with the returned `message`. On reopen, use the Moment’s `has_replied` and `my_reply`. Deleting a reply clears the text while keeping the one-reply limit. A duplicate submission returns 400. `conversation_id` can be null.

**Reply deletion receipt**

```json
{
  "message": "Reply deleted successfully."
}
```

## Reactions

| Method and path | Input | Success response |
|---|---|---|
| GET `/api/v1/reactions/items/` | Public | 200 catalog with `count` and `results` |
| GET `{moment_id}/reactions/` | Optional `page`, `page_size`, `reaction_item_id`, `reaction_code` (alias `code`) | 200 standard page of reaction details plus `summary` |
| GET `{moment_id}/reactions/summary/` | Public read subject to Moment access | 200 summary |
| POST `{moment_id}/reactions/` | Signed in, reaction payload | 201 created, 200 updated or toggled off |
| DELETE `{moment_id}/reactions/` | Signed in, optional actor fields `owner_type`, `gym_id` | 200 removal result |

The reaction routes also resolve under `/api/v1/reactions/moments/{moment_id}/` and its `summary/` suffix.

**POST request** · Send `reaction_code` or `reaction_item_id` from the catalog. Optional actor fields are `owner_type` and `gym_id`. Gym identity can come from a gym token. The target comes from the URL. The shared reaction input also recognizes `post_id`, `story_id`, `moment_id`, and `comment_id`; omit these on this route.

```json
{
  "reaction_code": "fire",
  "owner_type": "user"
}
```

**Catalog response**

```json
{
  "count": 1,
  "results": [
    {
      "id": "00000000-0000-4000-8000-000000000008",
      "code": "fire",
      "emoji": "🔥",
      "label": "Fire",
      "order": 1,
      "is_active": true
    }
  ]
}
```

**POST response** · The nested `reaction` is also the reaction-list item. The nested `summary` is the complete summary endpoint response. `top_reactions` contains up to three entries. `viewer_reaction` is nullable. Repeating the same reaction returns `status: "removed"` and `reaction: null`.

```json
{
  "status": "created",
  "reaction": {
    "id": "00000000-0000-4000-8000-000000000006",
    "user_id": "00000000-0000-4000-8000-000000000005",
    "user_name": "Sam Park",
    "user_avatar_url": null,
    "owner_type": "user",
    "gym_id": null,
    "gym_name": null,
    "gym_avatar_url": null,
    "reaction_item": {
      "id": "00000000-0000-4000-8000-000000000008",
      "code": "fire",
      "emoji": "🔥",
      "label": "Fire",
      "order": 1,
      "is_active": true
    },
    "post_id": null,
    "story_id": "00000000-0000-4000-8000-000000000003",
    "comment_id": null,
    "created_at": "2026-12-02T08:00:00Z",
    "updated_at": "2026-12-02T08:00:00Z"
  },
  "target": {
    "id": "00000000-0000-4000-8000-000000000003",
    "type": "story",
    "reactions_count": 1
  },
  "summary": {
    "total_reactions": 1,
    "reaction_counts": [
      {
        "reaction_item_id": "00000000-0000-4000-8000-000000000008",
        "code": "fire",
        "emoji": "🔥",
        "label": "Fire",
        "count": 1
      }
    ],
    "top_reactions": [
      {
        "code": "fire",
        "emoji": "🔥",
        "count": 1
      }
    ],
    "viewer_reaction": {
      "id": "00000000-0000-4000-8000-000000000006",
      "reaction_item_id": "00000000-0000-4000-8000-000000000008",
      "code": "fire",
      "emoji": "🔥",
      "label": "Fire",
      "owner_type": "user",
      "gym_id": null,
      "created_at": "2026-12-02T08:00:00Z"
    }
  }
}
```

**DELETE response** · Status is `removed` or `not_found`.

```json
{
  "status": "removed",
  "target": {
    "id": "00000000-0000-4000-8000-000000000003",
    "type": "story",
    "reactions_count": 0
  },
  "summary": {
    "total_reactions": 0,
    "reaction_counts": [],
    "top_reactions": [],
    "viewer_reaction": null
  }
}
```

## Share a Moment in chat

`POST /api/v1/messaging/conversations/{conversation_id}/messages/` returns 201 with the sent message. GET on the same path returns a 200 array of message objects. Both require participant authentication. History accepts `limit` (default 50, maximum 100), `before`, `after` (message UUID or timestamp), `order` (asc/desc), and `gym_id`.

**Plaintext chat request** · Use `message` or its alias `plaintext` where the conversation permits plaintext.

```json
{
  "message": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/00000000-0000-4000-8000-000000000003/",
  "sender_type": "user"
}
```

For personal E2EE chats, encrypt the link on the client. Send `ciphertext` and `nonce`. Other messaging inputs are `ephemeral_public_key`, `recipient_key_fingerprint`, `sender_device_id`, `encrypted_keys`, `sender_type`, `sender_gym_id`, `search_tokens`, and `shared_search_tokens`. The last two are optional arrays of up to 200 blinded tokens each. Encryption and device-key formats are defined in the [Messaging integration guide](Messaging%20%26%20E2EE%20API%20%26%20Frontend%20Integration%20Documentation.md).

**Message response** · A visible same-host Moment link in a plaintext message can produce `moment_preview`. The server returns null for encrypted messages and unavailable previews. After local decryption, fetch the link with the reader’s credentials to render the current preview.

Gym-sent messages additionally include `sender_gym_id` and `sender_gym_name` when available.

```json
{
  "id": "00000000-0000-4000-8000-000000000006",
  "conversation_id": "00000000-0000-4000-8000-000000000007",
  "sender_type": "user",
  "sender_user_id": "00000000-0000-4000-8000-000000000005",
  "sender_user_full_name": "Sam Park",
  "sender_device_id": "",
  "is_encrypted": false,
  "message": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/00000000-0000-4000-8000-000000000003/",
  "moment_preview": {
    "id": "00000000-0000-4000-8000-000000000003",
    "moment_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/00000000-0000-4000-8000-000000000003/",
    "container_url": "https://api.example.com/api/v1/moments/containers/gyms/00000000-0000-4000-8000-000000000002/",
    "media_type": "video",
    "media_url": "https://api.example.com/media/session.mp4",
    "thumbnail_url": null,
    "caption": "Morning session",
    "expires_at": "2026-12-03T02:00:00Z"
  },
  "ciphertext": "",
  "nonce": "",
  "ephemeral_public_key": "",
  "recipient_key_fingerprint": "",
  "encrypted_keys": {},
  "delivery_status": "sent",
  "sent_at": "2026-12-02T08:00:00Z",
  "delivered_at": null,
  "read_at": null,
  "sender_gym_id": null
}
```

**Moment reply in chat** · For a linked reply with `nonce` equal to `moment_reply`, the `message` field contains the display text. The `ciphertext` field contains this base64-encoded JSON object.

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

## Errors

400 covers invalid fields, invalid follower selections, expired or duplicate replies. 401 requires authentication. 403 indicates insufficient permissions or restricted access. 404 covers missing resources and Moments unavailable through a container link. Handle privacy and expiry errors when opening a shared link or refreshing its preview.

**Error response**

```json
{
  "code": "VALIDATION_ERROR",
  "message": "You already replied to this moment.",
  "details": {}
}
```
