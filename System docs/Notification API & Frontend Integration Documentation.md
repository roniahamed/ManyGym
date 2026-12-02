# Notifications API — frontend integration

**Base path** `/api/v1/notifications/`. All REST endpoints require `Authorization: Bearer <access_token>`. Send JSON bodies with `Content-Type: application/json`. Paths below are relative to the base unless they start with `/api/`. IDs are strings. Timestamps use ISO 8601.

The feed belongs to the authenticated recipient. A gym-context token narrows feed operations to items with that gym context. `X-Gym-Context` can supply a gym ID when the token has none. Preferences and devices belong to the user across contexts.

## Feed and read operations

| Method and path | Request body | Success response |
| --- | --- | --- |
| GET `/` | None. See query parameters below. | 200, page or cursor envelope |
| GET `{id}/` | None | 200, notification object |
| GET `unread-count/` | None | 200, `{"unread_count":1}` |
| PATCH or POST `{id}/read/` or `{id}/mark-read/` | `{"version":5}` | 200, current notification object |
| POST `batch-read/` | Required UUID list and optional version map, shown below | 200, `{"marked_read_count":1}` |
| POST `mark-all-read/` | Empty or `{}` | 200, `{"marked_read_count":4}` |
| DELETE `clear-read/` | None | 200, `{"deleted_count":4}` |
| DELETE `{id}/` | None | 204, empty body |

`unread_count` counts unread feed items. `marked_read_count` counts items that changed to read. `deleted_count` counts read items removed from the feed.

### List query parameters

| Optional parameter | Type and behavior |
| --- | --- |
| `is_read` | Boolean. Omit for both states. |
| `notification_type` | One notification type from the category table below. |
| `type` | Alias for `notification_type`. An explicitly populated `notification_type` takes precedence. |
| `target_type` | Exact target kind, up to 50 characters. |
| `target_id` | Exact target identifier, up to 100 characters. |
| `page` | Page number starting at 1. Used when `cursor` is omitted. |
| `page_size` | Integer. Default 20, maximum 100. |
| `cursor` | Send `?cursor=` for the first cursor page. Pass the returned opaque `next_cursor` with the same filters for subsequent pages. Stop at null. |

Results are ordered by `latest_activity_at` descending, then `id` descending. Both envelopes return the same notification object in `results`.

**Page-number response, empty feed**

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

`count` is the total matching items. `next` and `previous` are page URLs or null.

**Cursor response, end of feed**

```json
{
  "results": [],
  "next_cursor": null
}
```

### Notification object

**GET detail response, 200**

```json
{
  "id": "00000000-0000-4000-8000-000000000001",
  "notification_type": "post_liked",
  "group_key": "post_liked:00000000-0000-4000-8000-000000000002:2026-12-02",
  "version": 5,
  "latest_activity_at": "2026-12-02T09:30:00Z",
  "actor_count": 5,
  "request_status": null,
  "actions": {},
  "title": "Sara and 4 others liked your post",
  "body": "Sara and 4 others liked your post",
  "data": {
    "notification_type": "post_liked",
    "target_type": "post",
    "target_id": "00000000-0000-4000-8000-000000000002",
    "action_url": "/api/v1/posts/00000000-0000-4000-8000-000000000002/",
    "actor_id": "00000000-0000-4000-8000-000000000003",
    "reaction_code": "like",
    "reaction_emoji": "👍"
  },
  "target_type": "post",
  "target_id": "00000000-0000-4000-8000-000000000002",
  "action_url": "/api/v1/posts/00000000-0000-4000-8000-000000000002/",
  "is_read": false,
  "read_at": null,
  "created_at": "2026-12-02T08:00:00Z",
  "actor": {
    "id": "00000000-0000-4000-8000-000000000003",
    "email": "sara@example.com",
    "full_name": "Sara",
    "profile_photo": ""
  },
  "actor_gym": null,
  "gym": null
}
```

| Fields | Type and interpretation |
| --- | --- |
| `id`, `group_key` | UUID feed item ID and string grouping key. Use `id` for read/delete operations. One post’s likes share an item per source UTC day. |
| `notification_type`, `title`, `body` | Type string and display strings. |
| `version`, `latest_activity_at`, `created_at` | Positive integer revision, latest source activity timestamp, and initial item timestamp. A new event can increase the revision without changing the latest timestamp. |
| `actor_count`, `actor` | Distinct user actor count and latest actor object or null. Actor fields are `id` (UUID), `email`, `full_name`, `profile_photo` (strings). Photo can be empty. |
| `actor_gym`, `gym` | Nullable gym objects. The former is the acting gym, the latter is the item’s gym context. Each has `id` (UUID), `name` and `logo_url` (strings). Logo can be empty. |
| `target_type`, `target_id`, `action_url` | Target kind, identifier and navigation path. All are strings and may be empty. Paths can be API detail routes or application routes. |
| `data` | Event-specific JSON object. Current producer fields are listed below. |
| `is_read`, `read_at` | Boolean and nullable timestamp. A new grouped event makes the item unread again. |
| `request_status`, `actions` | Current source status or null, and an object mapping available decisions to POST URLs. A resolved or unavailable request returns empty actions. |

