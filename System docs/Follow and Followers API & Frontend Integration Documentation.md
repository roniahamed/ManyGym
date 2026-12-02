# Manygym follow and followers

All paths below start at `/api/v1/`. Send `Authorization: Bearer <access_token>` on every request. Use `Content-Type: application/json` for JSON bodies. IDs are UUID strings and timestamps are ISO 8601 strings.

## Personal privacy settings

| Profile | Follow requests toggle | Result for a new eligible follower |
|---|---|---|
| Public | Off (default) | Follows immediately |
| Public | On | Sends a pending request |
| Private | On or off | Sends a pending request |
| Gym | No toggle | Follows immediately |

**GET `users/settings/`** loads the signed-in user’s settings. No body.

**PATCH `users/settings/`** saves the toggle. Send only the changed field. Use JSON `false` to turn it off.

~~~json
{
  "require_follow_approval": true
}
~~~

Other accepted PATCH fields are optional.

| Field | Accepted value |
|---|---|
| `language` | Nonblank string, up to 20 characters |
| `video_autoplay`, `dark_mode`, `is_private`, `require_follow_approval` | Boolean |
| `who_can_follow`, `who_can_follow_me` | `everyone` or `friends_of_friends`. Both names address the same setting. |
| `who_can_message` | `everyone`, `followers`, `no_one` |
| `who_can_see_followers`, `who_can_see_following` | `everyone`, `followers`, `private` |

GET and PATCH return the full settings object (200).

~~~json
{
  "id": "55555555-5555-4555-8555-555555555555",
  "user_id": "11111111-1111-4111-8111-111111111111",
  "language": "en",
  "video_autoplay": true,
  "dark_mode": false,
  "two_factor_enabled": false,
  "is_private": false,
  "require_follow_approval": true,
  "who_can_follow": "everyone",
  "who_can_follow_me": "everyone",
  "who_can_message": "followers",
  "who_can_see_followers": "everyone",
  "who_can_see_following": "everyone",
  "is_deactivated": false,
  "deactivated_at": null,
  "is_deleted": false,
  "deleted_at": null,
  "created_at": "2026-12-02T09:00:00Z",
  "updated_at": "2026-12-02T09:00:00Z"
}
~~~

## Follow, follow back, and unfollow

**POST `follows/`** sends a follow or follow-back action. Use the other account’s ID. For a gym, use its ID and `"target_type": "gym"`.

~~~json
{
  "target_id": "22222222-2222-4222-8222-222222222222",
  "target_type": "user",
  "action": "follow"
}
~~~

| Input | Contract |
|---|---|
| `target_id` | Required UUID unless supplied as `id` or in the URL |
| `id` | Alias for `target_id` |
| `target_type` | Optional. `user` or `gym`. Omit for automatic detection. |
| `action` | Optional on POST. Defaults to `follow`. Use `unfollow` to end your outgoing follow. |

**DELETE `follows/{target_id}/`** unfollows with an empty body. POST and DELETE also accept the ID in the query or JSON body at `follows/`. The path ID takes precedence, then JSON, then query for the same field. Equivalent routes are `follow/`, `follow/{target_id}/`, and `users/follow/`.

**Following** (201 created, 200 already following). Gym responses use the same fields with the gym’s type, ID, and name.

~~~json
{
  "message": "Successfully followed user.",
  "is_following": true,
  "status": "following",
  "target_type": "user",
  "target_id": "22222222-2222-4222-8222-222222222222",
  "target_name": "Ben Ray"
}
~~~

**Requested** (201 created, 200 already pending). Save the request ID for cancellation.

~~~json
{
  "message": "Follow request sent successfully.",
  "is_following": false,
  "status": "pending",
  "target_type": "user",
  "target_id": "22222222-2222-4222-8222-222222222222",
  "target_name": "Ben Ray",
  "request_id": "33333333-3333-4333-8333-333333333333"
}
~~~

