import uuid
import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.users.models import User, UserProfile, UserFollow, UserFollowRequest, FollowRequestStatus
from apps.users.services import update_user_profile
from apps.gyms.models import Gym, GymFollow, GymBlockedUser
from apps.gyms.services import create_gym, block_user_for_gym
from apps.members.models import Member
from apps.notifications.models import Notification
from apps.members.services import create_member, accept_member_invitation
from apps.messaging.permissions import can_user_message_gym
from apps.authentication.services import issue_context_token
from common.enums import TokenContextType, AudienceMessagingEnum, AudienceFollowingVisibilityEnum, MemberJoiningStatus


@pytest.fixture
def user_alice(db):
    user = User.objects.create_user(
        email="alice@example.com",
        password="SecurePassword123!",
        first_name="Alice",
        last_name="Walker",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=user)
    return user


@pytest.fixture
def user_bob(db):
    user = User.objects.create_user(
        email="bob@example.com",
        password="SecurePassword123!",
        first_name="Bob",
        last_name="Builder",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=user)
    return user


@pytest.fixture
def user_charlie(db):
    user = User.objects.create_user(
        email="charlie@example.com",
        password="SecurePassword123!",
        first_name="Charlie",
        last_name="Brown",
        is_verified=True,
    )
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.is_private = True
    profile.save()
    return user


@pytest.fixture
def client_alice(user_alice):
    token = issue_context_token(user=user_alice, context_type=TokenContextType.PERSONAL)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    return client


@pytest.fixture
def client_bob(user_bob):
    token = issue_context_token(user=user_bob, context_type=TokenContextType.PERSONAL)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    return client


@pytest.fixture
def gym_instance(user_alice):
    return create_gym(
        owner_user=user_alice,
        name="Titan Fitness Hub",
        short_description="Top tier strength and conditioning fitness club with luxury sauna and modern facilities." * 2,
    )