**Mark as read.** Send the version displayed on screen, minimum 1. Omitting it uses 1. A mismatch returns HTTP 200 with the current item and preserves its read state. On success the same response shape has `is_read: true` and a populated `read_at`. Mark-all applies to the current feed regardless of displayed versions.

**Batch-read request**

```json
{
  "notification_ids": [
    "00000000-0000-4000-8000-000000000001"
  ],
  "versions": {
    "00000000-0000-4000-8000-000000000001": 5
  }
}
```

`notification_ids` accepts 1–100 UUIDs. `versions` maps item UUIDs to positive integers. An omitted entry uses version 1. Stale versions and inaccessible items do not contribute to the count.

### Event data and navigation

New items include `notification_type`, `target_type`, `target_id` and `action_url` inside `data`. Optional context keys are `actor_id`, `actor_gym_id` and `gym_id`. IDs are strings. Additional keys depend on the producer.

| Notification type | Target | Additional data |
| --- | --- | --- |
| `post_liked`, `reaction` | Post, comment or story as applicable | `reaction_code`, `reaction_emoji` |
| `comment`, `comment_reply` on posts | Specific comment or reply | `post_id`, `comment_id`, `parent_comment_id` (null for a top-level comment) |
| `comment` on moments | `moment` | `story_id`, `moment_id`, `reply_id`, nullable `conversation_id` |
| `follow_requested`, `mention_requested` | `follow_request`, `mention_request` | Request ID is in `target_id`. |
| `member_request` | `member_request` | `request_id`, `gym_id`, `applicant_email` |
| `member_request_accepted` | `member_request` | `request_id`, `gym_id`, `member_id` |
| `member_request_rejected` | `member_request` | `request_id`, `gym_id`, `rejection_reason` |
| `gym_invite` | `gym` | `gym_id`, `role_id`, `role_name`, `assignment_id` |
| `workout_assigned` | `routine_assignment` | Open `/api/v1/me/routines/{target_id}/`. |
| `diet_assigned` | `diet_assignment` | Open `/api/v1/me/diet-plans/{target_id}/`. |
| `follow` | `user` | Follower ID in `target_id`. |
| `post_shared`, `story_shared` | `post`, `story` | Newly created share ID in `target_id`; original selection in `source_post_id` or `source_story_id`. |
| `member_invitation`, `new_enquiry` | `member`, `enquiry` | `gym_id`; invitations also include `actor_gym_id`. |
| `membership_expiring`, `membership_expired` | `subscription` | `gym_id`, `member_id`, `end_date` (YYYY-MM-DD). |
| `system` | Producer-defined | Use the supplied target and data. |

[New notification types, changed triggers and Moment share payloads](Notification%20Events%20-%20Frontend%20Integration.md)

## Request actions

POST to a URL returned in `actions`. Refresh the notification after a decision or conflict. Each eligible gym reviewer has a separate feed item linked to the same source request.

| Source | Pending action keys | Possible `request_status` |
| --- | --- | --- |
| Follow request | `accept`, `decline` | `pending`, `accepted`, `rejected`, `cancelled`, `unavailable` |
| Mention request | `approve`, `decline` | `pending`, `approved`, `declined`, `unavailable` |
| Gym join request | `accept`, `decline` | `pending`, `accepted`, `rejected`, `cancelled`, `unavailable` |

### Follow

POST `/api/v1/users/follow-requests/{request_id}/accept/` or `reject/` with `{}`. The decline action points to `reject/`.

**Accept response, 200**

```json
{
  "message": "Follow request accepted.",
  "is_following": true,
  "status": "accepted",
  "request_id": "00000000-0000-4000-8000-000000000004",
  "requester_id": "00000000-0000-4000-8000-000000000003",
  "target_user_id": "00000000-0000-4000-8000-000000000005"
}
```

Rejection returns the same fields with `"message":"Follow request rejected."`, `"is_following":false` and `"status":"rejected"`.

### Post mentions