**Unfollowed** (200). The other account can still follow you. An outgoing pending request can also be withdrawn through this endpoint.

~~~json
{
  "message": "Successfully unfollowed user.",
  "is_following": false,
  "target_type": "user",
  "target_id": "22222222-2222-4222-8222-222222222222",
  "target_name": null
}
~~~

### Dedicated follow routes

These routes take the ID in the path and an empty body. Status codes match the unified routes.

| Route | Response fields |
|---|---|
| POST `users/{user_id}/follow/` | `message`, `is_following`, `status`, `target_user_id`, `target_user_name`. Pending responses also include `request_id`. |
| DELETE `users/{user_id}/follow/` | `message`, `is_following` (false), `target_user_id` |
| POST `gyms/{gym_id}/follow/` | `message`, `is_following` (true), `gym_id`, `gym_name` |
| DELETE `gyms/{gym_id}/follow/` | `message`, `is_following` (false), `gym_id`, `gym_name` (empty string) |

## Follow requests

**GET `users/follow-requests/`** takes no body. Query fields are `type` (default `received`, or `sent`), `status` (default `pending`, or `accepted`, `rejected`, `cancelled`, `all`), `page`, and `page_size`.

200 response without pagination

~~~json
[
  {
    "id": "33333333-3333-4333-8333-333333333333",
    "status": "pending",
    "created_at": "2026-12-02T09:00:00Z",
    "updated_at": "2026-12-02T09:00:00Z",
    "requester": {
      "user_id": "11111111-1111-4111-8111-111111111111",
      "email": "alice@example.com",
      "first_name": "Alice",
      "last_name": "Lee",
      "full_name": "Alice Lee",
      "avatar_url": null
    },
    "target_user": {
      "user_id": "22222222-2222-4222-8222-222222222222",
      "email": "ben@example.com",
      "first_name": "Ben",
      "last_name": "Ray",
      "full_name": "Ben Ray",
      "avatar_url": null
    }
  }
]
~~~

| Action | Method and path | Alternate path using the other user’s ID |
|---|---|---|
| Accept incoming | POST `users/follow-requests/{request_id}/accept/` | `users/{requester_id}/follow/accept/` or `users/{requester_id}/follow/confirm/` |
| Reject incoming | POST `users/follow-requests/{request_id}/reject/` | `users/{requester_id}/follow/reject/` |
| Cancel outgoing | POST or DELETE `users/follow-requests/{request_id}/cancel/` | `users/{target_user_id}/follow/cancel/` |

Each action takes an empty body and returns 200. The example shows acceptance. Rejection returns `"message": "Follow request rejected."`, `"status": "rejected"`, and `"is_following": false`. Cancellation returns `"message": "Follow request cancelled."`, `"status": "cancelled"`, and `"is_following": false`. All three return the same ID fields.

~~~json
{
  "message": "Follow request accepted.",
  "is_following": true,
  "status": "accepted",
  "request_id": "33333333-3333-4333-8333-333333333333",
  "requester_id": "11111111-1111-4111-8111-111111111111",
  "target_user_id": "22222222-2222-4222-8222-222222222222"
}
~~~

On acceptance, `is_following` describes the requester → recipient relationship. Show **Follow Back** only when the recipient has no outgoing follow or pending request to the requester. Follow Back uses the normal follow endpoint and respects the requester’s privacy.

## People → Followers and Following

All list requests use GET with an empty body and return 200. Use the signed-in user’s ID for their own People screen.

| Path | Response without pagination |
|---|---|
| `users/{user_id}/followers/` | Array of users following the account |
| `users/{user_id}/following/` | Array of users the account follows |
| `gyms/{gym_id}/followers/` | Array of follower rows with the same fields as user rows except `is_private` |
| `gyms/followed/` | Array of gym rows for the signed-in user |
| `gyms/{gym_id}/following/` | Empty array for an authorized viewer |
| `follows/{target_id}/` | Target’s follower summary. Also available at `follows/?target_id={uuid}` or with the `id` alias. |
| `follows/` | Signed-in user’s followed users and gyms |

