# Notification events — frontend changes

## Existing events with new triggers

| Type | Change |
| --- | --- |
| `comment`, `comment_reply` | A reply at any depth now also notifies the post owner. If the owner wrote the parent comment, they receive one `comment_reply`. Otherwise, the owner receives `comment` and the parent author receives `comment_reply`. The author of the new reply is skipped. A `comment` can therefore have a populated `data.parent_comment_id`. |
| `follow` | The followed user now receives this event when a direct follow is created or a pending request is accepted. Repeated requests for an existing follow produce no additional event. Route to the follower’s profile using `target_type: "user"` and `target_id`. The payload includes `data.actor_id`; `action_url` is empty. |

## New notification types

The existing feed delivers these events automatically. For all six types, `action_url` is an empty string, `request_status` is null and `actions` is an empty object. Route using `target_type` and `target_id`. Every `data` object contains `notification_type`, `target_type`, `target_id` and `action_url`, plus the fields listed below. IDs are UUID strings.

| Type | Recipient and trigger | `target_type` and meaning of `target_id` | Additional `data` fields | Preference category |
| --- | --- | --- | --- | --- |
| `post_shared` | Source post owner when another user shares the post to a profile | `post` · new profile post | `actor_id`, `source_post_id`, optional `actor_gym_id` | `post_activity` |
| `story_shared` | Selected story owner when another user shares it to Moments | `story` · new Moment | `actor_id`, `source_story_id`, optional `actor_gym_id` | `post_activity` |
| `member_invitation` | Registered user matching the invited email when a gym sends or resends a membership invitation | `member` · invited member record | `gym_id`, `actor_gym_id` | `gym_activity` |
| `new_enquiry` | Gym owner when an enquiry is created | `enquiry` · new enquiry | `gym_id` | `gym_activity` |
| `membership_expiring` | Gym owner and linked member when an active subscription ends in three days | `subscription` · expiring subscription | `gym_id`, `member_id`, `end_date` | `gym_activity` |
| `membership_expired` | Gym owner and linked member on the day after the subscription’s inclusive end date | `subscription` · expired subscription | `gym_id`, `member_id`, `end_date` | `gym_activity` |

Expiry checks run at 00:05 UTC. Both expiry types use a calendar date for `end_date`. Invitation acceptance uses the token in the invitation email.

**Example notification response · `data` object for a three-day reminder**

```json
{
  "notification_type": "membership_expiring",
  "target_type": "subscription",
  "target_id": "00000000-0000-4000-8000-000000000006",
  "action_url": "",
  "gym_id": "00000000-0000-4000-8000-000000000002",
  "member_id": "00000000-0000-4000-8000-000000000005",
  "end_date": "2026-12-05"
}
```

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

**201 response · added Moment field only**

```json
{
  "source_story_id": "00000000-0000-4000-8000-000000000004"
}
```

The new field is null for Moments created without a source story. On a reshare, the Moment response identifies the original story, while notification `data.source_story_id` identifies the selected share. Use `expires_at` for the countdown. HTTP 400 covers conflicting media or invalid input. HTTP 404 means the selected story is unavailable.
