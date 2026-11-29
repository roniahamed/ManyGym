# Diet Plans API & Frontend Integration Documentation

## 1. General Configuration

- **Base URL:** `/api/v1/`
- **Authentication:** Bearer JWT (`Authorization: Bearer <access_token>`)
- **Content-Type:** `application/json`
- **Accept:** `application/json`
- **Optional Gym Context Header:** `X-Gym-Context: <gym_uuid>`

### Gym Context Resolution (Gym-Scoped Endpoints)
For `/api/v1/diet-plans/...` and `/api/v1/members/{member_id}/diet-plans/...`, `gym_id` is resolved in the following order:
1. Query parameter `?gym_id=<gym_uuid>`
2. Active JWT `gym_id` claim (or `X-Gym-Context` header)
3. Request JSON body `gym_id`

For non-owner/non-superuser staff, the JWT `gym_id` must match the target `gym_id`.

### RBAC Permission Scopes
| Operation | Required Scope (or Gym Owner / Superuser) |
| :--- | :--- |
| List / View Diet Plans | `routines:read`, `trainers:read`, or `routines:manage` |
| Create / Update / Publish / Delete Diet Plans | `routines:manage` |
| List / View Member Diet Plan Assignments | `routines:read`, `members:read`, or `routines:manage` |
| Assign / End Member Diet Plan Assignments | `routines:assign` or `routines:manage` |
| View Own Assigned Diet Plans (`/api/v1/me/diet-plans/`) | Authenticated User (`IsAuthenticated`) |

---

## 2. Core Business Rules

- **Draft vs Published Lifecycle:** New diet plans are created as drafts (`published_at: null`, `is_published: false`) unless `"publish": true` is provided on creation.
- **Published Plan Immutability (Copy-on-Revise):**
  - Editing (`PUT` / `PATCH`) a **draft** plan updates it in place (same `id`).
  - Editing (`PUT` / `PATCH`) a **published** plan leaves the original plan and all member assignments untouched, and creates a **new draft copy** (`id` changes, `source_plan_id` references the original plan, `published_at: null`, `is_published: false`).
