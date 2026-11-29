import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.access_control.models import GymStaffAssignment, Role
from apps.access_control.services import seed_default_permissions_and_roles
from apps.amenities.services import seed_amenity_catalog
from apps.authentication.services import issue_context_token
from apps.diet_plans.models import (
    DietPlan,
    DietPlanDay,
    DietPlanMeal,
    DietPlanMealItem,
    MemberDietPlanAssignment,
)
from apps.diet_plans.services import (
    assign_diet_plan_to_member,
    create_diet_plan,
    publish_diet_plan,
    update_diet_plan,
)
from apps.gyms.services import create_gym
from apps.members.services import create_member
from apps.memberships.services import create_membership_plan
from apps.users.models import User, UserProfile
from common.enums import (
    DurationUnitEnum,
    PlanStatusEnum,
    PlanTypeEnum,
    StaffStatus,
    TokenContextType,
    UserStatus,
)


@pytest.fixture(autouse=True)
def setup_seeds(db):
    seed_amenity_catalog()
    seed_default_permissions_and_roles()


def create_user_and_client(email_prefix="diet.user", context_type=TokenContextType.PERSONAL, gym=None):
    email = f"{email_prefix}.{uuid.uuid4().hex[:8]}@manygym.com"
    user = User.objects.create_user(
        email=email,
        password="SecurePassword123!",
        first_name="Test",
        last_name="User",
        is_verified=True,
        status=UserStatus.ACTIVE,
    )
    UserProfile.objects.create(user=user)
    tokens = issue_context_token(user, context_type=context_type, gym=gym)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    return user, client, tokens


def setup_gym_context(owner_prefix="diet.owner"):
    owner, _, _ = create_user_and_client(owner_prefix)
    gym = create_gym(owner_user=owner, name=f"Gym {uuid.uuid4().hex[:6]}")
    tokens = issue_context_token(owner, context_type=TokenContextType.GYM, gym=gym)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    plan = create_membership_plan(
        gym=gym,
        name="Monthly Plan",
        description="Standard monthly gym membership plan for testing diet plans and assignments.",
        plan_status=PlanStatusEnum.ACTIVE,
        plan_type=PlanTypeEnum.TIME_BASED,
        price=100.00,
        duration_value=1,
        duration_unit=DurationUnitEnum.MONTH,
    )

    member_user, member_client, _ = create_user_and_client("diet.member")
    member = create_member(
        gym=gym,
        first_name="Alex",
        last_name="Athlete",
        email=member_user.email,
        phone="+1234567890",
        plan_id=plan.id,
    )
    member.user = member_user
    member.save(update_fields=["user"])
    return {
        "owner": owner,
        "gym": gym,
        "client": client,
        "membership_plan": plan,
        "member_user": member_user,
        "member_client": member_client,
        "member": member,
    }


def sample_days_payload():
    return [
        {
            "day_of_week": 1,
            "meals": [
                {
                    "name": "Breakfast",
                    "suggested_time": "08:00:00",
                    "sort_order": 0,
                    "notes": "Hydrate first",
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
                        },
                        {
                            "food_name": "Oatmeal",
                            "serving_quantity": "60.00",
                            "serving_unit": "g",
                            "calories_kcal": "230.00",
                            "protein_g": "8.00",
                            "carbs_g": "40.00",
                            "fat_g": "4.00",
                            "sort_order": 1,
                        },
                    ],
                },
                {
                    "name": "Lunch",
                    "suggested_time": "13:00:00",
                    "sort_order": 1,
                    "items": [
                        {
                            "food_name": "Cooked Rice",
                            "serving_quantity": "150.00",
                            "serving_unit": "g",
                            "sort_order": 0,
                            "notes": "Optional macros omitted",
                        }
                    ],
                },
            ],
        },
        {
            "day_of_week": 3,
            "meals": [
                {
                    "name": "Post-Workout Snack",
                    "sort_order": 0,
                    "items": [
                        {
                            "food_name": "Whey Protein Shake",
                            "serving_quantity": "1.00",
                            "serving_unit": "scoop",
                            "calories_kcal": "120.00",
                            "protein_g": "24.00",
                        }
                    ],
                }
            ],
        },
    ]


