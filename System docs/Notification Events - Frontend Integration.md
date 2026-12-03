# Notification events — frontend changes

The eleven product events use six new notification types, two updated triggers and three existing integrations. The backend creates the notification after the source action succeeds or the expiry task runs. Receiving any of these events requires no notification-creation request.

## Existing integrations

| Event | Type and recipient | Target and additional `data` fields |
| --- | --- | --- |
| 1 · Post reaction | `post_liked` for a like, otherwise `reaction`. Delivered to the post owner. | `post` · reacted-to post ID. `actor_id`, optional `actor_gym_id`, `reaction_code`, `reaction_emoji`. Action URL is `/api/v1/posts/{target_id}/`. |
| 6 · Follow request | `follow_requested`. Delivered to the user whose approval is required. | `follow_request` · request ID. `actor_id`. Action URL is `/api/v1/users/follow-requests/`. While pending, `actions.accept` and `actions.decline` contain POST URLs accepting `{}`. |
| 8 · Membership request approved | `member_request_accepted`. Delivered to the applicant. | `member_request` · approved request ID. `actor_id`, `actor_gym_id`, `gym_id`, `request_id`, `member_id`. Action URL is `/gyms/{gym_id}/`. |

## Existing events with new triggers

| Type | Change |
| --- | --- |
| 2 · Post comments and replies · `comment`, `comment_reply` | A reply at any depth now also notifies the post owner. If the owner wrote the parent comment, they receive one `comment_reply`. Otherwise, the owner receives `comment` and the parent author receives `comment_reply`. The author of the new reply is skipped. Both types target the new comment or reply at `/api/v1/comments/{target_id}/`. Additional data fields are `actor_id`, optional `actor_gym_id`, `post_id`, `comment_id` and `parent_comment_id`. The parent ID is null for a top-level comment and populated for a reply. |
| 5 · New follower · `follow` | The followed user now receives this event when a direct follow is created or a pending request is accepted. Repeated requests for an existing follow produce no additional event. Route to the follower’s profile using `target_type: "user"` and `target_id`. The payload includes `data.actor_id`; `action_url` is empty. |

## New notification types

The existing feed delivers these events automatically. For all six types, `action_url` is an empty string, `request_status` is null and `actions` is an empty object. Route using `target_type` and `target_id`. Every `data` object contains `notification_type`, `target_type`, `target_id` and `action_url`, plus the fields listed below. IDs are UUID strings.

| Type | Recipient and trigger | `target_type` and meaning of `target_id` | Additional `data` fields | Preference category |
| --- | --- | --- | --- | --- |
| 3 · Profile share · `post_shared` | Source post owner when another user shares the post to a profile | `post` · new profile post | `actor_id`, `source_post_id`, optional `actor_gym_id` | `post_activity` |
| 4 · Moment share · `story_shared` | Selected story owner when another user shares it to Moments | `story` · new Moment | `actor_id`, `source_story_id`, optional `actor_gym_id` | `post_activity` |
| 7 · Gym invitation · `member_invitation` | Registered user matching the invited email when a gym sends or resends a membership invitation | `member` · invited member record | `gym_id`, `actor_gym_id` | `gym_activity` |
| 9 · Gym enquiry · `new_enquiry` | Gym owner when an enquiry is created | `enquiry` · new enquiry | `gym_id` | `gym_activity` |
| 10 · Three-day reminder · `membership_expiring` | Gym owner and linked member when an active subscription ends in three days | `subscription` · expiring subscription | `gym_id`, `member_id`, `end_date` | `gym_activity` |
| 11 · Expiration · `membership_expired` | Gym owner and linked member on the day after the subscription’s inclusive end date | `subscription` · expired subscription | `gym_id`, `member_id`, `end_date` | `gym_activity` |

Expiry checks run at 00:05 UTC. Both expiry types use a calendar date for `end_date`. Invitation acceptance uses the token in the invitation email.

**Notification detail · HTTP 200 · three-day reminder**