| Method and path | Request | JSON response |
| --- | --- | --- |
| POST `/api/v1/posts/{post_id}/mentions/` | `{"user_id":"00000000-0000-4000-8000-000000000005"}` | `{"id":"00000000-0000-4000-8000-000000000004","status":"pending"}`. 201 on creation, 200 with current status for an existing request. |
| GET `/api/v1/posts/{post_id}/mentions/` | No body | 200, array of approved mentions, e.g. `[{"id":"00000000-0000-4000-8000-000000000004","recipient_id":"00000000-0000-4000-8000-000000000005"}]`. |
| POST `/api/v1/posts/mention-requests/{request_id}/approve/` or `decline/` | `{}` | 200, `{"id":"00000000-0000-4000-8000-000000000004","status":"approved"}` or the same object with `"declined"`. A repeat decision returns 409 with only the current status, e.g. `{"status":"approved"}`. |

The post author requests a mention for another active user who can view the post. Only that recipient can decide.

### Gym join requests

POST `/api/v1/members/requests/{request_id}/accept/` or `reject/`. The decline action points to `reject/`. Accept uses the enrollment form. All form fields are optional. Dates use YYYY-MM-DD. Use multipart for a `profile_photo` upload. When supplying an initial payment, include its method. Allowed methods are `cash`, `credit_card`, `debit_card`, `bank_transfer`, `mobile_pay` and `other`.

**Accept request**

```json
{
  "plan_id": null,
  "start_date": null,
  "end_date": null,
  "assigned_trainer_id": null,
  "extra_amenity_ids": [],
  "initial_payment_amount": null,
  "initial_payment_method": null,
  "initial_payment_date": null,
  "initial_payment_notes": null,
  "first_name": "Sara",
  "last_name": "Ali",
  "email": "sara@example.com",
  "phone": null,
  "profile_photo": null,
  "profile_photo_url": null,
  "address": null,
  "city": null,
  "country": null,
  "date_of_birth": null,
  "sex": null,
  "nationality": null,
  "emergency_contact_name": null,
  "emergency_contact_phone": null,
  "emergency_contact_relationship": null,
  "internal_notes": null
}
```

**Accept response, 201, enrollment without a subscription**

```json
{
  "message": "Member request accepted and member successfully enrolled.",
  "member": {
    "first_name": "Sara",
    "last_name": "Ali",
    "email": "sara@example.com",
    "phone": null,
    "profile_photo_url": null,
    "address": null,
    "city": null,
    "country": null,
    "date_of_birth": null,
    "sex": null,
    "nationality": null,
    "emergency_contact_name": null,
    "emergency_contact_phone": null,
    "emergency_contact_relationship": null,
    "internal_notes": null,
    "id": "00000000-0000-4000-8000-000000000006",
    "gym_id": "00000000-0000-4000-8000-000000000007",
    "user_id": "00000000-0000-4000-8000-000000000003",
    "full_name": "Sara Ali",
    "joining_status": "joined",
    "invitation_sent_at": null,
    "assigned_trainer": null,
    "active_subscription": null,
    "subscriptions": [],
    "created_at": "2026-12-02T09:30:00Z",
    "updated_at": "2026-12-02T09:30:00Z"
  }
}
```

| Nested member field | Fields when populated |
| --- | --- |
| `assigned_trainer` | `id`, `name`, `email` |
| `active_subscription`, each entry in `subscriptions` | `id`, `plan_id`, `plan_name`, `plan_type`, `plan_price`, `joining_fee`, `membership_status`, `payment_status`, `start_date`, `end_date`, `total_sessions`, `remaining_sessions`, `total_cost`, `total_paid`, `extra_amenities`, `payments`, `created_at`, `updated_at` |
| Each entry in `extra_amenities` | `id`, `amenity_id`, `name`, `group_name`, `extra_fee`, `is_active`, `created_at` |
| Each entry in `payments` | `id`, `amount`, `payment_method`, `payment_date`, `is_initial_payment`, `notes`, `created_at` |

**Reject request** — `{"rejection_reason":"Membership is full."}`. The reason is optional, up to 500 characters.

**Reject response, 200**

```json
{
  "message": "Member request rejected successfully.",
  "request": {
    "id": "00000000-0000-4000-8000-000000000004",
    "gym_id": "00000000-0000-4000-8000-000000000007",
    "gym_name": "Studio",
    "user": {
      "id": "00000000-0000-4000-8000-000000000003",
      "first_name": "Sara",
      "last_name": "Ali",
      "email": "sara@example.com",
      "phone": null,
      "profile_photo_url": null
    },
    "interested_plan": {
      "id": "00000000-0000-4000-8000-000000000008",
      "name": "Monthly",
      "price": "50.00",
      "duration_value": 1,
      "duration_unit": "month",
      "plan_type": "time_based"
    },
    "notes": null,
    "status": "rejected",
    "rejection_reason": "Membership is full.",
    "created_member_id": null,
    "reviewed_by_name": "Jo",
    "reviewed_at": "2026-12-02T09:30:00Z",
    "created_at": "2026-12-02T09:30:00Z",
    "updated_at": "2026-12-02T09:30:00Z"
  }
}
```