@pytest.mark.django_db
class TestDietPlanConstraintsAndModels:
    def test_unique_day_of_week_per_plan_db_constraint(self):
        ctx = setup_gym_context()
        plan = create_diet_plan(gym=ctx["gym"], name="Macro Plan", created_by_user=ctx["owner"])
        DietPlanDay.objects.create(diet_plan=plan, day_of_week=1)
        with pytest.raises(IntegrityError):
            DietPlanDay.objects.create(diet_plan=plan, day_of_week=1)

    @pytest.mark.parametrize("bad_day", [0, 8, -1])
    def test_day_of_week_range_db_constraint(self, bad_day):
        ctx = setup_gym_context()
        plan = create_diet_plan(gym=ctx["gym"], name="Macro Plan", created_by_user=ctx["owner"])
        with pytest.raises(IntegrityError):
            DietPlanDay.objects.create(diet_plan=plan, day_of_week=bad_day)

    def test_assignment_clean_rejects_cross_gym_membership(self):
        ctx1 = setup_gym_context("owner1")
        ctx2 = setup_gym_context("owner2")
        plan1 = create_diet_plan(gym=ctx1["gym"], name="Gym 1 Plan", publish=True)
        assignment = MemberDietPlanAssignment(
            gym_membership=ctx2["member"],
            diet_plan=plan1,
            starts_on=date.today(),
        )
        with pytest.raises(ValidationError):
            assignment.clean()


