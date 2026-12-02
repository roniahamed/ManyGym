# Mute API · Frontend integration

The Mute sheet has two independent switches, **Posts** and **Moments**. Each setting belongs to the signed-in viewer and applies to one other user. Muting or unmuting sends no notification.

## Endpoint

| Item | Value |
|---|---|
| Path | `/api/v1/users/{user_id}/mute/` |
| Equivalent path | `/api/v1/auth/{user_id}/mute/` |
| `user_id` | Required path parameter. UUID of another active user. |
| Authorization | `Authorization: Bearer <access_token>` for both methods |
| Content type | `application/json` for the PATCH payload |
| Query parameters | None |

## Switch fields

| JSON field | Type | Default | Effect when true |
|---|---|---|---|
| `posts` | Boolean | `false` | Hides the target’s personal Posts from the viewer’s Post feeds, including reposts of those Posts. Also hides active Moments that share those Posts. |
| `moments` | Boolean | `false` | Hides the target’s personal Moments from the viewer’s active Moment lists. |

## GET · Load the switches

Send no request body. Both fields appear in every successful response. A viewer opening the sheet for the first time receives these defaults.

**200 OK**

```json
{
  "posts": false,
  "moments": false
}
```

## PATCH · Save a switch change

Send either field or both. Use `true` to mute and `false` to unmute. An omitted field keeps its saved value. Both fields reject `null`.

**Request payload** · Mute Moments only.

```json
{
  "moments": true
}
```

**200 OK** · If Posts was off, the saved settings are:

```json
{
  "posts": false,
  "moments": true
}
```

Use the returned values for both switches. Refresh the affected feeds after a successful change.

## Errors

| HTTP status | Error code | Cause |
|---|---|---|
| 400 | `VALIDATION_ERROR` | The target is the viewer, the payload is empty, a field is unknown, a value is invalid, or the JSON is malformed. |
| 401 | `AUTHENTICATION_REQUIRED` | The access token is missing, expired, or invalid. |
| 404 | `NOT_FOUND` | The target UUID belongs to an inactive user or no matching user exists. |
| 405 | `METHOD_NOT_ALLOWED` | Unsupported HTTP method. |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Unsupported request content type. |

**400 response for an empty PATCH payload**

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed for the submitted data.",
  "details": ["Supply posts, moments, or both."]
}
```

`code` and `message` are strings. `details` can be a list of messages, an object mapping invalid field names to message lists, or an object containing error information such as `detail`.