- **Deletion Protection:** A diet plan with any active or historical member assignment cannot be deleted (`409 Conflict`).
- **One Row Per Weekday:** Each plan allows at most one entry per `day_of_week` (`1` = Monday through `7` = Sunday).
- **Same-Gym Enforcement:** `gym_membership_id` (`Member`) and `diet_plan_id` must belong to the same gym (`400 Bad Request` on mismatch).
- **Published Required for Assignment:** Only published diet plans can be assigned to members (`400 Bad Request` for drafts).
- **Single Active Plan Per Gym Membership:** Assigning a replacement plan automatically ends the current assignment (`ended_at` is set and `ends_on` is capped before the replacement's `starts_on`). Overlapping future scheduled assignments return `409 Conflict`. Users belonging to multiple gyms have separate `gym_membership_id` records and independent diet plans per gym.

---

## 3. Global Error Format & Status Codes

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed for domain requirements.",
  "details": {}
}
```

| Status Code | Error Code | Description |
| :--- | :--- | :--- |
| `400 Bad Request` | `VALIDATION_ERROR` | Invalid field type, blank required string, duplicate/out-of-range `day_of_week`, invalid time/date range, draft plan assignment, or cross-gym `diet_plan_id`. |
| `401 Unauthorized` | `AUTHENTICATION_REQUIRED` | Missing, expired, or invalid Bearer token. |
| `403 Forbidden` | `PERMISSION_DENIED` | Missing required RBAC scope or mismatched gym JWT context. |
| `404 Not Found` | `RESOURCE_NOT_FOUND` / `NOT_FOUND` | Gym, diet plan, member, or assignment not found in the target scope. |
| `405 Method Not Allowed` | `METHOD_NOT_ALLOWED` | HTTP method not supported on the endpoint. |
| `409 Conflict` | `RESOURCE_CONFLICT` | Double publish, deleting an assigned plan, overlapping future assignment, or ending an already ended assignment. |

---

## 4. Field Reference & Data Shapes

### 4.1. Weekday Enum (`day_of_week` / `day_name`)
| `day_of_week` | `day_name` |
| :--- | :--- |
| `1` | `"Monday"` |
| `2` | `"Tuesday"` |
| `3` | `"Wednesday"` |
| `4` | `"Thursday"` |
| `5` | `"Friday"` |
| `6` | `"Saturday"` |
| `7` | `"Sunday"` |

### 4.2. `DietPlanList` Object (Summary)
| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID string | No | Diet plan ID |
| `gym_id` | UUID string | No | Owning gym ID |
| `created_by_user_id` | UUID string | Yes | Creator user ID |
| `created_by_user_name` | string | Yes | Creator full name or email |
| `source_plan_id` | UUID string | Yes | Original published plan ID if created via revision |
| `name` | string | No | Plan name (max 255 chars) |
| `description` | string | Yes | Optional plan description |
| `is_published` | boolean | No | `true` when `published_at` is non-null |
| `published_at` | ISO 8601 datetime | Yes | Publication timestamp |
| `days_count` | integer | No | Number of configured days (`0`–`7`) |
| `meals_count` | integer | No | Total meals across all days |
| `active_assignments_count` | integer | No | Count of assignments where `ended_at` is `null` |
| `created_at` | ISO 8601 datetime | No | Creation timestamp |
| `updated_at` | ISO 8601 datetime | No | Last update timestamp |

### 4.3. `DietPlanDetail` Object
Includes all fields from `DietPlanList`, plus:
| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `days` | array of `DietPlanDay` | No | Ordered by `day_of_week` ascending (`1`–`7`) |

### 4.4. `DietPlanDay` Object
| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID string | No | Diet plan day ID |
| `day_of_week` | integer | No | `1`–`7` (`1` = Monday, `7` = Sunday) |
| `day_name` | string | No | Weekday name (`"Monday"`–`"Sunday"`) |
| `meals_count` | integer | No | Number of meals in this day |
| `total_calories_kcal` | decimal string | Yes | Sum of non-null `calories_kcal` across day items (`"0.00"`), or `null` if none set |
| `total_protein_g` | decimal string | Yes | Sum of non-null `protein_g` across day items (`"0.00"`), or `null` if none set |
| `total_carbs_g` | decimal string | Yes | Sum of non-null `carbs_g` across day items (`"0.00"`), or `null` if none set |
| `total_fat_g` | decimal string | Yes | Sum of non-null `fat_g` across day items (`"0.00"`), or `null` if none set |
| `meals` | array of `DietPlanMeal` | No | Ordered by `sort_order`, `suggested_time`, `id` |

### 4.5. `DietPlanMeal` Object
| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID string | No | Meal ID |
| `name` | string | No | Meal name (e.g., `"Breakfast"`, `"Post-Workout Snack"`) |
| `suggested_time` | string (`HH:MM:SS`) | Yes | Optional suggested meal time |
| `sort_order` | integer | No | Display order within the day |
| `notes` | string | Yes | Optional meal instructions/notes |
| `items` | array of `DietPlanMealItem` | No | Ordered by `sort_order`, `id` |

### 4.6. `DietPlanMealItem` Object
| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID string | No | Meal item ID |
| `food_name` | string | No | Food name (max 255 chars) |
| `serving_quantity` | decimal string | No | Portion quantity (`> 0`, 2 decimal places) |
| `serving_unit` | string | No | Portion unit (max 50 chars, e.g., `"g"`, `"pieces"`) |
| `calories_kcal` | decimal string | Yes | Optional calories for the listed portion (`>= 0`) |
| `protein_g` | decimal string | Yes | Optional protein in grams (`>= 0`) |
| `carbs_g` | decimal string | Yes | Optional carbs in grams (`>= 0`) |
| `fat_g` | decimal string | Yes | Optional fat in grams (`>= 0`) |
| `sort_order` | integer | No | Display order within the meal |
| `notes` | string | Yes | Optional food item notes |

### 4.7. `MemberDietPlanAssignmentDetail` Object
| Field | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID string | No | Assignment ID |
| `gym_id` | UUID string | No | Gym ID |
| `gym_name` | string | No | Gym name |
| `gym_membership_id` | UUID string | No | Member record ID (`members.Member`) |
| `member_name` | string | No | Member full name |
| `diet_plan_id` | UUID string | No | Assigned `DietPlan` ID |
| `diet_plan_name` | string | No | Assigned `DietPlan` name |
| `diet_plan_description` | string | Yes | Assigned `DietPlan` description |
| `diet_plan_published_at` | ISO 8601 datetime | Yes | Assigned `DietPlan` publication timestamp |
| `assigned_by_user_id` | UUID string | Yes | Assigning user ID |
| `assigned_by_user_name` | string | Yes | Assigning user full name or email |
| `starts_on` | string (`YYYY-MM-DD`) | No | Assignment effective start date |
| `ends_on` | string (`YYYY-MM-DD`) | Yes | Optional planned end date (`null` = ongoing) |
| `ended_at` | ISO 8601 datetime | Yes | Timestamp recorded on early stop or replacement |
| `is_active` | boolean | No | `true` if `ended_at` is `null`, `starts_on <= today`, and (`ends_on` is `null` or `ends_on >= today`) |
| `notes` | string | Yes | Optional assignment notes |
| `created_at` | ISO 8601 datetime | No | Assignment creation timestamp |
| `days` | array of `DietPlanDay` | No | Structured weekly schedule of the assigned plan |

---

## 5. Gym Diet Plans Endpoints

### 5.1. List Diet Plans
- **Method & URL:** `GET /api/v1/diet-plans/`
- **Query Parameters:**
  - `gym_id` (UUID string, optional if in JWT or `X-Gym-Context`)
  - `status` (string, optional: `"draft"`, `"published"`, `"all"`)
  - `search` (string, optional: matches `name` or `description`)
  - `page` (integer, optional)
  - `page_size` (integer, optional: default `20`, max `100`)

#### Response `200 OK` (Paginated)
```json
{
  "count": 1,
  "total_pages": 1,
  "current_page": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "a7f2b3c4-1111-4222-8333-444455556666",
      "gym_id": "11111111-2222-3333-4444-555566667777",
      "created_by_user_id": "99999999-8888-7777-6666-555544443333",
      "created_by_user_name": "Coach John",
      "source_plan_id": null,
      "name": "High-Protein Weekly Plan",
      "description": "Balanced lean-bulk macro schedule.",
      "is_published": true,
      "published_at": "2026-11-29T09:00:00Z",
      "days_count": 2,
      "meals_count": 3,
      "active_assignments_count": 4,
      "created_at": "2026-11-29T08:30:00Z",
      "updated_at": "2026-11-29T09:00:00Z"
    }
  ]
}
```

---

### 5.2. Create Diet Plan
- **Method & URL:** `POST /api/v1/diet-plans/`
- **Query Parameters:** `gym_id` (optional if in JWT, header, or body)
- **Request Fields:**
  - `name` (string, required, max 255, non-blank)
  - `description` (string, optional, nullable)
  - `publish` (boolean, optional, default `false`)
  - `days` (array of `DayInput`, optional, default `[]`)
  - `gym_id` (UUID string, optional body fallback)

#### Request Payload
```json
{
  "name": "High-Protein Weekly Plan",
  "description": "Balanced lean-bulk macro schedule.",
  "publish": false,
  "days": [
    {
      "day_of_week": 1,
      "meals": [
        {
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": "Drink 500 ml water before meal.",
          "items": [
            {
              "food_name": "Boiled Eggs",
              "serving_quantity": "2.00",
              "serving_unit": "pieces",
              "calories_kcal": "155.00",
              "protein_g": "13.00",
              "carbs_g": "1.10",
              "fat_g": "11.00",
              "sort_order": 0,
              "notes": "Whole eggs"
            },
            {
              "food_name": "Cooked Rice",
              "serving_quantity": "150.00",
              "serving_unit": "g",
              "calories_kcal": null,
              "protein_g": null,
              "carbs_g": null,
              "fat_g": null,
              "sort_order": 1,
              "notes": null
            }
          ]
        }
      ]
    }
  ]
}
```

#### Response `201 Created`
```json
{
  "id": "a7f2b3c4-1111-4222-8333-444455556666",
  "gym_id": "11111111-2222-3333-4444-555566667777",
  "created_by_user_id": "99999999-8888-7777-6666-555544443333",
  "created_by_user_name": "Coach John",
  "source_plan_id": null,
  "name": "High-Protein Weekly Plan",
  "description": "Balanced lean-bulk macro schedule.",
  "is_published": false,
  "published_at": null,
  "days_count": 1,
  "meals_count": 1,
  "active_assignments_count": 0,
  "created_at": "2026-11-29T08:30:00Z",
  "updated_at": "2026-11-29T08:30:00Z",
  "days": [
    {
      "id": "b1111111-2222-3333-4444-555566667777",
      "day_of_week": 1,
      "day_name": "Monday",
      "meals_count": 1,
      "total_calories_kcal": "155.00",
      "total_protein_g": "13.00",
      "total_carbs_g": "1.10",
      "total_fat_g": "11.00",
      "meals": [
        {
          "id": "c2222222-3333-4444-5555-666677778888",
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": "Drink 500 ml water before meal.",
          "items": [
            {
              "id": "d3333333-4444-5555-6666-777788889999",
              "food_name": "Boiled Eggs",
              "serving_quantity": "2.00",
              "serving_unit": "pieces",
              "calories_kcal": "155.00",
              "protein_g": "13.00",
              "carbs_g": "1.10",
              "fat_g": "11.00",
              "sort_order": 0,
              "notes": "Whole eggs"
            },
            {
              "id": "e4444444-5555-6666-7777-888899990000",
              "food_name": "Cooked Rice",
              "serving_quantity": "150.00",
              "serving_unit": "g",
              "calories_kcal": null,
              "protein_g": null,
              "carbs_g": null,
              "fat_g": null,
              "sort_order": 1,
              "notes": null
            }
          ]
        }
      ]
    }
  ]
}
```

---

### 5.3. Get Diet Plan Detail
- **Method & URL:** `GET /api/v1/diet-plans/{plan_id}/`
- **Path Parameters:** `plan_id` (UUID string, required)
- **Query Parameters:** `gym_id` (optional if in JWT or header)

#### Response `200 OK`
Returns the `DietPlanDetail` JSON structure shown in `5.2`.

---

### 5.4. Update / Revise Diet Plan
- **Method & URL:**
  - `PUT /api/v1/diet-plans/{plan_id}/` (Full update)
  - `PATCH /api/v1/diet-plans/{plan_id}/` (Partial update)
- **Path Parameters:** `plan_id` (UUID string, required)
- **Query Parameters:** `gym_id` (optional if in JWT, header, or body)
- **Request Fields:**
  - `name` (string, optional on `PATCH`, max 255, non-blank)
  - `description` (string, optional, nullable)
  - `days` (array of `DayInput`, optional; replaces existing days when provided)
  - `gym_id` (UUID string, optional body fallback)

#### Request Payload
```json
{
  "name": "High-Protein Weekly Plan v2",
  "description": "Updated carbs on Monday.",
  "days": [
    {
      "day_of_week": 1,
      "meals": [
        {
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": null,
          "items": [
            {
              "food_name": "Boiled Eggs",
              "serving_quantity": "4.00",
              "serving_unit": "pieces",
              "calories_kcal": "310.00",
              "protein_g": "26.00",
              "carbs_g": "2.20",
              "fat_g": "22.00",
              "sort_order": 0,
              "notes": null
            }
          ]
        }
      ]
    }
  ]
}
```

#### Response `200 OK` (When Original Plan Was Published — New Draft Copy Created)
```json
{
  "id": "f5555555-6666-7777-8888-999900001111",
  "gym_id": "11111111-2222-3333-4444-555566667777",
  "created_by_user_id": "99999999-8888-7777-6666-555544443333",
  "created_by_user_name": "Coach John",
  "source_plan_id": "a7f2b3c4-1111-4222-8333-444455556666",
  "name": "High-Protein Weekly Plan v2",
  "description": "Updated carbs on Monday.",
  "is_published": false,
  "published_at": null,
  "days_count": 1,
  "meals_count": 1,
  "active_assignments_count": 0,
  "created_at": "2026-11-29T09:15:00Z",
  "updated_at": "2026-11-29T09:15:00Z",
  "days": [
    {
      "id": "12121212-3434-5656-7878-909090909090",
      "day_of_week": 1,
      "day_name": "Monday",
      "meals_count": 1,
      "total_calories_kcal": "310.00",
      "total_protein_g": "26.00",
      "total_carbs_g": "2.20",
      "total_fat_g": "22.00",
      "meals": [
        {
          "id": "23232323-4545-6767-8989-010101010101",
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": null,
          "items": [
            {
              "id": "34343434-5656-7878-9090-121212121212",
              "food_name": "Boiled Eggs",
              "serving_quantity": "4.00",
              "serving_unit": "pieces",
              "calories_kcal": "310.00",
              "protein_g": "26.00",
              "carbs_g": "2.20",
              "fat_g": "22.00",
              "sort_order": 0,
              "notes": null
            }
          ]
        }
      ]
    }
  ]
}
```
Note: If the target plan was still a draft (`is_published: false`), `id` remains the same and `source_plan_id` remains unchanged.

---

### 5.5. Publish Diet Plan
- **Method & URL:** `POST /api/v1/diet-plans/{plan_id}/publish/`
- **Path Parameters:** `plan_id` (UUID string, required)
- **Query Parameters:** `gym_id` (optional if in JWT or header)
- **Request Payload:** None (empty body)

#### Response `200 OK`
```json
{
  "id": "f5555555-6666-7777-8888-999900001111",
  "gym_id": "11111111-2222-3333-4444-555566667777",
  "created_by_user_id": "99999999-8888-7777-6666-555544443333",
  "created_by_user_name": "Coach John",
  "source_plan_id": "a7f2b3c4-1111-4222-8333-444455556666",
  "name": "High-Protein Weekly Plan v2",
  "description": "Updated carbs on Monday.",
  "is_published": true,
  "published_at": "2026-11-29T09:20:00Z",
  "days_count": 1,
  "meals_count": 1,
  "active_assignments_count": 0,
  "created_at": "2026-11-29T09:15:00Z",
  "updated_at": "2026-11-29T09:20:00Z",
  "days": [
    {
      "id": "12121212-3434-5656-7878-909090909090",
      "day_of_week": 1,
      "day_name": "Monday",
      "meals_count": 1,
      "total_calories_kcal": "310.00",
      "total_protein_g": "26.00",
      "total_carbs_g": "2.20",
      "total_fat_g": "22.00",
      "meals": [
        {
          "id": "23232323-4545-6767-8989-010101010101",
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": null,
          "items": [
            {
              "id": "34343434-5656-7878-9090-121212121212",
              "food_name": "Boiled Eggs",
              "serving_quantity": "4.00",
              "serving_unit": "pieces",
              "calories_kcal": "310.00",
              "protein_g": "26.00",
              "carbs_g": "2.20",
              "fat_g": "22.00",
              "sort_order": 0,
              "notes": null
            }
          ]
        }
      ]
    }
  ]
}
```

---

### 5.6. Delete Diet Plan
- **Method & URL:** `DELETE /api/v1/diet-plans/{plan_id}/`
- **Path Parameters:** `plan_id` (UUID string, required)
- **Query Parameters:** `gym_id` (optional if in JWT or header)

#### Response `200 OK`
```json
{
  "message": "Diet plan deleted successfully."
}
```

---

## 6. Member Diet Plan Assignment Endpoints (Gym Context)

### 6.1. List Member Diet Plan Assignments
- **Method & URL:** `GET /api/v1/members/{member_id}/diet-plans/`
- **Path Parameters:** `member_id` (UUID string, `gym_membership_id`, required)
- **Query Parameters:**
  - `gym_id` (UUID string, optional if in JWT or header)
  - `active_only` (boolean: `true` / `false` / `1` / `0`, optional, default `false`)

#### Response `200 OK`
```json
[
  {
    "id": "77777777-8888-9999-aaaa-bbbbbbbbbbbb",
    "gym_id": "11111111-2222-3333-4444-555566667777",
    "gym_name": "Iron Pulse Gym",
    "gym_membership_id": "22222222-3333-4444-5555-666666666666",
    "member_name": "Alex Athlete",
    "diet_plan_id": "a7f2b3c4-1111-4222-8333-444455556666",
    "diet_plan_name": "High-Protein Weekly Plan",
    "diet_plan_description": "Balanced lean-bulk macro schedule.",
    "diet_plan_published_at": "2026-11-29T09:00:00Z",
    "assigned_by_user_id": "99999999-8888-7777-6666-555544443333",
    "assigned_by_user_name": "Coach John",
    "starts_on": "2026-11-29",
    "ends_on": null,
    "ended_at": null,
    "is_active": true,
    "notes": "Follow for 8 weeks.",
    "created_at": "2026-11-29T09:05:00Z",
    "days": [
      {
        "id": "b1111111-2222-3333-4444-555566667777",
        "day_of_week": 1,
        "day_name": "Monday",
        "meals_count": 1,
        "total_calories_kcal": "155.00",
        "total_protein_g": "13.00",
        "total_carbs_g": "1.10",
        "total_fat_g": "11.00",
        "meals": [
          {
            "id": "c2222222-3333-4444-5555-666677778888",
            "name": "Breakfast",
            "suggested_time": "08:00:00",
            "sort_order": 0,
            "notes": "Drink 500 ml water before meal.",
            "items": [
              {
                "id": "d3333333-4444-5555-6666-777788889999",
                "food_name": "Boiled Eggs",
                "serving_quantity": "2.00",
                "serving_unit": "pieces",
                "calories_kcal": "155.00",
                "protein_g": "13.00",
                "carbs_g": "1.10",
                "fat_g": "11.00",
                "sort_order": 0,
                "notes": "Whole eggs"
              }
            ]
          }
        ]
      }
    ]
  }
]
```

---

### 6.2. Assign Diet Plan to Member
- **Method & URL:** `POST /api/v1/members/{member_id}/diet-plans/assign/`
- **Path Parameters:** `member_id` (UUID string, `gym_membership_id`, required)
- **Query Parameters:** `gym_id` (optional if in JWT, header, or body)
- **Request Fields:**
  - `diet_plan_id` (UUID string, required; must be published and belong to the same gym)
  - `starts_on` (date string `"YYYY-MM-DD"`, optional; defaults to current date)
  - `ends_on` (date string `"YYYY-MM-DD"`, optional, nullable; omit or `null` for ongoing)
  - `notes` (string, optional, nullable)
  - `gym_id` (UUID string, optional body fallback)

#### Request Payload
```json
{
  "diet_plan_id": "f5555555-6666-7777-8888-999900001111",
  "starts_on": "2026-12-01",
  "ends_on": null,
  "notes": "Switched to revised high-protein plan."
}
```

#### Response `201 Created`
```json
{
  "id": "88888888-9999-aaaa-bbbb-cccccccccccc",
  "gym_id": "11111111-2222-3333-4444-555566667777",
  "gym_name": "Iron Pulse Gym",
  "gym_membership_id": "22222222-3333-4444-5555-666666666666",
  "member_name": "Alex Athlete",
  "diet_plan_id": "f5555555-6666-7777-8888-999900001111",
  "diet_plan_name": "High-Protein Weekly Plan v2",
  "diet_plan_description": "Updated carbs on Monday.",
  "diet_plan_published_at": "2026-11-29T09:20:00Z",
  "assigned_by_user_id": "99999999-8888-7777-6666-555544443333",
  "assigned_by_user_name": "Coach John",
  "starts_on": "2026-12-01",
  "ends_on": null,
  "ended_at": null,
  "is_active": false,
  "notes": "Switched to revised high-protein plan.",
  "created_at": "2026-11-29T09:25:00Z",
  "days": [
    {
      "id": "12121212-3434-5656-7878-909090909090",
      "day_of_week": 1,
      "day_name": "Monday",
      "meals_count": 1,
      "total_calories_kcal": "310.00",
      "total_protein_g": "26.00",
      "total_carbs_g": "2.20",
      "total_fat_g": "22.00",
      "meals": [
        {
          "id": "23232323-4545-6767-8989-010101010101",
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": null,
          "items": [
            {
              "id": "34343434-5656-7878-9090-121212121212",
              "food_name": "Boiled Eggs",
              "serving_quantity": "4.00",
              "serving_unit": "pieces",
              "calories_kcal": "310.00",
              "protein_g": "26.00",
              "carbs_g": "2.20",
              "fat_g": "22.00",
              "sort_order": 0,
              "notes": null
            }
          ]
        }
      ]
    }
  ]
}
```

---

### 6.3. Get Member Diet Plan Assignment Detail
- **Method & URL:** `GET /api/v1/members/{member_id}/diet-plans/{assignment_id}/`
- **Path Parameters:**
  - `member_id` (UUID string, required)
  - `assignment_id` (UUID string, required)
- **Query Parameters:** `gym_id` (optional if in JWT or header)

#### Response `200 OK`
Returns a single `MemberDietPlanAssignmentDetail` JSON object (same shape as `6.2`).

---

### 6.4. End Member Diet Plan Assignment Early
- **Method & URL:** `POST /api/v1/members/{member_id}/diet-plans/{assignment_id}/end/`
- **Path Parameters:**
  - `member_id` (UUID string, required)
  - `assignment_id` (UUID string, required)
- **Query Parameters:** `gym_id` (optional if in JWT, header, or body)
- **Request Fields:**
  - `ends_on` (date string `"YYYY-MM-DD"`, optional, nullable; defaults to `max(today, starts_on)`, must be `>= starts_on`)
  - `gym_id` (UUID string, optional body fallback)

#### Request Payload
```json
{
  "ends_on": "2026-11-29"
}
```

#### Response `200 OK`
```json
{
  "id": "77777777-8888-9999-aaaa-bbbbbbbbbbbb",
  "gym_id": "11111111-2222-3333-4444-555566667777",
  "gym_name": "Iron Pulse Gym",
  "gym_membership_id": "22222222-3333-4444-5555-666666666666",
  "member_name": "Alex Athlete",
  "diet_plan_id": "a7f2b3c4-1111-4222-8333-444455556666",
  "diet_plan_name": "High-Protein Weekly Plan",
  "diet_plan_description": "Balanced lean-bulk macro schedule.",
  "diet_plan_published_at": "2026-11-29T09:00:00Z",
  "assigned_by_user_id": "99999999-8888-7777-6666-555544443333",
  "assigned_by_user_name": "Coach John",
  "starts_on": "2026-11-29",
  "ends_on": "2026-11-29",
  "ended_at": "2026-11-29T09:30:00Z",
  "is_active": false,
  "notes": "Follow for 8 weeks.",
  "created_at": "2026-11-29T09:05:00Z",
  "days": [
    {
      "id": "b1111111-2222-3333-4444-555566667777",
      "day_of_week": 1,
      "day_name": "Monday",
      "meals_count": 1,
      "total_calories_kcal": "155.00",
      "total_protein_g": "13.00",
      "total_carbs_g": "1.10",
      "total_fat_g": "11.00",
      "meals": [
        {
          "id": "c2222222-3333-4444-5555-666677778888",
          "name": "Breakfast",
          "suggested_time": "08:00:00",
          "sort_order": 0,
          "notes": "Drink 500 ml water before meal.",
          "items": [
            {
              "id": "d3333333-4444-5555-6666-777788889999",
              "food_name": "Boiled Eggs",
              "serving_quantity": "2.00",
              "serving_unit": "pieces",
              "calories_kcal": "155.00",
              "protein_g": "13.00",
              "carbs_g": "1.10",
              "fat_g": "11.00",
              "sort_order": 0,
              "notes": "Whole eggs"
            }
          ]
        }
      ]
    }
  ]
}
```

---

## 7. Member Personal Diet Plan Endpoints (User Context)

### 7.1. List My Assigned Diet Plans
- **Method & URL:** `GET /api/v1/me/diet-plans/`
- **Query Parameters:**
  - `gym_id` (UUID string, optional: filter to one gym membership)
  - `active_only` (boolean: `true` / `false` / `1` / `0`, optional, default `true`)

#### Response `200 OK`
```json
[
  {
    "id": "77777777-8888-9999-aaaa-bbbbbbbbbbbb",
    "gym_id": "11111111-2222-3333-4444-555566667777",
    "gym_name": "Iron Pulse Gym",
    "gym_membership_id": "22222222-3333-4444-5555-666666666666",
    "member_name": "Alex Athlete",
    "diet_plan_id": "a7f2b3c4-1111-4222-8333-444455556666",
    "diet_plan_name": "High-Protein Weekly Plan",
    "diet_plan_description": "Balanced lean-bulk macro schedule.",
    "diet_plan_published_at": "2026-11-29T09:00:00Z",
    "assigned_by_user_id": "99999999-8888-7777-6666-555544443333",
    "assigned_by_user_name": "Coach John",
    "starts_on": "2026-11-29",
    "ends_on": null,
    "ended_at": null,
    "is_active": true,
    "notes": "Follow for 8 weeks.",
    "created_at": "2026-11-29T09:05:00Z",
    "days": [
      {
        "id": "b1111111-2222-3333-4444-555566667777",
        "day_of_week": 1,
        "day_name": "Monday",
        "meals_count": 1,
        "total_calories_kcal": "155.00",
        "total_protein_g": "13.00",
        "total_carbs_g": "1.10",
        "total_fat_g": "11.00",
        "meals": [
          {
            "id": "c2222222-3333-4444-5555-666677778888",
            "name": "Breakfast",
            "suggested_time": "08:00:00",
            "sort_order": 0,
            "notes": "Drink 500 ml water before meal.",
            "items": [
              {
                "id": "d3333333-4444-5555-6666-777788889999",
                "food_name": "Boiled Eggs",
                "serving_quantity": "2.00",
                "serving_unit": "pieces",
                "calories_kcal": "155.00",
                "protein_g": "13.00",
                "carbs_g": "1.10",
                "fat_g": "11.00",
                "sort_order": 0,
                "notes": "Whole eggs"
              }
            ]
          }
        ]
      }
    ]
  }
]
```

---

### 7.2. Get My Diet Plan Assignment Detail
- **Method & URL:** `GET /api/v1/me/diet-plans/{assignment_id}/`
- **Path Parameters:** `assignment_id` (UUID string, required)

#### Response `200 OK`
Returns a single `MemberDietPlanAssignmentDetail` JSON object (same shape as `7.1`).