**User followers or following**

~~~json
[
  {
    "user_id": "22222222-2222-4222-8222-222222222222",
    "email": "ben@example.com",
    "first_name": "Ben",
    "last_name": "Ray",
    "full_name": "Ben Ray",
    "avatar_url": null,
    "is_private": false,
    "followed_at": "2026-12-02T09:00:00Z"
  }
]
~~~

**Target follower summary**. For a gym, the type is `gym` and each follower row omits `is_private`. The top-level `is_following` indicates whether the viewer follows this target.

~~~json
{
  "target_type": "user",
  "target_id": "11111111-1111-4111-8111-111111111111",
  "followers_count": 1,
  "is_following": false,
  "followers": [
    {
      "user_id": "22222222-2222-4222-8222-222222222222",
      "email": "ben@example.com",
      "first_name": "Ben",
      "last_name": "Ray",
      "full_name": "Ben Ray",
      "avatar_url": null,
      "is_private": false,
      "followed_at": "2026-12-02T09:00:00Z"
    }
  ]
}
~~~

**My followed accounts**. Use outgoing user IDs here and pending target IDs from the sent requests list to distinguish **Following**, **Requested**, and **Follow Back** on follower rows.

~~~json
{
  "followed_users": [
    {
      "user_id": "22222222-2222-4222-8222-222222222222",
      "email": "ben@example.com",
      "first_name": "Ben",
      "last_name": "Ray",
      "full_name": "Ben Ray",
      "avatar_url": null,
      "is_private": false,
      "followed_at": "2026-12-02T09:00:00Z"
    }
  ],
  "followed_gyms": [
    {
      "gym_id": "44444444-4444-4444-8444-444444444444",
      "name": "North Gym",
      "primary_type": "gym",
      "profile_picture_url": null,
      "followed_at": "2026-12-02T09:00:00Z"
    }
  ],
  "total_followed_users": 1,
  "total_followed_gyms": 1
}
~~~

**Pagination.** Supply `page` (starts at 1) or `page_size` (default 20, maximum 100) to wrap a list or unified summary in `results`. The gym following endpoint always returns its array. For `GET follows/` without a target, pagination applies to followed users. Each page also includes the first page-size gyms and the full totals. Links are URLs or null.

Example paginated follower list (200)

~~~json
{
  "count": 1,
  "total_pages": 1,
  "current_page": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "user_id": "22222222-2222-4222-8222-222222222222",
      "email": "ben@example.com",
      "first_name": "Ben",
      "last_name": "Ray",
      "full_name": "Ben Ray",
      "avatar_url": null,
      "is_private": false,
      "followed_at": "2026-12-02T09:00:00Z"
    }
  ]
}
~~~

## Remove a follower

**DELETE `users/followers/{user_id}/`**. Pass the follower’s `user_id` from your Followers list. Request body is empty. Success is **204 No Content** with an empty response body. Remove the row after success. Your outgoing follow is preserved, and Manygym sends no removal notification.

## Errors

| HTTP status | When it applies |
|---|---|
| 400 | Invalid payload, self-follow, deactivated target, or attempt to follow someone you blocked |
| 401 | Missing, invalid, or expired access token |
| 403 | Target blocked the viewer, follow audience excludes the viewer, or list visibility restricts access. Private personal profiles restrict follower and following lists to the owner. |
| 404 | Target, pending request, or follow relationship is unavailable, or the requested page does not exist |
| 405 / 415 / 429 | Unsupported method, unsupported content type, or throttled request |

Example when the follower has already been removed. Validation errors can include field-specific messages in `details`.

~~~json
{
  "code": "RESOURCE_NOT_FOUND",
  "message": "This user is not following you.",
  "details": {}
}
~~~
