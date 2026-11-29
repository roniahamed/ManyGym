# User Profile, Profile Picture, Cover Photo & Public About API & Frontend Integration Documentation

## 1. General Configuration

- **Primary Base URL:** `/api/v1/users/`
- **Backward-Compatible Alias Base URL:** `/api/v1/auth/`
- **Authentication:** Bearer JWT Token (`Authorization: Bearer <access_token>`)
- **Accepted Request Formats:** `multipart/form-data`, `application/x-www-form-urlencoded`, `application/json`
- **Response Format:** `application/json`
- **Standard Headers:**
  - `Authorization: Bearer <access_token>` (Required for all endpoints)
  - `Accept: application/json`
  - `Content-Type: application/json` (or `multipart/form-data` when uploading image files)

### Media Upload Constraints

| Attribute | Profile Picture (`avatar` / `profile_picture`) | Cover Photo (`cover_photo`) |
| :--- | :--- | :--- |
| Accepted File Formats | `.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.bmp`, `.gif`, `.tiff`, `.jfif`, `.avif` | `.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.bmp`, `.gif`, `.tiff`, `.jfif`, `.avif` |
| Maximum File Size | `10 MB` | `10 MB` |
| Output Format | WebP (`.webp`), EXIF orientation auto-corrected | WebP (`.webp`), EXIF orientation auto-corrected |
| Max Dimensions | `400 x 400` (`150 x 150` thumbnail) | `1920 x 1080` (`400 x 225` thumbnail) |
| Storage Subfolder | `avatars` | `users/covers` |
| URL Alternative | `avatar_url` or `profile_picture_url` (max `1000` chars) | `cover_photo_url` (max `1000` chars) |