@pytest.mark.django_db
class TestDietPlanLifecycleAndVersioning:
    def test_create_draft_edit_in_place_then_publish_and_clone_on_revise(self):
        ctx = setup_gym_context()
        client = ctx["client"]

        # 1. Create draft plan
        create_resp = client.post(
            "/api/v1/diet-plans/",
            {
                "name": "High-Protein Weekly Plan",
                "description": "Lean bulk macro split",
                "days": sample_days_payload(),
            },
            format="json",
        )
        assert create_resp.status_code == status.HTTP_201_CREATED
        draft_data = create_resp.data
        draft_id = draft_data["id"]
        assert draft_data["is_published"] is False
        assert draft_data["published_at"] is None
        assert draft_data["days_count"] == 2
        assert draft_data["meals_count"] == 3
        assert draft_data["days"][0]["day_name"] == "Monday"
        assert draft_data["days"][0]["total_calories_kcal"] == "385.00"
        assert draft_data["days"][0]["total_protein_g"] == "21.00"

        # 2. Edit draft in place -> same ID
        patch_draft_resp = client.patch(
            f"/api/v1/diet-plans/{draft_id}/",
            {"name": "High-Protein Weekly Plan v1"},
            format="json",
        )
        assert patch_draft_resp.status_code == status.HTTP_200_OK
        assert patch_draft_resp.data["id"] == draft_id
        assert patch_draft_resp.data["name"] == "High-Protein Weekly Plan v1"
        assert patch_draft_resp.data["is_published"] is False

        # 3. Publish plan
        pub_resp = client.post(f"/api/v1/diet-plans/{draft_id}/publish/")
        assert pub_resp.status_code == status.HTTP_200_OK
        assert pub_resp.data["is_published"] is True
        assert pub_resp.data["published_at"] is not None

        # Double publish fails with 409
        pub_again = client.post(f"/api/v1/diet-plans/{draft_id}/publish/")
        assert pub_again.status_code == status.HTTP_409_CONFLICT

        # 4. Assign published plan to Member 1
        assign_resp = client.post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {"diet_plan_id": draft_id},
            format="json",
        )
        assert assign_resp.status_code == status.HTTP_201_CREATED
        orig_assignment_id = assign_resp.data["id"]

        # 5. Coach revises published plan -> auto-clones a new draft copy; original remains untouched
        revised_days = sample_days_payload()
        revised_days[0]["meals"][0]["items"][0]["serving_quantity"] = "4.00"
        revise_resp = client.patch(
            f"/api/v1/diet-plans/{draft_id}/",
            {
                "name": "High-Protein Weekly Plan v2",
                "days": revised_days,
            },
            format="json",
        )
        assert revise_resp.status_code == status.HTTP_200_OK
        copy_data = revise_resp.data
        copy_id = copy_data["id"]
        assert copy_id != draft_id
        assert copy_data["source_plan_id"] == draft_id
        assert copy_data["is_published"] is False
        assert copy_data["published_at"] is None
        assert copy_data["name"] == "High-Protein Weekly Plan v2"
        assert copy_data["days"][0]["meals"][0]["items"][0]["serving_quantity"] == "4.00"

        # Original published plan and Member 1's assigned plan still have original 2.00 eggs
        orig_detail = client.get(f"/api/v1/diet-plans/{draft_id}/")
        assert orig_detail.status_code == status.HTTP_200_OK
        assert orig_detail.data["name"] == "High-Protein Weekly Plan v1"
        assert orig_detail.data["days"][0]["meals"][0]["items"][0]["serving_quantity"] == "2.00"

        member_assign_detail = client.get(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/{orig_assignment_id}/"
        )
        assert member_assign_detail.status_code == status.HTTP_200_OK
        assert member_assign_detail.data["diet_plan_id"] == draft_id
        assert member_assign_detail.data["days"][0]["meals"][0]["items"][0]["serving_quantity"] == "2.00"

        # 6. Deleting an assigned plan returns 409 Conflict; deleting an unassigned draft succeeds
        del_assigned = client.delete(f"/api/v1/diet-plans/{draft_id}/")
        assert del_assigned.status_code == status.HTTP_409_CONFLICT

        del_copy = client.delete(f"/api/v1/diet-plans/{copy_id}/")
        assert del_copy.status_code == status.HTTP_200_OK

    def test_metadata_only_revision_of_published_plan_clones_days_and_meals(self):
        ctx = setup_gym_context()
        plan = create_diet_plan(
            gym=ctx["gym"],
            name="Base Plan",
            description="Original description",
            days=sample_days_payload(),
            created_by_user=ctx["owner"],
            publish=True,
        )

        # Revise only description -> days, meals, and items must be cloned to the new draft
        resp = ctx["client"].patch(
            f"/api/v1/diet-plans/{plan.id}/",
            {"description": "Updated description"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["id"] != str(plan.id)
        assert resp.data["source_plan_id"] == str(plan.id)
        assert resp.data["is_published"] is False
        assert resp.data["description"] == "Updated description"
        assert resp.data["days_count"] == 2
        assert resp.data["meals_count"] == 3
        assert resp.data["days"][0]["meals"][0]["items"][0]["food_name"] == "Boiled Eggs"


@pytest.mark.django_db
class TestMemberDietPlanAssignmentsAndMultiGym:
    def test_cannot_assign_draft_diet_plan(self):
        ctx = setup_gym_context()
        draft = create_diet_plan(gym=ctx["gym"], name="Draft Only", publish=False)
        resp = ctx["client"].post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(draft.id)},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_multi_gym_user_has_independent_diet_plan_per_gym_and_no_overlaps(self):
        ctx1 = setup_gym_context("gymA")
        ctx2 = setup_gym_context("gymB")

        # Link the SAME user to Gym 2 as well
        shared_user = ctx1["member_user"]
        member_in_gym2 = create_member(
            gym=ctx2["gym"],
            first_name="Alex",
            last_name="Athlete",
            email=shared_user.email,
            phone="+1234567890",
            plan_id=ctx2["membership_plan"].id,
        )
        member_in_gym2.user = shared_user
        member_in_gym2.save(update_fields=["user"])

        plan_g1_a = create_diet_plan(
            gym=ctx1["gym"],
            name="Gym 1 Cutting",
            days=sample_days_payload(),
            publish=True,
        )
        plan_g1_b = create_diet_plan(
            gym=ctx1["gym"],
            name="Gym 1 Maintenance",
            days=sample_days_payload(),
            publish=True,
        )
        plan_g2 = create_diet_plan(
            gym=ctx2["gym"],
            name="Gym 2 Keto",
            days=sample_days_payload(),
            publish=True,
        )

        today = timezone.localdate()
        yesterday = today - timedelta(days=3)

        # Assign initial plan in Gym 1 (started 3 days ago, ongoing)
        r1 = ctx1["client"].post(
            f"/api/v1/members/{ctx1['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan_g1_a.id), "starts_on": str(yesterday)},
            format="json",
        )
        assert r1.status_code == status.HTTP_201_CREATED
        a1_id = r1.data["id"]

        # Assign plan in Gym 2 (ongoing) -> independent of Gym 1
        r2 = ctx2["client"].post(
            f"/api/v1/members/{member_in_gym2.id}/diet-plans/assign/",
            {"diet_plan_id": str(plan_g2.id), "starts_on": str(today)},
            format="json",
        )
        assert r2.status_code == status.HTTP_201_CREATED

        # Replace plan in Gym 1 starting today -> ends previous Gym 1 assignment automatically
        r1_replace = ctx1["client"].post(
            f"/api/v1/members/{ctx1['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan_g1_b.id), "starts_on": str(today)},
            format="json",
        )
        assert r1_replace.status_code == status.HTTP_201_CREATED

        a1 = MemberDietPlanAssignment.objects.get(id=a1_id)
        assert a1.ended_at is not None
        assert a1.ends_on == today - timedelta(days=1)

        # Same-day replacement also ends current without breaking ends_on >= starts_on
        plan_g1_c = create_diet_plan(gym=ctx1["gym"], name="Gym 1 Carb Load", publish=True)
        r1_same_day = ctx1["client"].post(
            f"/api/v1/members/{ctx1['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan_g1_c.id), "starts_on": str(today)},
            format="json",
        )
        assert r1_same_day.status_code == status.HTTP_201_CREATED
        replaced_prev = MemberDietPlanAssignment.objects.get(id=r1_replace.data["id"])
        assert replaced_prev.ended_at is not None
        assert replaced_prev.ends_on == today

        # User checks their own active plans across both gyms -> exactly 1 per gym!
        me_resp = ctx1["member_client"].get("/api/v1/me/diet-plans/")
        assert me_resp.status_code == status.HTTP_200_OK
        assert len(me_resp.data) == 2
        by_gym = {item["gym_id"]: item for item in me_resp.data}
        assert by_gym[str(ctx1["gym"].id)]["diet_plan_name"] == "Gym 1 Carb Load"
        assert by_gym[str(ctx2["gym"].id)]["diet_plan_name"] == "Gym 2 Keto"

        # Filter /me/diet-plans/ by gym_id
        me_g1 = ctx1["member_client"].get(f"/api/v1/me/diet-plans/?gym_id={ctx1['gym'].id}")
        assert me_g1.status_code == status.HTTP_200_OK
        assert len(me_g1.data) == 1
        assert me_g1.data[0]["diet_plan_name"] == "Gym 1 Carb Load"

    def test_overlapping_future_assignment_rejected_and_early_end_supported(self):
        ctx = setup_gym_context()
        plan1 = create_diet_plan(gym=ctx["gym"], name="Plan 1", publish=True)
        plan2 = create_diet_plan(gym=ctx["gym"], name="Plan 2", publish=True)
        today = timezone.localdate()

        # Future assignment starting in 5 days
        future_start = today + timedelta(days=5)
        r_future = ctx["client"].post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan1.id), "starts_on": str(future_start)},
            format="json",
        )
        assert r_future.status_code == status.HTTP_201_CREATED
        future_id = r_future.data["id"]

        # Ongoing assignment starting today overlaps future_start -> 409 Conflict
        r_overlap = ctx["client"].post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan2.id), "starts_on": str(today)},
            format="json",
        )
        assert r_overlap.status_code == status.HTTP_409_CONFLICT

        # Bounded assignment ending before future_start succeeds
        r_bounded = ctx["client"].post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {
                "diet_plan_id": str(plan2.id),
                "starts_on": str(today),
                "ends_on": str(today + timedelta(days=4)),
            },
            format="json",
        )
        assert r_bounded.status_code == status.HTTP_201_CREATED

        # End the future assignment early
        r_end = ctx["client"].post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/{future_id}/end/",
            {},
            format="json",
        )
        assert r_end.status_code == status.HTTP_200_OK
        assert r_end.data["ended_at"] is not None

        # Double end returns 409
        r_end_again = ctx["client"].post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/{future_id}/end/",
            {},
            format="json",
        )
        assert r_end_again.status_code == status.HTTP_409_CONFLICT