## Preferences

GET `preferences/` takes no body and returns an array with all 18 category/channel combinations. Each entry contains `category` (string), `channel` (string) and `enabled` (boolean). Defaults are true for `in_app` and `push`, false for `email`.

| Category | Notification types |
| --- | --- |
| `post_activity` | `post_liked`, `reaction`, `comment`, `comment_reply`, `post_shared`, `story_shared` |
| `follows` | `follow`, `follow_requested` |
| `mentions` | `mention_requested` |
| `assignments` | `workout_assigned`, `diet_assigned` |
| `gym_activity` | `gym_invite`, `member_request`, `member_request_accepted`, `member_request_rejected`, `member_invitation`, `new_enquiry`, `membership_expiring`, `membership_expired` |
| `system` | `system` |

**GET response excerpt, 200** — `[{"category":"mentions","channel":"email","enabled":false}]`.

**PATCH `preferences/` request and 200 response** — `{"category":"mentions","channel":"email","enabled":true}`. Send all three fields for one setting.

## Push devices

| Method and path | Request | Success response |
| --- | --- | --- |
| GET `devices/` | No body | 200, array of device objects, including inactive devices, newest update first. |
| POST `devices/` | Registration JSON below | 201, a single device object, including on re-registration. |
| POST or DELETE `devices/unregister/` | `{"token":"example-fcm-token"}`. DELETE also accepts `?token=…` with an empty body. | 200, `{"unregistered":true,"message":"Device token unregistered successfully."}` |

`token` is a required nonblank string, maximum 500 characters. Optional strings `device_id` (120) and `device_name` (150) default to empty. Optional `platform` accepts `android` (default), `ios` or `web`. Register a refreshed token using the same device ID to deactivate its predecessor. The account supports up to ten active devices.

**Register request**

```json
{
  "token": "example-fcm-token",
  "device_id": "phone-1",
  "device_name": "Personal phone",
  "platform": "ios"
}
```

**Register response, 201**

```json
{
  "id": "00000000-0000-4000-8000-000000000009",
  "device_id": "phone-1",
  "device_name": "Personal phone",
  "platform": "ios",
  "is_active": true,
  "last_seen_at": "2026-12-02T09:30:00Z",
  "created_at": "2026-12-02T09:30:00Z"
}
```

## Push and live updates

FCM sends `notification.title` and `notification.body` for display. Standard push `data` contains the event data above plus `notification_id`. Values are strings, and null values are omitted. Push can be enabled independently of the in-app feed. Use the feed’s unread-count endpoint for the badge.

**Post-like push, client-visible payload**

```json
{
  "notification": {
    "title": "Sara reacted to your post",
    "body": "Sara reacted 👍 to your post."
  },
  "data": {
    "notification_type": "post_liked",
    "target_type": "post",
    "target_id": "00000000-0000-4000-8000-000000000002",
    "action_url": "/api/v1/posts/00000000-0000-4000-8000-000000000002/",
    "actor_id": "00000000-0000-4000-8000-000000000003",
    "reaction_code": "like",
    "reaction_emoji": "👍",
    "notification_id": "00000000-0000-4000-8000-000000000001"
  }
}
```

**Encrypted chat push, client-visible payload**

```json
{
  "notification": {
    "title": "Sara",
    "body": "Sent you an encrypted message."
  },
  "data": {
    "type": "chat_message",
    "conversation_id": "00000000-0000-4000-8000-000000000010",
    "message_id": "00000000-0000-4000-8000-000000000011",
    "sender_id": "00000000-0000-4000-8000-000000000003",
    "sender_type": "user",
    "sent_at": "2026-12-02T09:30:00Z"
  }
}
```

Gym chat pushes can also include `data.gym_id`. Sender type is `user` or `gym`. Chat pushes use conversation unread counts independently of the notification feed. Android uses high priority, default sound and channel `manygym_notifications`; APNs sends default sound and badge 1. Web Push carries title, body and string data.

**WebSocket availability.** The backend publishes feed changes internally, but the current `/ws/chat/` consumer has no handler forwarding those feed items to clients. Refresh the REST feed and badge on app resume or after a relevant push. The socket’s client-facing `incoming_notification` message is a chat event with `message`, `unread_conversations_count` and `browser_tab_title`.

## Errors

HTTP 400 indicates invalid input or cursor, 401 missing or invalid authentication, 403 insufficient permission, 404 a missing or inaccessible resource, and 409 an already processed or conflicting request. Standard errors contain `code` and `message` strings and `details` with field errors or additional context. The mention decision’s 409 response is shown above.

**Validation response, 400**

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed for the submitted data.",
  "details": {
    "version": [
      "Ensure this value is greater than or equal to 1."
    ]
  }
}
```