class TestUserFollowFlow:
    """Tests user-to-user following, unfollowing, and privacy rules."""

    def test_follow_public_user_success(self, client_alice, user_alice, user_bob):
        # Alice follows public user Bob
        response = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["target_user_id"] == str(user_bob.id)
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_follow_user_idempotent(self, client_alice, user_alice, user_bob):
        # First follow
        client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        # Second follow (should return 200 OK without creating duplicate)
        response = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["is_following"] is True
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).count() == 1
        assert Notification.objects.filter(recipient=user_bob, actor=user_alice, notification_type="follow").count() == 1

    def test_cannot_follow_self(self, client_alice, user_alice):
        response = client_alice.post(f"/api/v1/users/{user_alice.id}/follow/")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cannot_follow_nonexistent_user(self, client_alice):
        random_id = uuid.uuid4()
        response = client_alice.post(f"/api/v1/users/{random_id}/follow/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_request_to_follow_private_user(self, client_alice, user_charlie):
        # Charlie is private
        response = client_alice.post(f"/api/v1/users/{user_charlie.id}/follow/")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["status"] == "pending"
        assert not UserFollow.objects.filter(followed_user=user_charlie).exists()

    def test_remove_follower_preserves_reverse_follow(self, client_alice, user_alice, user_bob):
        UserFollow.objects.create(follower=user_bob, followed_user=user_alice)
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)
        response = client_alice.delete(f"/api/v1/users/followers/{user_bob.id}/")
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not UserFollow.objects.filter(follower=user_bob, followed_user=user_alice).exists()
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unfollow_user_success(self, client_alice, user_alice, user_bob):
        # Follow first
        client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

        # Unfollow
        response = client_alice.delete(f"/api/v1/users/{user_bob.id}/follow/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["is_following"] is False
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unfollow_not_followed_returns_404(self, client_alice, user_bob):
        response = client_alice.delete(f"/api/v1/users/{user_bob.id}/follow/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_list_followers_and_following(self, client_alice, client_bob, user_alice, user_bob):
        # Alice follows Bob
        client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")

        # List Bob's followers -> should show Alice
        res_followers = client_bob.get(f"/api/v1/users/{user_bob.id}/followers/")
        assert res_followers.status_code == status.HTTP_200_OK
        followers = res_followers.json()
        assert len(followers) == 1
        assert followers[0]["email"] == user_alice.email

        # List Alice's following -> should show Bob
        res_following = client_alice.get(f"/api/v1/users/{user_alice.id}/following/")
        assert res_following.status_code == status.HTTP_200_OK
        following = res_following.json()
        assert len(following) == 1
        assert following[0]["email"] == user_bob.email

    def test_private_user_followers_list_restricted(self, client_alice, user_charlie):
        # Charlie is private; Alice cannot list Charlie's followers
        response = client_alice.get(f"/api/v1/users/{user_charlie.id}/followers/")
        assert response.status_code == status.HTTP_403_FORBIDDEN


class TestGymFollowFlow:
    """Tests user-to-gym following, unfollowing, and blocklists."""

    def test_follow_gym_success(self, client_bob, user_bob, gym_instance):
        response = client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["gym_id"] == str(gym_instance.id)
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_follow_gym_idempotent(self, client_bob, user_bob, gym_instance):
        client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        response = client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_following"] is True
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).count() == 1

    def test_follow_gym_blocked_user_rejected(self, client_bob, user_alice, user_bob, gym_instance):
        # Alice (owner) blocks Bob
        block_user_for_gym(gym=gym_instance, user_id=str(user_bob.id), blocked_by_user=user_alice)
        assert GymBlockedUser.objects.filter(gym=gym_instance, user=user_bob).exists()

        # Bob attempts to follow gym
        response = client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_unfollow_gym_success(self, client_bob, user_bob, gym_instance):
        # Follow first
        client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

        # Unfollow
        response = client_bob.delete(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["is_following"] is False
        assert not GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_unfollow_gym_not_following_returns_404(self, client_bob, gym_instance):
        response = client_bob.delete(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_list_gym_followers(self, client_bob, user_bob, gym_instance):
        client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_200_OK
        followers = response.json()
        assert len(followers) == 1
        assert followers[0]["email"] == user_bob.email

    def test_list_followed_gyms_by_user(self, client_bob, gym_instance):
        client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        response = client_bob.get("/api/v1/gyms/followed/")
        assert response.status_code == status.HTTP_200_OK
        gyms = response.json()
        assert len(gyms) == 1
        assert gyms[0]["gym_id"] == str(gym_instance.id)


class TestGymMemberAutoFollow:
    """Tests that gym members automatically follow their connected gyms by default and can unfollow later."""

    def test_member_auto_follows_gym_on_invitation_accept(self, user_bob, gym_instance):
        # 1. Create a member invitation for Bob
        member = create_member(
            gym=gym_instance,
            first_name="Bob",
            last_name="Builder",
            email="bob@example.com",
        )
        assert member.joining_status == MemberJoiningStatus.SENT_INVITATION
        assert Notification.objects.filter(
            recipient=user_bob, actor_gym=gym_instance,
            target_id=str(member.id), notification_type="member_invitation",
        ).exists()
        assert not GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

        # 2. Bob accepts the invitation
        accept_member_invitation(token=member.invitation_token, user=user_bob)

        # 3. Bob MUST now automatically follow the gym
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_auto_followed_member_can_unfollow_later(self, client_bob, user_bob, gym_instance):
        # Member accepted invitation and auto-followed
        member = create_member(
            gym=gym_instance,
            first_name="Bob",
            last_name="Builder",
            email="bob@example.com",
        )
        accept_member_invitation(token=member.invitation_token, user=user_bob)
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

        # Bob decides to unfollow later
        response = client_bob.delete(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_200_OK
        assert not GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_messaging_audience_policy_followers_and_members(self, user_bob, gym_instance):
        # Set gym policy to followers and members only
        settings_obj = gym_instance.get_settings()
        settings_obj.who_can_message = AudienceMessagingEnum.FOLLOWERS_AND_MEMBERS
        settings_obj.save()

        # Bob is NOT following and NOT a member -> should raise validation error
        with pytest.raises(Exception) as excinfo:
            can_user_message_gym(user_bob, gym_instance)
        assert "followers and members" in str(excinfo.value).lower()

        # Bob follows the gym
        GymFollow.objects.create(user=user_bob, gym=gym_instance)

        # Now Bob is allowed to message the gym
        assert can_user_message_gym(user_bob, gym_instance) is True


class TestUnifiedFollowAPI:
    """Tests the unified follow/unfollow endpoint (/api/v1/follows/)."""

    def test_unified_follow_user_post(self, client_alice, user_alice, user_bob):
        # Alice follows public user Bob via POST /api/v1/follows/
        payload = {
            "target_type": "user",
            "target_id": str(user_bob.id),
        }
        response = client_alice.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["target_type"] == "user"
        assert data["target_id"] == str(user_bob.id)
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unified_unfollow_user_delete(self, client_alice, user_alice, user_bob):
        # Follow first
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)

        # Unfollow via DELETE /api/v1/follows/ with JSON body
        payload = {
            "target_type": "user",
            "target_id": str(user_bob.id),
        }
        response = client_alice.delete("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["is_following"] is False
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unified_unfollow_user_query_params(self, client_alice, user_alice, user_bob):
        # Follow first
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)

        # Unfollow via DELETE /api/v1/follows/?target_type=user&target_id=...
        response = client_alice.delete(f"/api/v1/follows/?target_type=user&target_id={user_bob.id}")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_following"] is False
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unified_unfollow_user_post_action(self, client_alice, user_alice, user_bob):
        # Follow first
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)

        # Unfollow via POST /api/v1/follows/ with action="unfollow"
        payload = {
            "target_type": "user",
            "target_id": str(user_bob.id),
            "action": "unfollow",
        }
        response = client_alice.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_following"] is False
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unified_follow_gym_post(self, client_bob, user_bob, gym_instance):
        # Bob follows gym via POST /api/v1/follows/
        payload = {
            "target_type": "gym",
            "target_id": str(gym_instance.id),
        }
        response = client_bob.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["target_type"] == "gym"
        assert data["target_id"] == str(gym_instance.id)
        assert data["target_name"] == gym_instance.name
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_unified_unfollow_gym_delete(self, client_bob, user_bob, gym_instance):
        # Follow first
        GymFollow.objects.create(user=user_bob, gym=gym_instance)

        # Unfollow via DELETE /api/v1/follows/
        payload = {
            "target_type": "gym",
            "target_id": str(gym_instance.id),
        }
        response = client_bob.delete("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_following"] is False
        assert not GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_unified_follow_invalid_target_type(self, client_alice, user_bob):
        payload = {
            "target_type": "invalid_entity",
            "target_id": str(user_bob.id),
        }
        response = client_alice.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_unified_follow_private_user_pending(self, client_alice, user_charlie):
        payload = {
            "target_type": "user",
            "target_id": str(user_charlie.id),
        }
        response = client_alice.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["status"] == "pending"

    def test_auto_detect_follow_user_without_target_type(self, client_alice, user_alice, user_bob):
        # target_type is completely omitted! Auto-detected as user
        payload = {
            "target_id": str(user_bob.id),
        }
        response = client_alice.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["target_type"] == "user"
        assert data["target_id"] == str(user_bob.id)
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_auto_detect_follow_gym_without_target_type(self, client_bob, user_bob, gym_instance):
        # target_type is completely omitted! Auto-detected as gym
        payload = {
            "target_id": str(gym_instance.id),
        }
        response = client_bob.post("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["target_type"] == "gym"
        assert data["target_id"] == str(gym_instance.id)
        assert data["target_name"] == gym_instance.name
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_auto_detect_unfollow_user_without_target_type(self, client_alice, user_alice, user_bob):
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)

        # Unfollow with ONLY target_id
        payload = {
            "target_id": str(user_bob.id),
        }
        response = client_alice.delete("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_following"] is False
        assert response.json()["target_type"] == "user"
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_auto_detect_unfollow_gym_without_target_type(self, client_bob, user_bob, gym_instance):
        GymFollow.objects.create(user=user_bob, gym=gym_instance)

        # Unfollow with ONLY target_id
        payload = {
            "target_id": str(gym_instance.id),
        }
        response = client_bob.delete("/api/v1/follows/", data=payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_following"] is False
        assert response.json()["target_type"] == "gym"
        assert not GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_follow_and_unfollow_via_path_param_auto_detect(self, client_alice, user_alice, user_bob, gym_instance):
        # 1. Follow User via URL path POST /api/v1/follows/<target_id>/
        res_follow_user = client_alice.post(f"/api/v1/follows/{user_bob.id}/")
        assert res_follow_user.status_code == status.HTTP_201_CREATED
        assert res_follow_user.json()["target_type"] == "user"
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

        # 2. Unfollow User via URL path DELETE /api/v1/follows/<target_id>/
        res_unfollow_user = client_alice.delete(f"/api/v1/follows/{user_bob.id}/")
        assert res_unfollow_user.status_code == status.HTTP_200_OK
        assert res_unfollow_user.json()["is_following"] is False
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

        # 3. Follow Gym via URL path POST /api/v1/follows/<target_id>/
        res_follow_gym = client_alice.post(f"/api/v1/follows/{gym_instance.id}/")
        assert res_follow_gym.status_code == status.HTTP_201_CREATED
        assert res_follow_gym.json()["target_type"] == "gym"
        assert GymFollow.objects.filter(user=user_alice, gym=gym_instance).exists()

        # 4. Unfollow Gym via URL path DELETE /api/v1/follows/<target_id>/
        res_unfollow_gym = client_alice.delete(f"/api/v1/follows/{gym_instance.id}/")
        assert res_unfollow_gym.status_code == status.HTTP_200_OK
        assert res_unfollow_gym.json()["is_following"] is False
        assert not GymFollow.objects.filter(user=user_alice, gym=gym_instance).exists()


@pytest.mark.django_db
class TestGymFollowersSettingsVisibility:
    """
    Tests follower list visibility enforcement based on GymSetting:
    who_can_see_followers and who_can_see_following (everyone, only_members, private).
    """

    def test_followers_visibility_everyone(self, client_bob, gym_instance, user_alice):
        # Alice follows gym
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        # Default setting is 'everyone' -> Bob (outsider) can view followers
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert len(data) >= 1
        assert any(item["user_id"] == str(user_alice.id) for item in data)

    def test_followers_visibility_only_members_restricted_for_outsider(self, client_bob, gym_instance, user_alice):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        # Set who_can_see_followers to ONLY_MEMBERS
        settings = gym_instance.settings
        settings.who_can_see_followers = AudienceFollowingVisibilityEnum.ONLY_MEMBERS
        settings.save()

        # Bob is NOT a member -> 403 Forbidden
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "Only gym members" in response.json().get("message", "")

    def test_followers_visibility_only_members_allowed_for_member(self, client_bob, user_bob, gym_instance, user_alice):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        # Bob becomes an accepted member of the gym
        Member.objects.create(
            gym=gym_instance,
            user=user_bob,
            first_name="Bob",
            last_name="Builder",
            joining_status="active",
        )

        settings = gym_instance.settings
        settings.who_can_see_followers = AudienceFollowingVisibilityEnum.ONLY_MEMBERS
        settings.save()

        # Bob IS a member -> 200 OK
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.json()) >= 1

    def test_followers_visibility_only_members_allowed_for_owner(self, client_alice, gym_instance, user_alice):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        settings = gym_instance.settings
        settings.who_can_see_followers = AudienceFollowingVisibilityEnum.ONLY_MEMBERS
        settings.save()

        # Alice (owner) is allowed -> 200 OK
        response = client_alice.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_200_OK

    def test_followers_visibility_private_restricted_for_member(self, client_bob, user_bob, gym_instance, user_alice):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        Member.objects.create(
            gym=gym_instance,
            user=user_bob,
            first_name="Bob",
            last_name="Builder",
            joining_status="active",
        )

        # Set to PRIVATE
        settings = gym_instance.settings
        settings.who_can_see_followers = AudienceFollowingVisibilityEnum.PRIVATE
        settings.save()

        # Even members are restricted -> 403 Forbidden
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "private" in response.json().get("message", "").lower()

    def test_followers_visibility_private_allowed_for_owner(self, client_alice, gym_instance, user_alice):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        settings = gym_instance.settings
        settings.who_can_see_followers = AudienceFollowingVisibilityEnum.PRIVATE
        settings.save()

        # Alice (owner) is allowed -> 200 OK
        response = client_alice.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_200_OK

    def test_followers_visibility_fallback_to_who_can_see_following(self, client_bob, gym_instance, user_alice):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        # who_can_see_followers is default "everyone", but who_can_see_following is configured "private"
        settings = gym_instance.settings
        settings.who_can_see_followers = AudienceFollowingVisibilityEnum.EVERYONE
        settings.who_can_see_following = AudienceFollowingVisibilityEnum.PRIVATE
        settings.save()

        # Fallback to who_can_see_following restricts non-owner/non-staff -> 403
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/followers/")
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestUnifiedGetFollowersEndpoint:
    """
    Tests GET /api/v1/follows/<target_id>/ auto-detecting user vs gym followers
    and GET /api/v1/follows/ returning accounts followed by requesting user.
    """

    def test_unified_get_followers_user(self, client_alice, user_alice, user_bob):
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)

        # GET /api/v1/follows/<user_bob.id>/ auto-detects user
        response = client_alice.get(f"/api/v1/follows/{user_bob.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["target_type"] == "user"
        assert data["target_id"] == str(user_bob.id)
        assert data["followers_count"] == 1
        assert data["followers"][0]["user_id"] == str(user_alice.id)

    def test_unified_get_followers_gym(self, client_alice, user_alice, gym_instance):
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        # GET /api/v1/follows/<gym_instance.id>/ auto-detects gym
        response = client_alice.get(f"/api/v1/follows/{gym_instance.id}/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["target_type"] == "gym"
        assert data["target_id"] == str(gym_instance.id)
        assert data["followers_count"] == 1
        assert data["followers"][0]["user_id"] == str(user_alice.id)

    def test_unified_get_current_user_following(self, client_alice, user_alice, user_bob, gym_instance):
        UserFollow.objects.create(follower=user_alice, followed_user=user_bob)
        GymFollow.objects.create(user=user_alice, gym=gym_instance)

        # GET /api/v1/follows/ (no target_id) returns current user's followings
        response = client_alice.get("/api/v1/follows/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["total_followed_users"] == 1
        assert data["total_followed_gyms"] == 1
        assert data["followed_users"][0]["user_id"] == str(user_bob.id)
        assert data["followed_gyms"][0]["gym_id"] == str(gym_instance.id)


@pytest.mark.django_db
class TestGymFollowingSettingsVisibility:
    """
    Tests who can see the people and pages the gym follows:
    GymSetting.who_can_see_following (everyone, only_members, private).
    """

    def test_gym_following_visibility_everyone(self, client_bob, gym_instance):
        # Default is 'everyone' -> Any authenticated user can view
        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/following/")
        assert response.status_code == status.HTTP_200_OK
        assert response.json() == []

    def test_gym_following_visibility_only_members_restricted_for_outsider(self, client_bob, gym_instance):
        settings = gym_instance.settings
        settings.who_can_see_following = AudienceFollowingVisibilityEnum.ONLY_MEMBERS
        settings.save()

        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/following/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "Only gym members" in response.json().get("message", "")

    def test_gym_following_visibility_only_members_allowed_for_member(self, client_bob, user_bob, gym_instance):
        Member.objects.create(
            gym=gym_instance,
            user=user_bob,
            first_name="Bob",
            last_name="Builder",
            joining_status="active",
        )
        settings = gym_instance.settings
        settings.who_can_see_following = AudienceFollowingVisibilityEnum.ONLY_MEMBERS
        settings.save()

        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/following/")
        assert response.status_code == status.HTTP_200_OK

    def test_gym_following_visibility_private_restricted_for_member(self, client_bob, user_bob, gym_instance):
        Member.objects.create(
            gym=gym_instance,
            user=user_bob,
            first_name="Bob",
            last_name="Builder",
            joining_status="active",
        )
        settings = gym_instance.settings
        settings.who_can_see_following = AudienceFollowingVisibilityEnum.PRIVATE
        settings.save()

        response = client_bob.get(f"/api/v1/gyms/{gym_instance.id}/following/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "private" in response.json().get("message", "").lower()

    def test_gym_following_visibility_private_allowed_for_owner(self, client_alice, gym_instance):
        settings = gym_instance.settings
        settings.who_can_see_following = AudienceFollowingVisibilityEnum.PRIVATE
        settings.save()

        # Alice (owner) is allowed
        response = client_alice.get(f"/api/v1/gyms/{gym_instance.id}/following/")
        assert response.status_code == status.HTTP_200_OK


class TestUserFollowApprovalFlow:
    """
    Tests the Follow Approval System:
    - Gym follow: Always automatic (instant follow).
    - Public user follow: Automatic by default.
    - Confirm required: Can be toggled in settings (require_follow_approval).
      When enabled, following sends a request with status 'pending' until target confirms.
    """

    def test_gym_follow_is_always_automatic(self, client_bob, gym_instance, user_bob):
        # Following a gym is immediate and automatic
        response = client_bob.post(f"/api/v1/gyms/{gym_instance.id}/follow/")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert GymFollow.objects.filter(user=user_bob, gym=gym_instance).exists()

    def test_public_user_follow_is_automatic_by_default(self, client_alice, user_alice, user_bob):
        # Default setting: require_follow_approval is False
        assert user_bob.get_settings().require_follow_approval is False

        # Alice follows Bob -> automatic follow
        response = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is True
        assert data["status"] == "following"
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_user_can_toggle_require_follow_approval_in_settings(self, client_bob, user_bob):
        # Bob enables require_follow_approval in settings
        res = client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        assert res.status_code == status.HTTP_200_OK
        assert res.json()["require_follow_approval"] is True
        user_bob.settings.refresh_from_db()
        assert user_bob.settings.require_follow_approval is True

        # Bob disables it back
        res2 = client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": False}, format="json")
        assert res2.status_code == status.HTTP_200_OK
        assert res2.json()["require_follow_approval"] is False
        user_bob.settings.refresh_from_db()
        assert user_bob.settings.require_follow_approval is False

    def test_follow_user_with_approval_creates_pending_request(self, client_alice, client_bob, user_alice, user_bob):
        # Bob enables require_follow_approval
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")

        # Alice follows Bob
        response = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["is_following"] is False
        assert data["status"] == "pending"
        assert "request_id" in data
        assert "Follow request sent" in data["message"]

        # UserFollow should NOT exist yet
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

        # UserFollowRequest should exist with status 'pending'
        req = UserFollowRequest.objects.get(requester=user_alice, target_user=user_bob)
        assert req.status == FollowRequestStatus.PENDING

    def test_follow_user_with_approval_idempotent(self, client_alice, client_bob, user_alice, user_bob):
        # Bob enables approval
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")

        # Alice sends first follow request
        res1 = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert res1.status_code == status.HTTP_201_CREATED

        # Alice sends follow request again while pending -> 200 OK idempotent
        res2 = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert res2.status_code == status.HTTP_200_OK
        data2 = res2.json()
        assert data2["is_following"] is False
        assert data2["status"] == "pending"
        assert "already pending" in data2["message"].lower()
        assert UserFollowRequest.objects.filter(requester=user_alice, target_user=user_bob, status=FollowRequestStatus.PENDING).count() == 1

    def test_list_received_and_sent_follow_requests(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")

        # Bob lists received follow requests
        res_received = client_bob.get("/api/v1/users/follow-requests/")
        assert res_received.status_code == status.HTTP_200_OK
        received_data = res_received.json()
        assert len(received_data) == 1
        assert received_data[0]["requester"]["email"] == user_alice.email
        assert received_data[0]["status"] == "pending"

        # Alice lists sent follow requests
        res_sent = client_alice.get("/api/v1/users/follow-requests/?type=sent")
        assert res_sent.status_code == status.HTTP_200_OK
        sent_data = res_sent.json()
        assert len(sent_data) == 1
        assert sent_data[0]["target_user"]["email"] == user_bob.email
        assert sent_data[0]["status"] == "pending"

    def test_confirm_follow_request_success(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        follow_res = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        request_id = follow_res.json()["request_id"]

        # Bob confirms/accepts the follow request
        accept_res = client_bob.post(f"/api/v1/users/follow-requests/{request_id}/accept/")
        assert accept_res.status_code == status.HTTP_200_OK
        data = accept_res.json()
        assert data["is_following"] is True
        assert data["status"] == "accepted"

        # UserFollow now exists
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

        # Alice is now in Bob's followers list
        followers_res = client_bob.get(f"/api/v1/users/{user_bob.id}/followers/")
        assert followers_res.status_code == status.HTTP_200_OK
        assert any(item["email"] == user_alice.email for item in followers_res.json())

    def test_confirm_follow_request_by_user_id(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")

        # Bob confirms using user_id path
        accept_res = client_bob.post(f"/api/v1/users/{user_alice.id}/follow/confirm/")
        assert accept_res.status_code == status.HTTP_200_OK
        assert accept_res.json()["is_following"] is True
        assert UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_reject_follow_request_success(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        follow_res = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        request_id = follow_res.json()["request_id"]

        # Bob rejects the follow request
        reject_res = client_bob.post(f"/api/v1/users/follow-requests/{request_id}/reject/")
        assert reject_res.status_code == status.HTTP_200_OK
        assert reject_res.json()["status"] == "rejected"
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

        # Request status in DB is rejected
        req = UserFollowRequest.objects.get(id=request_id)
        assert req.status == FollowRequestStatus.REJECTED

    def test_cancel_follow_request_by_requester(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        follow_res = client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        request_id = follow_res.json()["request_id"]

        # Alice cancels her own follow request
        cancel_res = client_alice.post(f"/api/v1/users/follow-requests/{request_id}/cancel/")
        assert cancel_res.status_code == status.HTTP_200_OK
        assert cancel_res.json()["status"] == "cancelled"
        assert not UserFollow.objects.filter(follower=user_alice, followed_user=user_bob).exists()

    def test_unfollow_cancels_pending_request(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")
        client_alice.post(f"/api/v1/users/{user_bob.id}/follow/")
        assert UserFollowRequest.objects.filter(requester=user_alice, target_user=user_bob, status=FollowRequestStatus.PENDING).exists()

        # Alice unfollows -> cancels the pending request
        unfollow_res = client_alice.delete(f"/api/v1/users/{user_bob.id}/follow/")
        assert unfollow_res.status_code == status.HTTP_200_OK
        assert unfollow_res.json()["is_following"] is False
        assert not UserFollowRequest.objects.filter(requester=user_alice, target_user=user_bob, status=FollowRequestStatus.PENDING).exists()

    def test_unified_follow_with_approval(self, client_alice, client_bob, user_alice, user_bob):
        client_bob.patch("/api/v1/users/settings/", data={"require_follow_approval": True}, format="json")

        # Unified endpoint follow
        res = client_alice.post("/api/v1/follows/", data={"target_id": str(user_bob.id)}, format="json")
        assert res.status_code == status.HTTP_201_CREATED
        data = res.json()
        assert data["is_following"] is False
        assert data["status"] == "pending"
        assert "request_id" in data