@pytest.mark.django_db
class TestDietPlanSecurityRBACAndValidation:
    def test_cross_tenant_idor_and_tampering_blocked(self):
        ctx1 = setup_gym_context("iso1")
        ctx2 = setup_gym_context("iso2")

        plan1 = create_diet_plan(gym=ctx1["gym"], name="Gym 1 Secret", days=sample_days_payload(), publish=True)
        plan2 = create_diet_plan(gym=ctx2["gym"], name="Gym 2 Secret", publish=True)
        a1 = assign_diet_plan_to_member(
            gym=ctx1["gym"],
            gym_membership=ctx1["member"],
            diet_plan=plan1,
            assigned_by_user=ctx1["owner"],
        )

        # Gym 2 cannot view, edit, publish, or delete Gym 1's plan -> 404
        assert ctx2["client"].get(f"/api/v1/diet-plans/{plan1.id}/").status_code == status.HTTP_404_NOT_FOUND
        assert ctx2["client"].patch(f"/api/v1/diet-plans/{plan1.id}/", {"name": "Hack"}, format="json").status_code == status.HTTP_404_NOT_FOUND
        assert ctx2["client"].post(f"/api/v1/diet-plans/{plan1.id}/publish/").status_code == status.HTTP_404_NOT_FOUND
        assert ctx2["client"].delete(f"/api/v1/diet-plans/{plan1.id}/").status_code == status.HTTP_404_NOT_FOUND

        # Gym 2 cannot view or assign Gym 1's member -> 404
        assert ctx2["client"].get(f"/api/v1/members/{ctx1['member'].id}/diet-plans/").status_code == status.HTTP_404_NOT_FOUND
        assert ctx2["client"].get(f"/api/v1/members/{ctx1['member'].id}/diet-plans/{a1.id}/").status_code == status.HTTP_404_NOT_FOUND
        assert ctx2["client"].post(
            f"/api/v1/members/{ctx1['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan2.id)},
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND

        # Gym 1 cannot assign Gym 2's plan to Gym 1's member -> 400
        tamper = ctx1["client"].post(
            f"/api/v1/members/{ctx1['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan2.id)},
            format="json",
        )
        assert tamper.status_code == status.HTTP_400_BAD_REQUEST

        # Other user cannot inspect member 1's personal assignment -> 404
        assert ctx2["member_client"].get(f"/api/v1/me/diet-plans/{a1.id}/").status_code == status.HTTP_404_NOT_FOUND

    def test_rbac_scopes_enforced(self):
        ctx = setup_gym_context()
        plan = create_diet_plan(gym=ctx["gym"], name="RBAC Plan", publish=True)

        # Staff role has routines:read only
        staff_user, _, _ = create_user_and_client("staff.read")
        staff_role = Role.objects.get(slug="staff")
        GymStaffAssignment.objects.create(
            gym=ctx["gym"],
            user=staff_user,
            role=staff_role,
            status=StaffStatus.ACTIVE,
        )
        staff_tokens = issue_context_token(staff_user, context_type=TokenContextType.GYM, gym=ctx["gym"])
        staff_client = APIClient()
        staff_client.credentials(HTTP_AUTHORIZATION=f"Bearer {staff_tokens['access']}")

        assert staff_client.get("/api/v1/diet-plans/").status_code == status.HTTP_200_OK
        assert staff_client.get(f"/api/v1/diet-plans/{plan.id}/").status_code == status.HTTP_200_OK
        assert staff_client.post("/api/v1/diet-plans/", {"name": "Blocked"}, format="json").status_code == status.HTTP_403_FORBIDDEN
        assert staff_client.post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan.id)},
            format="json",
        ).status_code == status.HTTP_403_FORBIDDEN

        # Trainer role has routines:read, routines:assign, routines:manage
        trainer_user, _, _ = create_user_and_client("trainer.manage")
        trainer_role = Role.objects.get(slug="trainer")
        GymStaffAssignment.objects.create(
            gym=ctx["gym"],
            user=trainer_user,
            role=trainer_role,
            status=StaffStatus.ACTIVE,
        )
        trainer_tokens = issue_context_token(trainer_user, context_type=TokenContextType.GYM, gym=ctx["gym"])
        trainer_client = APIClient()
        trainer_client.credentials(HTTP_AUTHORIZATION=f"Bearer {trainer_tokens['access']}")

        assert trainer_client.post("/api/v1/diet-plans/", {"name": "Trainer Plan"}, format="json").status_code == status.HTTP_201_CREATED
        assert trainer_client.post(
            f"/api/v1/members/{ctx['member'].id}/diet-plans/assign/",
            {"diet_plan_id": str(plan.id)},
            format="json",
        ).status_code == status.HTTP_201_CREATED

        # Trainer token for Gym 1 cannot target Gym 2 via ?gym_id=...
        ctx2 = setup_gym_context("other")
        assert trainer_client.get(f"/api/v1/diet-plans/?gym_id={ctx2['gym'].id}").status_code == status.HTTP_403_FORBIDDEN

    def test_validation_rejects_duplicate_days_out_of_range_and_type_juggling(self):
        ctx = setup_gym_context()
        client = ctx["client"]

        # Duplicate day_of_week
        dup_resp = client.post(
            "/api/v1/diet-plans/",
            {
                "name": "Bad Days",
                "days": [{"day_of_week": 1, "meals": []}, {"day_of_week": 1, "meals": []}],
            },
            format="json",
        )
        assert dup_resp.status_code == status.HTTP_400_BAD_REQUEST

        # Out-of-range day_of_week
        range_resp = client.post(
            "/api/v1/diet-plans/",
            {
                "name": "Bad Day Range",
                "days": [{"day_of_week": 8, "meals": []}],
            },
            format="json",
        )
        assert range_resp.status_code == status.HTTP_400_BAD_REQUEST

        # StrictCharField rejects integer name
        juggle_resp = client.post(
            "/api/v1/diet-plans/",
            {"name": 12345},
            format="json",
        )
        assert juggle_resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_query_count_stays_constant_with_nested_meals_and_items(self):
        ctx = setup_gym_context()
        # Create a 7-day plan with 3 meals/day and 3 items/meal (63 items)
        full_days = []
        for dow in range(1, 8):
            meals = []
            for m in range(3):
                items = [
                    {
                        "food_name": f"Food {dow}-{m}-{i}",
                        "serving_quantity": "100.00",
                        "serving_unit": "g",
                        "calories_kcal": "150.00",
                    }
                    for i in range(3)
                ]
                meals.append({"name": f"Meal {m+1}", "sort_order": m, "items": items})
            full_days.append({"day_of_week": dow, "meals": meals})

        plan = create_diet_plan(gym=ctx["gym"], name="7-Day Full Plan", days=full_days, publish=True)
        assign_diet_plan_to_member(gym=ctx["gym"], gym_membership=ctx["member"], diet_plan=plan)

        with CaptureQueriesContext(connection) as queries_detail:
            resp = ctx["client"].get(f"/api/v1/diet-plans/{plan.id}/")
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data["days"]) == 7
        assert len(queries_detail) <= 8

        with CaptureQueriesContext(connection) as queries_me:
            me_resp = ctx["member_client"].get("/api/v1/me/diet-plans/")
        assert me_resp.status_code == status.HTTP_200_OK
        assert len(me_resp.data[0]["days"]) == 7
        assert len(queries_me) <= 8