```json
{
  "id": "00000000-0000-4000-8000-000000000001",
  "notification_type": "membership_expiring",
  "group_key": "membership_expiring:00000000-0000-4000-8000-000000000006:2026-12-05",
  "version": 1,
  "latest_activity_at": "2026-12-02T00:05:00Z",
  "actor_count": 0,
  "request_status": null,
  "actions": {},
  "title": "Membership expires in 3 days",
  "body": "Sara Ali · North Gym · End date 2026-12-05",
  "data": {
    "notification_type": "membership_expiring",
    "target_type": "subscription",
    "target_id": "00000000-0000-4000-8000-000000000006",
    "action_url": "",
    "gym_id": "00000000-0000-4000-8000-000000000002",
    "member_id": "00000000-0000-4000-8000-000000000005",
    "end_date": "2026-12-05"
  },
  "target_type": "subscription",
  "target_id": "00000000-0000-4000-8000-000000000006",
  "action_url": "",
  "is_read": false,
  "read_at": null,
  "created_at": "2026-12-02T00:05:00Z",
  "actor": null,
  "actor_gym": null,
  "gym": {
    "id": "00000000-0000-4000-8000-000000000002",
    "name": "North Gym",
    "logo_url": ""
  }
}
```

When populated, `actor` contains `id`, `email`, `full_name` and `profile_photo`. Both `actor_gym` and `gym` use the gym object shape shown above.

## Share a story to Moments

**POST `/api/v1/moments/` · JSON request**

```json
{
  "source_story_id": "00000000-0000-4000-8000-000000000004",
  "privacy": "public",
  "caption": "Morning session",
  "background_color": "#111827"
}
```

`source_story_id` is the required UUID for this operation. Optional fields are `privacy` (default `public`), `caption` (up to 500 characters) and `background_color` (hex color). Personal privacy values are `public`, `followers`, `private`; gyms also support `members_only`. The authenticated context identifies the publisher. The selected story must be active, publicly visible and accessible to the caller. Media and expiry come from the source. Omit upload fields, `source_post_id` and lifetime overrides.

**Shared Moment response · HTTP 201**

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
  "source_post_id": null,
  "source_post": null,
  "media_url": "https://api.example.com/media/session.mp4",
  "original_url": null,
  "optimized_url": null,
  "thumbnail_url": "https://api.example.com/media/session.mp4",
  "media_type": "video",
  "processing_status": "completed",
  "file_size_bytes": 250000,
  "width": null,
  "height": null,
  "duration_seconds": 12.5,
  "caption": "Morning session",
  "background_color": "#111827",
  "lifetime_hours": 18,
  "lifetime_label": "18 hours",
  "privacy": "public",
  "published_at": "2026-12-02T08:00:00Z",
  "expires_at": "2026-12-03T01:00:00Z",
  "is_expired": false,
  "is_archived": false,
  "views_count": 0,
  "reactions_count": 0,
  "replies_count": 0,
  "comments_count": 0,
  "has_viewed": false,
  "has_replied": false,
  "my_reply": null,
  "created_at": "2026-12-02T08:00:00Z",
  "updated_at": "2026-12-02T08:00:00Z",
  "source_story_id": "00000000-0000-4000-8000-000000000004"
}
```

`source_story_id` is null for Moments created without a source story. On a reshare, the Moment response identifies the original story, while notification `data.source_story_id` identifies the selected share. Use `expires_at` for the countdown. HTTP 400 covers conflicting media or invalid input. HTTP 404 means the selected story is unavailable.

## Real-time notifications and selected Moment audiences

The chat WebSocket sends `{"type":"notification.alert","notification":{...}}` when an in-app notification is created or updated. `notification` contains the same notification representation as the REST API. Reconnect after a disconnection and refresh the notification feed to recover missed events.

For a post or profile repost, use `"privacy":"only_followers"` with `"follower_ids":["<user-uuid>"]`. Moment creation and post-to-Moment reposts also accept these fields to restrict that individual Moment to the selected current followers. The owner or authorized gym staff retain access. A shared post's original privacy also applies. The separate `/api/v1/moments/audience/` setting continues to apply to direct Moments.

The membership expiry job runs at 00:05 UTC and matches exact end dates: three days ahead for active subscriptions, or the previous day for active or expired subscriptions. For example, on 3 December it matches 6 December and 2 December respectively.