### Global Error Envelope

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed for the submitted data.",
  "details": {
    "field_name": [
      "Field error message."
    ]
  }
}
```

### Status Codes

| Status Code | Error Code | Meaning |
| :--- | :--- | :--- |
| `200 OK` | - | Request succeeded. |
| `201 Created` | - | Resource created successfully. |
| `400 Bad Request` | `VALIDATION_ERROR` | Invalid field type, unsupported image format, oversized file (`> 10 MB`), invalid enum, or deactivated account. |
| `401 Unauthorized` | `AUTHENTICATION_REQUIRED` | Missing, expired, or invalid Bearer JWT token. |
| `403 Forbidden` | `PERMISSION_DENIED` | Target user account is private (`is_private: true`) or has blocked the requester. |
| `404 Not Found` | `RESOURCE_NOT_FOUND` | User, education record, or social link not found, or user account soft-deleted. |
| `405 Method Not Allowed` | `METHOD_NOT_ALLOWED` | HTTP method not supported on endpoint. |

---

## 2. Current User Profile Endpoints (`/me/`)

### 2.1. Get Current User Profile & Accessible Gyms

- **Endpoints:** `GET /api/v1/users/me/` (alias: `GET /api/v1/auth/me/`)

#### Response Payload Fields

| Field | Type | Description |
| :--- | :--- | :--- |
| `user` | `object` | Authenticated user account and profile object. |
| `user.id` | `string (uuid)` | User account UUID. |
| `user.email` | `string` | Primary registered email (read-only). |
| `user.secondary_email` | `string \| null` | Optional backup/recovery email address. |
| `user.first_name` | `string` | First name. |
| `user.last_name` | `string` | Last name. |
| `user.phone` | `string \| null` | Phone number. |
| `user.status` | `string` | Account status (`"active"`, `"inactive"`, `"suspended"`, `"deactivated"`, `"deleted"`). |
| `user.is_verified` | `boolean` | Email verification status. |
| `user.created_at` | `string (datetime)` | Account creation timestamp. |
| `user.updated_at` | `string (datetime)` | Account last update timestamp. |
| `user.profile` | `object` | Linked `UserProfile` attributes. |
| `user.profile.avatar_url` | `string (uri) \| null` | Absolute URL to profile picture. |
| `user.profile.cover_photo_url` | `string (uri) \| null` | Absolute URL to cover photo. |
| `user.profile.address` | `string \| null` | Street / current address. |
| `user.profile.current_address` | `string \| null` | Read-only alias for `address`. |
| `user.profile.home_town` | `string \| null` | User home town. |
| `user.profile.city` | `string \| null` | City name. |
| `user.profile.country` | `string \| null` | Country name. |
| `user.profile.date_of_birth` | `string (date) \| null` | Date of birth (`YYYY-MM-DD`). |
| `user.profile.sex` | `string \| null` | Sex string. |
| `user.profile.gender` | `string \| null` | Gender enum (`"male"`, `"female"`, `"other"`, `"prefer_not_to_say"`). |
| `user.profile.nationality` | `string \| null` | Nationality. |
| `user.profile.hobbies` | `array<string>` | List of user hobbies. |
| `user.profile.about_you` | `string \| null` | Short bio (max `320` chars). |
| `user.profile.favourite_quote` | `string \| null` | Favourite quote (max `160` chars). |
| `user.profile.is_private` | `boolean` | Private account flag. |
| `user.profile.created_at` | `string (datetime)` | Profile creation timestamp. |
| `user.profile.updated_at` | `string (datetime)` | Profile update timestamp. |
| `current_context` | `object` | Active token session context. |
| `current_context.type` | `string` | `"personal"` or `"gym"`. |
| `current_context.gym_id` | `string (uuid) \| null` | Active gym UUID when in gym context, else `null`. |
| `current_context.gym_name` | `string \| null` | Active gym name when in gym context, else `null`. |
| `current_context.profile_picture_url` | `string (uri) \| null` | Active gym profile picture URL, else `null`. |
| `current_context.scopes` | `array<string>` | Effective RBAC scopes in active context. |
| `accessible_gyms` | `array<object>` | Owned and assigned gyms (active gym sorted first). |
| `accessible_gyms[].gym_id` | `string (uuid)` | Gym UUID. |
| `accessible_gyms[].name` | `string` | Gym display name. |
| `accessible_gyms[].role` | `string` | `"Owner"` or assigned staff role name. |
| `accessible_gyms[].is_owner` | `boolean` | `true` if user owns the gym. |
| `accessible_gyms[].primary_type` | `string` | Gym facility category. |
| `accessible_gyms[].profile_picture_url` | `string (uri) \| null` | Gym profile picture URL. |

#### Response Payload (200 OK)

```json
{
  "user": {
    "id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
    "email": "alex.morgan@manygym.com",
    "secondary_email": null,
    "first_name": "Alex",
    "last_name": "Morgan",
    "phone": "+14155552671",
    "status": "active",
    "is_verified": true,
    "created_at": "2026-11-01T12:00:00Z",
    "updated_at": "2026-11-29T10:00:00Z",
    "profile": {
      "avatar_url": "https://api.manygym.com/media/avatars/alex.webp",
      "cover_photo_url": "https://api.manygym.com/media/users/covers/alex-cover.webp",
      "address": "123 Market Street",
      "current_address": "123 Market Street",
      "home_town": "Austin",
      "city": "San Francisco",
      "country": "United States",
      "date_of_birth": "1994-06-15",
      "sex": "male",
      "gender": "male",
      "nationality": "American",
      "hobbies": ["Weightlifting", "Running"],
      "about_you": "Strength coach and athlete.",
      "favourite_quote": "Consistency over intensity.",
      "is_private": false,
      "created_at": "2026-11-01T12:00:00Z",
      "updated_at": "2026-11-29T10:00:00Z"
    }
  },
  "current_context": {
    "type": "personal",
    "gym_id": null,
    "gym_name": null,
    "profile_picture_url": null,
    "scopes": []
  },
  "accessible_gyms": [
    {
      "gym_id": "31d57929-e58f-49b0-9bf7-fa5d07c08285",
      "name": "Apex Fitness Club",
      "role": "Owner",
      "is_owner": true,
      "primary_type": "general_fitness_gym",
      "profile_picture_url": "https://api.manygym.com/media/gyms/profiles/apex.webp"
    }
  ]
}
```

---

### 2.2. Update Current User Profile

- **Endpoints:** `PATCH /api/v1/users/me/` (alias: `PATCH /api/v1/auth/me/`)
- **Allowed Methods:** `GET`, `PATCH` (`POST`, `PUT`, `DELETE` return `405 Method Not Allowed`).

#### Request Payload Fields

| Field | Type | Required | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `first_name` | `string` | No | Strict string, max `100` chars | First name. |
| `last_name` | `string` | No | Strict string, max `100` chars | Last name. |
| `phone` | `string` | No | Strict string, allow blank, max `50` chars | Phone number. |
| `avatar` | `file` | No | Multipart image file, max `10 MB` | Profile picture file (`avatar_file` also accepted). |
| `avatar_url` | `string` | No | Strict string, allow blank, max `1000` chars | Profile picture URL. |
| `profile_picture` | `file` | No | Multipart image file, max `10 MB` | Alias for `avatar`. |
| `profile_picture_url` | `string` | No | Strict string, allow blank, max `1000` chars | Alias for `avatar_url`. |
| `cover_photo` | `file` | No | Multipart image file, max `10 MB` | Cover photo file (`cover_photo_file` also accepted). |
| `cover_photo_url` | `string` | No | Strict string, allow blank, max `1000` chars | Cover photo URL. |
| `address` | `string` | No | Strict string, allow blank, max `500` chars | Street address. |
| `city` | `string` | No | Strict string, allow blank, max `100` chars | City. |
| `country` | `string` | No | Strict string, allow blank, max `100` chars | Country. |
| `date_of_birth` | `string (date) \| null` | No | `YYYY-MM-DD` | Date of birth. |
| `sex` | `string` | No | Strict string, allow blank, max `20` chars | Sex label. |
| `nationality` | `string` | No | Strict string, allow blank, max `100` chars | Nationality. |
| `is_private` | `boolean` | No | Boolean | Private profile toggle. |

#### Request Payload (JSON)

```json
{
  "first_name": "Alexandra",
  "phone": "+14155559988",
  "city": "San Francisco",
  "country": "United States",
  "avatar_url": "https://cdn.manygym.com/avatars/alex.webp",
  "cover_photo_url": "https://cdn.manygym.com/users/covers/alex-cover.webp",
  "is_private": false
}
```

#### Response Payload (200 OK)

```json
{
  "message": "Profile updated successfully.",
  "user": {
    "id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
    "email": "alex.morgan@manygym.com",
    "secondary_email": null,
    "first_name": "Alexandra",
    "last_name": "Morgan",
    "phone": "+14155559988",
    "status": "active",
    "is_verified": true,
    "created_at": "2026-11-01T12:00:00Z",
    "updated_at": "2026-11-29T10:05:00Z",
    "profile": {
      "avatar_url": "https://cdn.manygym.com/avatars/alex.webp",
      "cover_photo_url": "https://cdn.manygym.com/users/covers/alex-cover.webp",
      "address": "123 Market Street",
      "current_address": "123 Market Street",
      "home_town": "Austin",
      "city": "San Francisco",
      "country": "United States",
      "date_of_birth": "1994-06-15",
      "sex": "male",
      "gender": "male",
      "nationality": "American",
      "hobbies": ["Weightlifting", "Running"],
      "about_you": "Strength coach and athlete.",
      "favourite_quote": "Consistency over intensity.",
      "is_private": false,
      "created_at": "2026-11-01T12:00:00Z",
      "updated_at": "2026-11-29T10:05:00Z"
    }
  }
}
```

---

## 3. Dedicated Profile Picture & Cover Photo Endpoints

### 3.1. Get Current User Profile Picture & Cover Photo

- **Endpoints:** `GET /api/v1/users/profile/media/` (aliases: `GET /api/v1/users/me/media/`, `GET /api/v1/auth/profile/media/`, `GET /api/v1/auth/me/media/`)

#### Response Payload Fields

| Field | Type | Description |
| :--- | :--- | :--- |
| `user_id` | `string (uuid)` | User account UUID. |
| `avatar_url` | `string (uri) \| null` | Absolute URL to profile picture. |
| `profile_picture_url` | `string (uri) \| null` | Alias for `avatar_url`. |
| `cover_photo_url` | `string (uri) \| null` | Absolute URL to cover photo. |

#### Response Payload (200 OK)

```json
{
  "user_id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
  "avatar_url": "https://api.manygym.com/media/avatars/alex.webp",
  "profile_picture_url": "https://api.manygym.com/media/avatars/alex.webp",
  "cover_photo_url": "https://api.manygym.com/media/users/covers/alex-cover.webp"
}
```

---

### 3.2. Upload or Update Profile Picture & Cover Photo

- **Endpoints:**
  - `POST /api/v1/users/profile/media/` (aliases: `/api/v1/users/me/media/`, `/api/v1/auth/profile/media/`, `/api/v1/auth/me/media/`)
  - `PATCH /api/v1/users/profile/media/` (same aliases)
- **Rule:** At least one of `avatar`, `avatar_url`, `profile_picture`, `profile_picture_url`, `cover_photo`, or `cover_photo_url` must be provided.

#### Request Payload Fields

| Field | Type | Required | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `avatar` | `file` | Conditional | Multipart image file, max `10 MB` | Profile picture file (`avatar_file` also accepted). |
| `avatar_url` | `string` | Conditional | Strict string, allow blank, max `1000` chars | External or existing profile picture URL. |
| `profile_picture` | `file` | Conditional | Multipart image file, max `10 MB` | Alias for `avatar`. |
| `profile_picture_url` | `string` | Conditional | Strict string, allow blank, max `1000` chars | Alias for `avatar_url`. |
| `cover_photo` | `file` | Conditional | Multipart image file, max `10 MB` | Cover photo file (`cover_photo_file` also accepted). |
| `cover_photo_url` | `string` | Conditional | Strict string, allow blank, max `1000` chars | External or existing cover photo URL. |

#### Request Payload (JSON)

```json
{
  "profile_picture_url": "https://cdn.manygym.com/avatars/alex.webp",
  "cover_photo_url": "https://cdn.manygym.com/users/covers/alex-cover.webp"
}
```

#### Response Payload (200 OK)

| Field | Type | Description |
| :--- | :--- | :--- |
| `message` | `string` | Operation status message. |
| `user_id` | `string (uuid)` | User account UUID. |
| `avatar_url` | `string (uri) \| null` | Absolute URL to updated profile picture. |
| `profile_picture_url` | `string (uri) \| null` | Alias for `avatar_url`. |
| `cover_photo_url` | `string (uri) \| null` | Absolute URL to updated cover photo. |

```json
{
  "message": "Profile media updated successfully.",
  "user_id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
  "avatar_url": "https://api.manygym.com/media/avatars/alex.webp",
  "profile_picture_url": "https://api.manygym.com/media/avatars/alex.webp",
  "cover_photo_url": "https://api.manygym.com/media/users/covers/alex-cover.webp"
}
```

---

### 3.3. Delete Profile Picture or Cover Photo

- **Endpoints:** `DELETE /api/v1/users/profile/media/` (aliases: `DELETE /api/v1/users/me/media/`, `DELETE /api/v1/auth/profile/media/`, `DELETE /api/v1/auth/me/media/`)

#### Query Parameters

| Parameter | Type | Required | Allowed Values | Default | Description |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `type` | `string` | No | `"avatar"`, `"profile_picture"`, `"cover_photo"`, `"all"` | `"all"` | Selects which media field(s) to clear (`null`). |

#### Response Payload (200 OK)

```json
{
  "message": "Profile media deleted successfully.",
  "user_id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
  "avatar_url": "https://api.manygym.com/media/avatars/alex.webp",
  "profile_picture_url": "https://api.manygym.com/media/avatars/alex.webp",
  "cover_photo_url": null
}
```

---

### 3.4. Get Public User Profile Picture & Cover Photo

- **Endpoints:** `GET /api/v1/users/{user_id}/profile/media/` (aliases: `GET /api/v1/users/{user_id}/media/`, `GET /api/v1/auth/{user_id}/profile/media/`, `GET /api/v1/auth/{user_id}/media/`)
- **Path Parameters:**
  - `user_id` (`string (uuid)`, required): Target user UUID.
- **Privacy Enforcement:** Soft-deleted (`404`), deactivated for non-owner (`400`), blocked by target user (`403`), private account for non-followers (`403`).

#### Response Payload (200 OK)

```json
{
  "user_id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
  "avatar_url": "https://api.manygym.com/media/avatars/alex.webp",
  "profile_picture_url": "https://api.manygym.com/media/avatars/alex.webp",
  "cover_photo_url": "https://api.manygym.com/media/users/covers/alex-cover.webp"
}
```

---

## 4. Public Profile About Endpoints

### 4.1. Get Current User About Profile

- **Endpoints:** `GET /api/v1/users/profile/about/` (aliases: `GET /api/v1/users/me/about/`, `GET /api/v1/auth/profile/about/`, `GET /api/v1/auth/me/about/`)

### 4.2. Get Target User Public About Profile

- **Endpoints:** `GET /api/v1/users/{user_id}/profile/about/` (aliases: `GET /api/v1/users/{user_id}/about/`, `GET /api/v1/auth/{user_id}/profile/about/`, `GET /api/v1/auth/{user_id}/about/`)
- **Path Parameters:**
  - `user_id` (`string (uuid)`, required): Target user UUID.
- **Privacy Enforcement:** Soft-deleted (`404`), deactivated for non-owner (`400`), blocked by target user (`403`), private account for non-followers (`403`).

#### Response Payload Fields (4.1 & 4.2 — 200 OK)

| Field | Type | Description |
| :--- | :--- | :--- |
| `user_id` | `string (uuid)` | User account UUID. |
| `first_name` | `string` | First name. |
| `last_name` | `string` | Last name. |
| `avatar_url` | `string (uri) \| null` | Absolute URL to profile picture. |
| `cover_photo_url` | `string (uri) \| null` | Absolute URL to cover photo. |
| `is_private` | `boolean` | Private account flag. |
| `personal_details` | `object` | Personal details section. |
| `personal_details.current_address` | `string \| null` | Current address. |
| `personal_details.home_town` | `string \| null` | Home town. |
| `personal_details.date_of_birth` | `string (date) \| null` | Date of birth (`YYYY-MM-DD`). |
| `personal_details.gender` | `string \| null` | `"male"`, `"female"`, `"other"`, or `"prefer_not_to_say"`. |
| `education_list` | `array<object>` | Education entries. |
| `education_list[].id` | `string (uuid)` | Education record UUID. |
| `education_list[].university_name` | `string` | Institution name. |
| `education_list[].from_year` | `string (date)` | Start date (`YYYY-MM-DD`). |
| `education_list[].till_year` | `string (date) \| null` | End date (`YYYY-MM-DD`) or `null`. |
| `education_list[].subject` | `string` | Field of study. |
| `education_list[].graduated` | `boolean` | Graduation status. |
| `education_list[].created_at` | `string (datetime)` | Creation timestamp. |
| `education_list[].updated_at` | `string (datetime)` | Update timestamp. |
| `hobbies` | `array<string>` | Hobby list. |
| `contact_info` | `object` | Contact information section. |
| `contact_info.social_links` | `array<object>` | Social link entries. |
| `contact_info.social_links[].id` | `string (uuid)` | Social link UUID. |
| `contact_info.social_links[].platform` | `string` | `"facebook"`, `"instagram"`, `"twitter_x"`, `"linkedin"`, `"youtube"`, `"tiktok"`, `"github"`, `"website"`, `"other"`. |
| `contact_info.social_links[].link` | `string` | URL string. |
| `contact_info.social_links[].created_at` | `string (datetime)` | Creation timestamp. |
| `contact_info.social_links[].updated_at` | `string (datetime)` | Update timestamp. |
| `contact_info.phone_number` | `string \| null` | Phone number. |
| `contact_info.email` | `string` | Registered email (read-only). |
| `details_about_you` | `object` | Bio and quote section. |
| `details_about_you.about_you` | `string \| null` | Short bio (max `320` chars). |
| `details_about_you.favourite_quote` | `string \| null` | Favourite quote (max `160` chars). |

#### Response Payload (200 OK)

```json
{
  "user_id": "b3e0c0fa-2384-48f8-b3d5-e357e62a0a20",
  "first_name": "Alex",
  "last_name": "Morgan",
  "avatar_url": "https://api.manygym.com/media/avatars/alex.webp",
  "cover_photo_url": "https://api.manygym.com/media/users/covers/alex-cover.webp",
  "is_private": false,
  "personal_details": {
    "current_address": "123 Market Street, Apt 4B",
    "home_town": "San Francisco",
    "date_of_birth": "1994-06-15",
    "gender": "male"
  },
  "education_list": [
    {
      "id": "18c2f1ab-2233-4455-6677-8899aabbccdd",
      "university_name": "Stanford University",
      "from_year": "2012-09-01",
      "till_year": "2016-06-15",
      "subject": "Kinesiology and Sports Science",
      "graduated": true,
      "created_at": "2026-11-01T12:00:00Z",
      "updated_at": "2026-11-01T12:00:00Z"
    }
  ],
  "hobbies": [
    "Weightlifting",
    "Trail Running"
  ],
  "contact_info": {
    "social_links": [
      {
        "id": "29d4e2bc-3344-5566-7788-99aabbccddee",
        "platform": "instagram",
        "link": "https://instagram.com/alex_fitness",
        "created_at": "2026-11-01T12:00:00Z",
        "updated_at": "2026-11-01T12:00:00Z"
      }
    ],
    "phone_number": "+14155552671",
    "email": "alex.morgan@manygym.com"
  },
  "details_about_you": {
    "about_you": "Dedicated strength athlete and fitness coach.",
    "favourite_quote": "Discipline is choosing between what you want now and what you want most."
  }
}
```

---

### 4.3. Update Current User About Profile

- **Endpoints:** `PATCH /api/v1/users/profile/about/` and `PUT /api/v1/users/profile/about/` (aliases: `/api/v1/users/me/about/`, `/api/v1/auth/profile/about/`, `/api/v1/auth/me/about/`)
- **Allowed Methods:** `GET`, `PATCH`, `PUT` (`POST`, `DELETE` return `405 Method Not Allowed`).

#### Request Payload Fields

| Field | Type | Required | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `personal_details` | `object` | No | Nested object | Contains `current_address`, `home_town`, `date_of_birth`, `gender`. |
| `personal_details.current_address` | `string \| null` | No | Strict string, max `500` chars | Current address. |
| `personal_details.home_town` | `string \| null` | No | Strict string, max `255` chars | Home town. |
| `personal_details.date_of_birth` | `string (date) \| null` | No | `YYYY-MM-DD` | Date of birth. |
| `personal_details.gender` | `string \| null` | No | `"male"`, `"female"`, `"other"`, `"prefer_not_to_say"` | Gender choice. |
| `education_list` | `array<object>` | No | Max `50` items | Replaces full education list. |
| `education_list[].id` | `string (uuid) \| null` | No | UUID | Optional existing item ID. |
| `education_list[].university_name` | `string` | Yes | Strict string, max `255` chars | University/school name. |
| `education_list[].from_year` | `string (date)` | Yes | `YYYY-MM-DD` or 4-digit year (`YYYY`) | Start date. |
| `education_list[].till_year` | `string (date) \| null` | No | `YYYY-MM-DD` or `YYYY`, `>= from_year` | End date. |
| `education_list[].subject` | `string` | Yes | Strict string, max `255` chars | Subject/degree. |
| `education_list[].graduated` | `boolean` | No | Strict boolean, default `false` | Graduation flag. |
| `hobbies` | `array<string>` | No | Max `100` items, each max `100` chars | List of hobbies. |
| `contact_info` | `object` | No | Nested object | Contains `phone_number` and `social_links`. |
| `contact_info.phone_number` | `string \| null` | No | Strict string, max `50` chars | Phone number. |
| `contact_info.social_links` | `array<object>` | No | Max `50` items | Replaces full social links list. |
| `contact_info.social_links[].id` | `string (uuid) \| null` | No | UUID | Optional existing link ID. |
| `contact_info.social_links[].platform` | `string` | Yes | `"facebook"`, `"instagram"`, `"twitter_x"`, `"linkedin"`, `"youtube"`, `"tiktok"`, `"github"`, `"website"`, `"other"` | Platform identifier. |
| `contact_info.social_links[].link` | `string` | Yes | Strict string, max `1000` chars | Profile link URL. |
| `details_about_you` | `object` | No | Nested object | Contains `about_you` and `favourite_quote`. |
| `details_about_you.about_you` | `string \| null` | No | Strict string, max `320` chars | Bio text. |
| `details_about_you.favourite_quote` | `string \| null` | No | Strict string, max `160` chars | Favourite quote. |
| `current_address` | `string` | No | Strict string, max `500` chars | Flat alias for `personal_details.current_address`. |
| `home_town` | `string` | No | Strict string, max `255` chars | Flat alias for `personal_details.home_town`. |
| `date_of_birth` | `string (date) \| null` | No | `YYYY-MM-DD` | Flat alias for `personal_details.date_of_birth`. |
| `gender` | `string \| null` | No | Same enum as `personal_details.gender` | Flat alias for `personal_details.gender`. |
| `phone_number` | `string` | No | Strict string, max `50` chars | Flat alias for `contact_info.phone_number`. |
| `social_links` | `array<object>` | No | Max `50` items | Flat alias for `contact_info.social_links`. |
| `about_you` | `string` | No | Strict string, max `320` chars | Flat alias for `details_about_you.about_you`. |
| `favourite_quote` | `string` | No | Strict string, max `160` chars | Flat alias for `details_about_you.favourite_quote`. |
| `avatar` | `file` | No | Multipart image file, max `10 MB` | Profile picture file (`avatar_file` also accepted). |
| `avatar_url` | `string` | No | Strict string, max `1000` chars | Profile picture URL. |
| `profile_picture` | `file` | No | Multipart image file, max `10 MB` | Alias for `avatar`. |
| `profile_picture_url` | `string` | No | Strict string, max `1000` chars | Alias for `avatar_url`. |
| `cover_photo` | `file` | No | Multipart image file, max `10 MB` | Cover photo file (`cover_photo_file` also accepted). |
| `cover_photo_url` | `string` | No | Strict string, max `1000` chars | Cover photo URL. |

#### Request Payload (JSON)

```json
{
  "avatar_url": "https://cdn.manygym.com/avatars/alex.webp",
  "cover_photo_url": "https://cdn.manygym.com/users/covers/alex-cover.webp",
  "personal_details": {
    "current_address": "450 Broadway, Apt 12",
    "home_town": "Austin, Texas",
    "date_of_birth": "1993-08-20",
    "gender": "male"
  },
  "education_list": [
    {
      "university_name": "University of Texas at Austin",
      "from_year": "2011-09-01",
      "till_year": "2015-05-20",
      "subject": "Exercise Physiology",
      "graduated": true
    }
  ],
  "hobbies": ["Powerlifting", "Hiking"],
  "contact_info": {
    "phone_number": "+15125550198",
    "social_links": [
      {
        "platform": "instagram",
        "link": "https://instagram.com/alex_lifts"
      }
    ]
  },
  "details_about_you": {
    "about_you": "Competitive powerlifter and strength conditioning coach.",
    "favourite_quote": "Consistency over intensity."
  }
}
```

#### Response Payload (200 OK)

Returns the full `UserAboutResponseSerializer` JSON object shown in Section 4.1 / 4.2.

---

## 5. Individual Education & Social Link Endpoints

### 5.1. List / Create Education Records

- **List:** `GET /api/v1/users/profile/about/educations/` (alias: `/api/v1/auth/profile/about/educations/`)
- **Create:** `POST /api/v1/users/profile/about/educations/` (returns `201 Created`)

#### Request Payload (POST — JSON)

```json
{
  "university_name": "Stanford University",
  "from_year": "2012-09-01",
  "till_year": "2016-06-15",
  "subject": "Kinesiology",
  "graduated": true
}
```

#### Response Payload (201 Created)

```json
{
  "id": "18c2f1ab-2233-4455-6677-8899aabbccdd",
  "university_name": "Stanford University",
  "from_year": "2012-09-01",
  "till_year": "2016-06-15",
  "subject": "Kinesiology",
  "graduated": true,
  "created_at": "2026-11-29T10:00:00Z",
  "updated_at": "2026-11-29T10:00:00Z"
}
```

---

### 5.2. Update / Delete Education Record

- **Update:** `PATCH /api/v1/users/profile/about/educations/{education_id}/` (accepts any subset of `university_name`, `from_year`, `till_year`, `subject`, `graduated`; returns `200 OK` with updated education object)
- **Delete:** `DELETE /api/v1/users/profile/about/educations/{education_id}/`

#### Delete Response Payload (200 OK)

```json
{
  "message": "Education record deleted successfully."
}
```

---

### 5.3. List / Create Social Links

- **List:** `GET /api/v1/users/profile/about/social-links/` (alias: `/api/v1/auth/profile/about/social-links/`)
- **Create:** `POST /api/v1/users/profile/about/social-links/` (returns `201 Created`)

#### Request Payload (POST — JSON)

```json
{
  "platform": "instagram",
  "link": "https://instagram.com/alex_fitness"
}
```

#### Response Payload (201 Created)

```json
{
  "id": "29d4e2bc-3344-5566-7788-99aabbccddee",
  "platform": "instagram",
  "link": "https://instagram.com/alex_fitness",
  "created_at": "2026-11-29T10:00:00Z",
  "updated_at": "2026-11-29T10:00:00Z"
}
```

---

### 5.4. Update / Delete Social Link

- **Update:** `PATCH /api/v1/users/profile/about/social-links/{link_id}/` (accepts `platform`, `link`; returns `200 OK` with updated social link object)
- **Delete:** `DELETE /api/v1/users/profile/about/social-links/{link_id}/`

#### Delete Response Payload (200 OK)

```json
{
  "message": "Social link deleted successfully."
}
```
