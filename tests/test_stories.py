import io
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.access_control.models import GymStaffAssignment, Role
from apps.access_control.services import seed_default_permissions_and_roles
from apps.authentication.services import issue_context_token
from apps.gyms.models import Gym, GymAdminLog, GymBlockedUser, GymFollow, GymSetting
from apps.members.models import Member
from apps.posts.services import create_post
from apps.stories.models import Story, StoryView
from apps.stories.tasks import optimize_story_media_task
from apps.users.models import User, UserBlockedUser, UserFollow, UserProfile
from common.enums import (
    MediaTypeEnum,
    MemberJoiningStatus,
    PostPrivacyEnum,
    PostsAgeRestrictionEnum,
    ProcessingStatus,
    StaffStatus,
    StoryLifetimeEnum,
    StoryOwnerTypeEnum,
    StoryPrivacyEnum,
    TokenContextType,
)
from common.media import MediaOptimizerService


def _make_image(filename="story.jpg", fmt="JPEG", size=(600, 900)):
    buf = io.BytesIO()
    Image.new("RGB", size, color=(20, 120, 200)).save(buf, format=fmt)
    buf.seek(0)
    content_type = "image/jpeg" if fmt.upper() in ("JPEG", "JPG") else f"image/{fmt.lower()}"
    return SimpleUploadedFile(filename, buf.read(), content_type=content_type)


def _make_video(filename="story.mp4"):
    return SimpleUploadedFile(filename, b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom", content_type="video/mp4")


def _auth_client(user, context_type=TokenContextType.PERSONAL, gym=None):
    token = issue_context_token(user=user, context_type=context_type, gym=gym)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    return client


@pytest.fixture
def story_users(db):
    seed_default_permissions_and_roles()

    alice = User.objects.create_user(
        email="alice_story@manygym.com",
        password="Password123!",
        first_name="Alice",
        last_name="Runner",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=alice)
    alice.profile.date_of_birth = timezone.now().date() - timedelta(days=25 * 365)
    alice.profile.save()

    bob = User.objects.create_user(
        email="bob_story@manygym.com",
        password="Password123!",
        first_name="Bob",
        last_name="Lifter",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=bob)
    bob.profile.date_of_birth = timezone.now().date() - timedelta(days=24 * 365)
    bob.profile.save()

    carol = User.objects.create_user(
        email="carol_story@manygym.com",
        password="Password123!",
        first_name="Carol",
        last_name="Member",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=carol)

    gym_owner = User.objects.create_user(
        email="owner_story@manygym.com",
        password="Password123!",
        first_name="Gym",
        last_name="Owner",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=gym_owner)

    staff_user = User.objects.create_user(
        email="staff_story@manygym.com",
        password="Password123!",
        first_name="Gym",
        last_name="Staff",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=staff_user)

    gym = Gym.objects.create(
        owner_user=gym_owner,
        name="Apex Story Gym",
        timezone="UTC",
    )
    GymSetting.objects.create(
        gym=gym,
        is_published=True,
        is_deactivated=False,
        is_deleted=False,
        posts_age_restriction=PostsAgeRestrictionEnum.ANY_AGE,
    )

    staff_role = Role.objects.get(gym=None, slug="staff")
    GymStaffAssignment.objects.create(
        gym=gym,
        user=staff_user,
        role=staff_role,
        status=StaffStatus.ACTIVE,
    )

    Member.objects.create(
        gym=gym,
        user=carol,
        email=carol.email,
        first_name=carol.first_name,
        last_name=carol.last_name,
        joining_status=MemberJoiningStatus.JOINED,
    )

    return {
        "alice": alice,
        "bob": bob,
        "carol": carol,
        "gym_owner": gym_owner,
        "staff_user": staff_user,
        "gym": gym,
    }


@pytest.mark.django_db
class TestStoryUploadAndValidation:
    def test_public_moment_share_inherits_expiry_and_notifies_owner(self, story_users):
        from apps.notifications.models import Notification

        alice, bob = story_users["alice"], story_users["bob"]
        api = "/api/v1/moments/"
        source = _auth_client(alice).post(api, {"media_url": "https://cdn.example.com/photo.jpg"}, format="json")
        assert source.status_code == 201
        payload = {"source_story_id": source.data["id"]}
        client = _auth_client(bob)
        share = client.post(api, payload, format="json")
        assert share.status_code == 201, share.data
        assert share.data["expires_at"] == source.data["expires_at"]
        assert str(share.data["source_story_id"]) == str(source.data["id"])
        assert Notification.objects.filter(recipient=alice, actor=bob, notification_type="story_shared").count() == 1
        Story.objects.filter(pk=source.data["id"]).update(privacy="private")
        assert client.post(api, payload, format="json").status_code == 404
        assert _auth_client(story_users["carol"]).get(f"{api}{share.data['id']}/").status_code == 404


    def test_public_user_uploads_single_image_default_18h_lifetime(
        self, story_users, django_capture_on_commit_callbacks
    ):
        alice = story_users["alice"]
        client = _auth_client(alice)

        with patch("apps.stories.tasks.optimize_story_media_task.delay") as mock_delay:
            with django_capture_on_commit_callbacks(execute=True):
                res = client.post(
                    "/api/v1/stories/",
                    data={
                        "file": _make_image("morning.png", fmt="PNG"),
                        "caption": "Morning cardio!",
                        "privacy": "public",
                    },
                    format="multipart",
                )

        assert res.status_code == status.HTTP_201_CREATED
        body = res.json()
        assert body["owner_type"] == StoryOwnerTypeEnum.USER
        assert body["user_id"] == str(alice.id)
        assert body["gym_id"] is None
        assert body["media_type"] == MediaTypeEnum.PICTURE
        assert body["media_url"]
        assert body["lifetime_hours"] == 18
        assert body["lifetime_label"] == "18 hours"
        assert body["privacy"] == StoryPrivacyEnum.PUBLIC
        assert body["caption"] == "Morning cardio!"
        assert body["processing_status"] == ProcessingStatus.PENDING

        story = Story.objects.get(id=body["id"])
        delta = story.expires_at - story.published_at
        assert abs(delta.total_seconds() - 18 * 3600) < 2
        assert mock_delay.called

    def test_public_user_uploads_single_video_with_custom_lifetime(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        for hours in [6, 12, 18, 24, 48]:
            res = client.post(
                "/api/v1/stories/",
                data={
                    "file": _make_video(f"lift_{hours}.mp4"),
                    "lifetime": f"{hours} hours",
                    "privacy": "followers",
                },
                format="multipart",
            )
            assert res.status_code == status.HTTP_201_CREATED
            body = res.json()
            assert body["media_type"] == MediaTypeEnum.VIDEO
            assert body["lifetime_hours"] == hours
            assert body["privacy"] == StoryPrivacyEnum.FOLLOWERS

    def test_rejects_multiple_files_in_single_story(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        res = client.post(
            "/api/v1/stories/",
            data={
                "files": [_make_image("one.jpg"), _make_image("two.jpg")],
                "privacy": "public",
            },
            format="multipart",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "Only 1 media file" in res.json().get("message", "")

    def test_rejects_file_and_media_url_together(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        res = client.post(
            "/api/v1/stories/",
            data={
                "file": _make_image("one.jpg"),
                "media_url": "https://cdn.example.com/pic.jpg",
            },
            format="multipart",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_rejects_invalid_media_formats_and_oversized_files(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        gif = SimpleUploadedFile("anim.gif", b"GIF89a", content_type="image/gif")
        res_gif = client.post("/api/v1/stories/", data={"file": gif}, format="multipart")
        assert res_gif.status_code == status.HTTP_400_BAD_REQUEST

        avi = SimpleUploadedFile("clip.avi", b"RIFF....AVI", content_type="video/x-msvideo")
        res_avi = client.post("/api/v1/stories/", data={"file": avi}, format="multipart")
        assert res_avi.status_code == status.HTTP_400_BAD_REQUEST

        empty_res = client.post("/api/v1/stories/", data={"caption": "No media"}, format="json")
        assert empty_res.status_code == status.HTTP_400_BAD_REQUEST

    def test_rejects_invalid_lifetimes(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        for bad_val in [0, 1, 10, 72, -6, "forever", True]:
            res = client.post(
                "/api/v1/stories/",
                data={
                    "media_url": "https://cdn.manygym.com/s1.jpg",
                    "lifetime_hours": bad_val,
                },
                format="json",
            )
            assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_public_user_cannot_use_members_only_privacy(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        res = client.post(
            "/api/v1/stories/",
            data={
                "media_url": "https://cdn.manygym.com/s1.jpg",
                "privacy": StoryPrivacyEnum.MEMBERS_ONLY,
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "members_only" in res.json().get("message", "")

    def test_gym_story_upload_by_owner_and_staff_with_all_privacies(self, story_users):
        gym = story_users["gym"]
        owner = story_users["gym_owner"]
        staff = story_users["staff_user"]

        owner_client = _auth_client(owner, context_type=TokenContextType.GYM, gym=gym)
        for priv in ["public", "followers", "members_only", "private"]:
            res = owner_client.post(
                "/api/v1/stories/",
                data={
                    "file": _make_image(f"gym_{priv}.jpg"),
                    "privacy": priv,
                    "lifetime_hours": 24,
                },
                format="multipart",
            )
            assert res.status_code == status.HTTP_201_CREATED
            body = res.json()
            assert body["owner_type"] == StoryOwnerTypeEnum.GYM
            assert body["gym_id"] == str(gym.id)
            assert body["user_id"] == str(owner.id)
            assert body["privacy"] == priv
            assert body["lifetime_hours"] == 24

        assert GymAdminLog.objects.filter(gym=gym, target_type="story").count() == 4

        staff_client = _auth_client(staff, context_type=TokenContextType.GYM, gym=gym)
        res_staff = staff_client.post(
            "/api/v1/stories/",
            data={
                "media_url": "https://cdn.manygym.com/gym_vid.mp4",
                "privacy": "members_only",
            },
            format="json",
        )
        assert res_staff.status_code == status.HTTP_201_CREATED
        assert res_staff.json()["user_id"] == str(staff.id)
        assert res_staff.json()["gym_id"] == str(gym.id)
        assert res_staff.json()["media_type"] == MediaTypeEnum.VIDEO

    def test_non_staff_cannot_upload_gym_story(self, story_users):
        gym = story_users["gym"]
        carol = story_users["carol"]  # gym member, NOT staff
        client = _auth_client(carol)
        client.credentials(
            HTTP_AUTHORIZATION=client._credentials["HTTP_AUTHORIZATION"],
            HTTP_X_GYM_CONTEXT=str(gym.id),
        )

        res = client.post(
            "/api/v1/stories/",
            data={
                "media_url": "https://cdn.manygym.com/hack.jpg",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_readonly_fields_resolved_automatically_from_token_and_media(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        gym = story_users["gym"]
        client = _auth_client(alice)

        # Spoofed owner_type, gym_id, user_id, media_type in body must not override token/media detection
        res = client.post(
            "/api/v1/stories/",
            data={
                "owner_type": "gym",
                "gym_id": str(gym.id),
                "user_id": str(bob.id),
                "media_type": "video",
                "file": _make_image("auto_pic.jpg", fmt="JPEG"),
                "privacy": "public",
            },
            format="multipart",
        )
        assert res.status_code == status.HTTP_201_CREATED
        body = res.json()
        assert body["owner_type"] == StoryOwnerTypeEnum.USER
        assert body["gym_id"] is None
        assert body["user_id"] == str(alice.id)
        assert body["media_type"] == MediaTypeEnum.PICTURE

    def test_unauthenticated_cannot_upload_story(self):
        client = APIClient()
        res = client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/anon.jpg"},
            format="json",
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
class TestStorySourcePostAndMediaPipeline:
    def test_share_source_post_to_story_and_preserve_post_media_on_story_delete(self, story_users):
        gym = story_users["gym"]
        owner = story_users["gym_owner"]
        alice = story_users["alice"]

        post = create_post(
            gym=gym,
            author_user=owner,
            content_text="New squat racks arrived!",
            privacy=PostPrivacyEnum.PUBLIC,
            media_files=[_make_image("rack.png", fmt="PNG")],
        )
        post_media = post.media_attachments.first()
        post_path = MediaOptimizerService.get_absolute_path(post_media.original_url)
        assert post_path.exists()

        alice_client = _auth_client(alice)
        res = alice_client.post(
            "/api/v1/stories/",
            data={
                "source_post_id": str(post.id),
                "caption": "Must try these racks!",
                "privacy": "public",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_201_CREATED
        body = res.json()
        assert body["source_post_id"] == str(post.id)
        assert body["source_post"]["id"] == str(post.id)
        assert body["source_post"]["gym_name"] == gym.name
        assert body["media_url"]

        # Deleting the story must NOT delete the source post's media file on disk
        del_res = alice_client.delete(f"/api/v1/stories/{body['id']}/")
        assert del_res.status_code == status.HTTP_200_OK
        assert post_path.exists()

    def test_cannot_share_inaccessible_members_only_post(self, story_users):
        gym = story_users["gym"]
        owner = story_users["gym_owner"]
        bob = story_users["bob"]  # not a member of gym

        secret_post = create_post(
            gym=gym,
            author_user=owner,
            content_text="Members only promo code",
            privacy=PostPrivacyEnum.MEMBERS_ONLY,
            media_files=[_make_image("secret.png", fmt="PNG")],
        )

        bob_client = _auth_client(bob)
        res = bob_client.post(
            "/api/v1/stories/",
            data={
                "source_post_id": str(secret_post.id),
                "media_url": "https://cdn.manygym.com/own.jpg",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_celery_optimization_task_converts_image_story_to_webp(self, story_users):
        alice = story_users["alice"]
        client = _auth_client(alice)

        with patch("apps.stories.tasks.optimize_story_media_task.delay"):
            res = client.post(
                "/api/v1/stories/",
                data={"file": _make_image("raw.png", fmt="PNG")},
                format="multipart",
            )
        assert res.status_code == status.HTTP_201_CREATED
        story_id = res.json()["id"]

        optimize_story_media_task(story_id)

        story = Story.objects.get(id=story_id)
        assert story.processing_status == ProcessingStatus.COMPLETED
        assert story.optimized_url.endswith(".webp")
        assert story.thumbnail_url.endswith(".webp")
        assert story.width == 600
        assert story.height == 900


@pytest.mark.django_db
class TestStoryPrivacyExpiryViewsAndPerformance:
    def test_public_user_privacy_levels(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        carol = story_users["carol"]

        # Bob follows Alice; Carol does NOT follow Alice
        UserFollow.objects.create(follower=bob, followed_user=alice)

        alice_client = _auth_client(alice)
        s_pub = alice_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/pub.jpg", "privacy": "public"},
            format="json",
        ).json()["id"]
        s_fol = alice_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/fol.jpg", "privacy": "followers"},
            format="json",
        ).json()["id"]
        s_priv = alice_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/priv.jpg", "privacy": "private"},
            format="json",
        ).json()["id"]

        # Bob (follower) sees public + followers, NOT private
        bob_client = _auth_client(bob)
        bob_ids = {s["id"] for s in bob_client.get("/api/v1/stories/").json()["results"]}
        assert s_pub in bob_ids
        assert s_fol in bob_ids
        assert s_priv not in bob_ids
        assert bob_client.get(f"/api/v1/stories/{s_priv}/").status_code == status.HTTP_403_FORBIDDEN

        # Carol (stranger) sees ONLY public
        carol_client = _auth_client(carol)
        carol_ids = {s["id"] for s in carol_client.get("/api/v1/stories/").json()["results"]}
        assert s_pub in carol_ids
        assert s_fol not in carol_ids
        assert s_priv not in carol_ids
        assert carol_client.get(f"/api/v1/stories/{s_fol}/").status_code == status.HTTP_403_FORBIDDEN

        # Guest sees ONLY public
        guest_ids = {s["id"] for s in APIClient().get("/api/v1/stories/").json()["results"]}
        assert s_pub in guest_ids
        assert s_fol not in guest_ids
        assert s_priv not in guest_ids

        # Alice sees all 3 including private in /my/
        alice_my_ids = {s["id"] for s in alice_client.get("/api/v1/stories/my/").json()["results"]}
        assert {s_pub, s_fol, s_priv}.issubset(alice_my_ids)

    def test_gym_privacy_levels(self, story_users):
        gym = story_users["gym"]
        owner = story_users["gym_owner"]
        bob = story_users["bob"]     # follows gym, NOT a member
        carol = story_users["carol"] # member of gym, NOT following
        alice = story_users["alice"] # stranger

        GymFollow.objects.create(user=bob, gym=gym)

        owner_client = _auth_client(owner, context_type=TokenContextType.GYM, gym=gym)
        g_pub = owner_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/g_pub.jpg", "privacy": "public"},
            format="json",
        ).json()["id"]
        g_fol = owner_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/g_fol.jpg", "privacy": "followers"},
            format="json",
        ).json()["id"]
        g_mem = owner_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/g_mem.jpg", "privacy": "members_only"},
            format="json",
        ).json()["id"]
        g_priv = owner_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/g_priv.jpg", "privacy": "private"},
            format="json",
        ).json()["id"]

        # Bob (follower only): public + followers
        bob_ids = {s["id"] for s in _auth_client(bob).get("/api/v1/stories/").json()["results"]}
        assert {g_pub, g_fol}.issubset(bob_ids)
        assert g_mem not in bob_ids
        assert g_priv not in bob_ids
        assert _auth_client(bob).get(f"/api/v1/stories/{g_mem}/").status_code == status.HTTP_403_FORBIDDEN

        # Carol (member only): public + members_only
        carol_ids = {s["id"] for s in _auth_client(carol).get("/api/v1/stories/").json()["results"]}
        assert {g_pub, g_mem}.issubset(carol_ids)
        assert g_fol not in carol_ids
        assert g_priv not in carol_ids

        # Alice (stranger): public only
        alice_ids = {s["id"] for s in _auth_client(alice).get("/api/v1/stories/").json()["results"]}
        assert g_pub in alice_ids
        assert g_fol not in alice_ids
        assert g_mem not in alice_ids
        assert g_priv not in alice_ids

        # Owner sees all 4
        owner_ids = {s["id"] for s in owner_client.get("/api/v1/stories/").json()["results"]}
        assert {g_pub, g_fol, g_mem, g_priv}.issubset(owner_ids)

    def test_blocked_users_and_age_restrictions_enforced(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        gym = story_users["gym"]
        owner = story_users["gym_owner"]

        # Underage user (16 years old)
        teen = User.objects.create_user(
            email="teen_story@manygym.com",
            password="Password123!",
            first_name="Teen",
            last_name="User",
            is_verified=True,
        )
        UserProfile.objects.get_or_create(user=teen)
        teen.profile.date_of_birth = timezone.now().date() - timedelta(days=16 * 365)
        teen.profile.save()

        gym.settings.posts_age_restriction = PostsAgeRestrictionEnum.AGE_18_PLUS
        gym.settings.save()

        UserBlockedUser.objects.create(blocker=alice, blocked_user=bob)
        GymBlockedUser.objects.create(gym=gym, user=bob, blocked_by=owner)

        alice_s = _auth_client(alice).post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/a1.jpg", "privacy": "public"},
            format="json",
        ).json()["id"]
        gym_s = _auth_client(owner, context_type=TokenContextType.GYM, gym=gym).post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/g1.jpg", "privacy": "public"},
            format="json",
        ).json()["id"]

        bob_client = _auth_client(bob)
        bob_ids = {s["id"] for s in bob_client.get("/api/v1/stories/").json()["results"]}
        assert alice_s not in bob_ids
        assert gym_s not in bob_ids
        assert bob_client.get(f"/api/v1/stories/{alice_s}/").status_code == status.HTTP_403_FORBIDDEN
        assert bob_client.get(f"/api/v1/stories/{gym_s}/").status_code == status.HTTP_403_FORBIDDEN

        teen_client = _auth_client(teen)
        teen_ids = {s["id"] for s in teen_client.get("/api/v1/stories/").json()["results"]}
        assert gym_s not in teen_ids
        assert teen_client.get(f"/api/v1/stories/{gym_s}/").status_code == status.HTTP_403_FORBIDDEN

    def test_expired_story_hidden_from_feed_but_available_in_owner_archive(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        alice_client = _auth_client(alice)

        s_id = alice_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/exp.jpg", "lifetime_hours": 6},
            format="json",
        ).json()["id"]

        # Expire the story
        Story.objects.filter(id=s_id).update(expires_at=timezone.now() - timedelta(minutes=1))

        bob_client = _auth_client(bob)
        assert s_id not in {s["id"] for s in bob_client.get("/api/v1/stories/").json()["results"]}
        assert bob_client.get(f"/api/v1/stories/{s_id}/").status_code == status.HTTP_404_NOT_FOUND

        # Hidden by default in /my/ unless include_expired=true
        assert s_id not in {s["id"] for s in alice_client.get("/api/v1/stories/my/").json()["results"]}
        assert s_id in {
            s["id"] for s in alice_client.get("/api/v1/stories/my/?include_expired=true").json()["results"]
        }

    def test_story_views_tray_update_and_delete(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        alice_client = _auth_client(alice)
        bob_client = _auth_client(bob)

        s_id = alice_client.post(
            "/api/v1/stories/",
            data={"media_url": "https://cdn.manygym.com/v1.jpg", "lifetime_hours": 12},
            format="json",
        ).json()["id"]

        # Tray shows unviewed for Bob
        tray = bob_client.get("/api/v1/stories/tray/").json()
        alice_bucket = next(b for b in tray if b["owner_id"] == str(alice.id))
        assert alice_bucket["has_unviewed"] is True

        # Bob records view twice -> idempotent count = 1
        v1 = bob_client.post(f"/api/v1/stories/{s_id}/view/")
        assert v1.status_code == status.HTTP_200_OK
        assert v1.json()["views_count"] == 1
        assert v1.json()["newly_viewed"] is True

        v2 = bob_client.post(f"/api/v1/stories/{s_id}/view/")
        assert v2.status_code == status.HTTP_200_OK
        assert v2.json()["views_count"] == 1
        assert v2.json()["newly_viewed"] is False

        # Tray now shows has_unviewed = False for Bob
        tray_after = bob_client.get("/api/v1/stories/tray/").json()
        alice_bucket_after = next(b for b in tray_after if b["owner_id"] == str(alice.id))
        assert alice_bucket_after["has_unviewed"] is False

        # Viewers endpoint: Alice can view, Bob cannot
        viewers_res = alice_client.get(f"/api/v1/stories/{s_id}/viewers/")
        assert viewers_res.status_code == status.HTTP_200_OK
        assert len(viewers_res.json()["results"]) == 1
        assert viewers_res.json()["results"][0]["viewer_user_id"] == str(bob.id)
        assert bob_client.get(f"/api/v1/stories/{s_id}/viewers/").status_code == status.HTTP_403_FORBIDDEN

        # Patch: Alice updates lifetime and caption; Bob gets 403
        assert bob_client.patch(f"/api/v1/stories/{s_id}/", data={"caption": "hack"}, format="json").status_code == status.HTTP_403_FORBIDDEN
        patch_res = alice_client.patch(
            f"/api/v1/stories/{s_id}/",
            data={"caption": "Updated!", "lifetime_hours": 48, "privacy": "followers"},
            format="json",
        )
        assert patch_res.status_code == status.HTTP_200_OK
        assert patch_res.json()["caption"] == "Updated!"
        assert patch_res.json()["lifetime_hours"] == 48
        assert patch_res.json()["privacy"] == "followers"

        # Delete: Bob gets 403, Alice deletes
        assert bob_client.delete(f"/api/v1/stories/{s_id}/").status_code == status.HTTP_403_FORBIDDEN
        assert alice_client.delete(f"/api/v1/stories/{s_id}/").status_code == status.HTTP_200_OK
        assert not Story.objects.filter(id=s_id).exists()

    def test_story_feed_query_count_is_bounded(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        gym = story_users["gym"]
        owner = story_users["gym_owner"]

        for i in range(10):
            Story.objects.create(
                owner_type=StoryOwnerTypeEnum.USER,
                user=alice,
                media_url=f"https://cdn.manygym.com/u_{i}.jpg",
                media_type=MediaTypeEnum.PICTURE,
                privacy=StoryPrivacyEnum.PUBLIC,
            )
            Story.objects.create(
                owner_type=StoryOwnerTypeEnum.GYM,
                user=owner,
                gym=gym,
                media_url=f"https://cdn.manygym.com/g_{i}.jpg",
                media_type=MediaTypeEnum.PICTURE,
                privacy=StoryPrivacyEnum.PUBLIC,
            )

        bob_client = _auth_client(bob)
        with CaptureQueriesContext(connection) as ctx:
            res = bob_client.get("/api/v1/stories/")
        assert res.status_code == status.HTTP_200_OK
        assert len(res.json()["results"]) == 20
        # Social context (6) + count + main query + auth user lookup <= 12 queries (constant O(1), no N+1)
        assert len(ctx) <= 12


class TestMomentsAndReplies:
    """
    Tests Moment rename aliases, Tray 'is_self' ordering (no need for 'My Moments' button),
    and comprehensive reply/comment/message lifecycle on moments.
    """

    def test_moment_endpoints_and_repost_target(self, story_users):
        alice = story_users["alice"]
        alice_client = _auth_client(alice)

        # 1. Create moment via /api/v1/moments/
        res = alice_client.post(
            "/api/v1/moments/",
            data={
                "file": _make_image("cardio.jpg"),
                "caption": "Cardio morning!",
                "privacy": "public",
            },
            format="multipart",
        )
        assert res.status_code == status.HTTP_201_CREATED
        moment_id = res.json()["id"]
        assert res.json()["replies_count"] == 0
        assert res.json()["comments_count"] == 0

        # 2. Retrieve detail via /api/v1/moments/{id}/
        detail_res = alice_client.get(f"/api/v1/moments/{moment_id}/")
        assert detail_res.status_code == status.HTTP_200_OK
        assert detail_res.json()["id"] == moment_id

        # 3. Repost post with target='moment'
        post = create_post(
            author_user=alice,
            content_text="Post to share on moment",
            privacy=PostPrivacyEnum.PUBLIC,
            media_files=[_make_image("shared.png")],
        )
        repost_res = alice_client.post(
            f"/api/v1/posts/{post.id}/repost/",
            data={"target": "moment", "caption": "Shared post moment!"},
            format="json",
        )
        assert repost_res.status_code == status.HTTP_201_CREATED
        assert repost_res.json()["target"] == "moment"
        assert repost_res.json()["source_post"]["id"] == str(post.id)

    def test_tray_is_self_ordering_eliminates_need_for_my_moments_button(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        alice_client = _auth_client(alice)
        bob_client = _auth_client(bob)

        # Alice uploads a moment
        Story.objects.create(
            owner_type=StoryOwnerTypeEnum.USER,
            user=alice,
            media_url="https://cdn.manygym.com/alice_moment.jpg",
            media_type=MediaTypeEnum.PICTURE,
            privacy=StoryPrivacyEnum.PUBLIC,
        )
        # Bob uploads a moment
        Story.objects.create(
            owner_type=StoryOwnerTypeEnum.USER,
            user=bob,
            media_url="https://cdn.manygym.com/bob_moment.jpg",
            media_type=MediaTypeEnum.PICTURE,
            privacy=StoryPrivacyEnum.PUBLIC,
        )

        # When Alice fetches tray, her own bucket is placed first at index 0 with is_self=True
        alice_tray = alice_client.get("/api/v1/moments/tray/").json()
        assert len(alice_tray) >= 2
        assert alice_tray[0]["owner_id"] == str(alice.id)
        assert alice_tray[0]["is_self"] is True

        other_buckets = alice_tray[1:]
        assert all(b["is_self"] is False for b in other_buckets)

        # When Bob fetches tray, Bob's bucket is at index 0 with is_self=True
        bob_tray = bob_client.get("/api/v1/moments/tray/").json()
        assert bob_tray[0]["owner_id"] == str(bob.id)
        assert bob_tray[0]["is_self"] is True

    def test_reply_and_comment_message_lifecycle(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        carol = story_users["carol"]
        alice_client = _auth_client(alice)
        bob_client = _auth_client(bob)
        carol_client = _auth_client(carol)

        # Bob follows Alice so direct messaging can be initiated
        UserFollow.objects.create(follower=bob, followed_user=alice)

        moment = Story.objects.create(
            owner_type=StoryOwnerTypeEnum.USER,
            user=alice,
            media_url="https://cdn.manygym.com/alice_bench.jpg",
            media_type=MediaTypeEnum.PICTURE,
            privacy=StoryPrivacyEnum.PUBLIC,
        )

        with patch("apps.notifications.tasks.send_push_notification_task.delay"):
            # 1. Bob sends reply via /reply/ endpoint
            reply_res1 = bob_client.post(
                f"/api/v1/moments/{moment.id}/reply/",
                data={"message": "Great form on the bench press!"},
                format="json",
            )
        assert reply_res1.status_code == status.HTTP_201_CREATED
        r1_data = reply_res1.json()
        assert r1_data["message"] == "Great form on the bench press!"
        assert r1_data["user_id"] == str(bob.id)
        assert r1_data["story_id"] == str(moment.id)
        assert r1_data["conversation_id"] is not None

        moment.refresh_from_db()
        assert moment.replies_count == 1
        assert moment.comments_count == 1

        for alias in ("comments", "message"):
            duplicate = bob_client.post(f"/api/v1/moments/{moment.id}/{alias}/",
                                        {"message": "Another reply"}, format="json")
            assert duplicate.status_code == 400
        detail = bob_client.get(f"/api/v1/moments/{moment.id}/").json()
        assert detail["has_replied"]
        assert detail["my_reply"] == r1_data["message"]
        assert carol_client.get(f"/api/v1/moments/{moment.id}/").json()["my_reply"] is None

        # 4. Check notification generated for Alice
        from apps.notifications.models import Notification
        alice_notifs = Notification.objects.filter(recipient=alice, target_type="moment")
        assert alice_notifs.exists()
        latest_notif = alice_notifs.first()
        assert "replied to your moment" in latest_notif.title

        # Check that replies appear in the 1-on-1 messaging chat thread (like WhatsApp / Messenger)
        conv_id = r1_data["conversation_id"]
        alice_msg_res = alice_client.get(f"/api/v1/messaging/conversations/{conv_id}/messages/")
        assert alice_msg_res.status_code == status.HTTP_200_OK
        assert len(alice_msg_res.json()) >= 1
        assert any(m["nonce"] == "moment_reply" and m["message"] == r1_data["message"] for m in alice_msg_res.json())

        # Check conversation list preview in chat inbox
        alice_convs_res = alice_client.get("/api/v1/messaging/conversations/")
        assert alice_convs_res.status_code == status.HTTP_200_OK
        target_conv = next(c for c in alice_convs_res.json() if c["id"] == conv_id)
        assert "Replied to moment" in target_conv["last_message_preview"]

        # 5. List replies: Alice (owner) sees the reply
        alice_replies_res = alice_client.get(f"/api/v1/moments/{moment.id}/replies/")
        assert alice_replies_res.status_code == status.HTTP_200_OK
        assert alice_replies_res.json()["count"] == 1

        # Carol (has not replied) sees 0 replies
        carol_replies_res = carol_client.get(f"/api/v1/moments/{moment.id}/replies/")
        assert carol_replies_res.status_code == status.HTTP_200_OK
        assert carol_replies_res.json()["count"] == 0

        # Bob sees his reply
        bob_replies_res = bob_client.get(f"/api/v1/moments/{moment.id}/replies/")
        assert bob_replies_res.status_code == status.HTTP_200_OK
        assert bob_replies_res.json()["count"] == 1

        # 6. Carol cannot delete Bob's reply (403)
        r1_id = r1_data["id"]
        carol_del = carol_client.delete(f"/api/v1/moments/{moment.id}/replies/{r1_id}/")
        assert carol_del.status_code == status.HTTP_403_FORBIDDEN

        # 7. Bob can delete his own reply
        bob_del = bob_client.delete(f"/api/v1/moments/{moment.id}/replies/{r1_id}/")
        assert bob_del.status_code == status.HTTP_200_OK
        moment.refresh_from_db()
        assert moment.replies_count == 0
        assert bob_client.post(f"/api/v1/moments/{moment.id}/reply/",
                               {"message": "Retry"}, format="json").status_code == 400

    def test_reply_validation_errors(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        bob_client = _auth_client(bob)

        # Expired moment
        expired_moment = Story.objects.create(
            owner_type=StoryOwnerTypeEnum.USER,
            user=alice,
            media_url="https://cdn.manygym.com/alice_expired.jpg",
            media_type=MediaTypeEnum.PICTURE,
            privacy=StoryPrivacyEnum.PUBLIC,
            published_at=timezone.now() - timedelta(hours=30),
            expires_at=timezone.now() - timedelta(hours=10),
        )

        res_expired = bob_client.post(
            f"/api/v1/moments/{expired_moment.id}/reply/",
            data={"message": "Late reply"},
            format="json",
        )
        assert res_expired.status_code in (status.HTTP_400_BAD_REQUEST, status.HTTP_404_NOT_FOUND)

        # Active moment with empty message
        active_moment = Story.objects.create(
            owner_type=StoryOwnerTypeEnum.USER,
            user=alice,
            media_url="https://cdn.manygym.com/alice_active.jpg",
            media_type=MediaTypeEnum.PICTURE,
            privacy=StoryPrivacyEnum.PUBLIC,
        )
        res_empty = bob_client.post(
            f"/api/v1/moments/{active_moment.id}/reply/",
            data={"message": "    "},
            format="json",
        )
        assert res_empty.status_code == status.HTTP_400_BAD_REQUEST

    def test_moment_reactions_endpoints(self, story_users):
        alice = story_users["alice"]
        bob = story_users["bob"]
        bob_client = _auth_client(bob)

        moment = Story.objects.create(
            owner_type=StoryOwnerTypeEnum.USER,
            user=alice,
            media_url="https://cdn.manygym.com/alice_bench.jpg",
            media_type=MediaTypeEnum.PICTURE,
            privacy=StoryPrivacyEnum.PUBLIC,
        )

        # 1. Target shortcut /api/v1/reactions/moments/{id}/
        react_res = bob_client.post(
            f"/api/v1/reactions/moments/{moment.id}/",
            data={"reaction_code": "fire"},
            format="json",
        )
        assert react_res.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED)
        moment.refresh_from_db()
        assert moment.reactions_count == 1

        # Summary endpoint
        summary_res = bob_client.get(f"/api/v1/reactions/moments/{moment.id}/summary/")
        assert summary_res.status_code == status.HTTP_200_OK
        assert summary_res.json()["total_reactions"] == 1




@pytest.mark.django_db
def test_shared_moment_visibility_tracks_owner_audience(story_users):
    from types import SimpleNamespace
    from apps.messaging.rest_api.v1.serializers import EncryptedMessageSerializer
    from rest_framework.test import APIRequestFactory

    alice, bob, carol = (story_users[name] for name in ("alice", "bob", "carol"))
    owner, viewer = _auth_client(alice), _auth_client(bob)
    for follower in (bob, carol):
        UserFollow.objects.create(follower=follower, followed_user=alice)
    first, second = [Story.objects.create(user=alice, media_url="https://cdn.example/a.jpg") for _ in range(2)]
    container = f"/api/v1/moments/containers/{alice.pk}/"
    link = f"{container}{second.pk}/"
    assert [item["id"] for item in viewer.get(container).json()["moments"]] == [str(first.pk), str(second.pk)]
    assert viewer.get(f"/api/v1/moments/containers/{bob.pk}/{second.pk}/").status_code == 404
    request = APIRequestFactory().get("/")
    request.user = bob
    serializer = EncryptedMessageSerializer(context={"request": request})
    message = SimpleNamespace(is_encrypted=False, plaintext=f"http://testserver{link}")
    for mode, allowed in (("only_followers", True), ("except_followers", False)):
        assert owner.put("/api/v1/moments/audience/", {"mode": mode, "follower_ids": [str(bob.pk)]},
                         format="json").status_code == 200
        assert (viewer.get(link).status_code == 200) == allowed
        assert bool(viewer.get(container).json()["moments"]) == allowed
        assert (viewer.get(f"/api/v1/stories/{second.pk}/").status_code == 200) == allowed
        assert bool(serializer.get_moment_preview(message)) == allowed
        assert APIClient().get(link).status_code == 404

    invitations = "/api/v1/moments/collaborations/"
    payload = {"recipient_id": str(bob.pk), "moment_id": str(second.pk)}
    assert owner.post(invitations, payload, format="json").status_code == 201
    assert owner.post(invitations, payload, format="json").status_code == 200
    assert viewer.get(invitations).json()[0]["sender_id"] == str(alice.pk)
    assert viewer.get(link).status_code == 404
    assert _auth_client(carol).get(invitations).json() == []


@pytest.mark.django_db
def test_gym_profile_container_audience_and_collaborations(story_users):
    from types import SimpleNamespace
    from rest_framework.test import APIRequestFactory
    from apps.messaging.rest_api.v1.serializers import EncryptedMessageSerializer

    gym, owner, bob = (story_users[key] for key in ("gym", "gym_owner", "bob"))
    manager = _auth_client(owner, context_type=TokenContextType.GYM, gym=gym)
    viewer = _auth_client(bob)
    personal = _auth_client(owner)
    gym_moment = Story.objects.create(user=owner, gym=gym, owner_type="gym", media_url="/gym.jpg")
    personal_moment = Story.objects.create(user=bob, media_url="/user.jpg")
    container = f"/api/v1/moments/containers/gyms/{gym.pk}/"
    link = f"{container}{gym_moment.pk}/"
    existing = viewer.get(container).json()["moments"]
    assert [m["id"] for m in existing] == [str(gym_moment.pk)]
    assert existing[0]["moment_url"].endswith(link)
    GymFollow.objects.get_or_create(user=bob, gym=gym)
    request = APIRequestFactory().get("/")
    request.user = bob
    preview = EncryptedMessageSerializer(context={"request": request})
    msg = SimpleNamespace(is_encrypted=False, plaintext=link)
    audience = "/api/v1/moments/audience/"
    for mode, selected, visible in (("everyone", [], True), ("followers", [], True),
                                    ("only_followers", [str(bob.pk)], True), ("except_followers", [str(bob.pk)], False)):
        assert manager.put(audience, {"mode": mode, "follower_ids": selected}, format="json").status_code == 200
        assert (viewer.get(link).status_code == 200) == visible
        assert (viewer.get(f"/api/v1/stories/{gym_moment.pk}/").status_code == 200) == visible
        assert bool(preview.get_moment_preview(msg)) == visible
        assert (APIClient().get(link).status_code == 200) == (mode == "everyone")
    assert personal.get(audience).json()["mode"] == "everyone"
    assert viewer.get(container + str(personal_moment.pk) + "/").status_code == 404
    invites = "/api/v1/moments/collaborations/"
    assert manager.post(invites, {"moment_id": str(gym_moment.pk), "recipient_id": str(bob.pk)}, format="json").status_code == 201
    assert viewer.post(invites, {"moment_id": str(personal_moment.pk), "recipient_type": "gym",
                                 "recipient_id": str(gym.pk)}, format="json").status_code == 201
    assert {row["sender_type"] for row in manager.get(invites).json()} == {"gym", "user"}
    assert personal.get(invites).json() == []


@pytest.mark.django_db
def test_post_to_moment_share_enforces_original_post_privacy_while_moment_share_stays_public_only(story_users):
    from types import SimpleNamespace
    from rest_framework.test import APIRequestFactory
    from apps.messaging.rest_api.v1.serializers import EncryptedMessageSerializer
    from apps.users.models import UserFollow
    from common.enums import PostOwnerTypeEnum

    alice, bob, carol = (story_users[k] for k in ("alice", "bob", "carol"))
    UserFollow.objects.create(follower=bob, followed_user=alice)
    UserFollow.objects.create(follower=carol, followed_user=alice)

    # 1. Non-public Moment (MomentAudience only_followers) still cannot be shared via source_story_id
    alice_client = _auth_client(alice)
    bob_client = _auth_client(bob)
    carol_client = _auth_client(carol)
    assert alice_client.put(
        "/api/v1/moments/audience/",
        {"mode": "only_followers", "follower_ids": [str(bob.pk)]},
        format="json",
    ).status_code == 200
    restricted_moment = alice_client.post(
        "/api/v1/moments/",
        {"media_url": "https://cdn.example.com/private_moment.jpg"},
        format="json",
    )
    assert restricted_moment.status_code == 201
    assert bob_client.post(
        "/api/v1/moments/",
        {"source_story_id": restricted_moment.data["id"]},
        format="json",
    ).status_code == 404

    # 2. Post-to-Moment share strictly follows original post's privacy (only_followers=[bob])
    post = create_post(
        author_user=alice,
        owner_type=PostOwnerTypeEnum.USER,
        content_text="Bob-only post",
        privacy=PostPrivacyEnum.ONLY_FOLLOWERS,
        media_files=[_make_image("bob_only.png", fmt="PNG")],
        follower_ids=[bob.id],
    )
    shared = bob_client.post(
        "/api/v1/moments/",
        {"source_post_id": str(post.id), "privacy": "public", "caption": "Publicly shared"},
        format="json",
    )
    assert shared.status_code == 201
    assert shared.data["privacy"] == "public"
    mid = shared.data["id"]
    link = f"/api/v1/moments/containers/{bob.pk}/{mid}/"

    assert alice_client.get(f"/api/v1/moments/{mid}/").status_code == 200
    assert bob_client.get(f"/api/v1/moments/{mid}/").status_code == 200
    assert carol_client.get(f"/api/v1/moments/{mid}/").status_code == 403
    assert carol_client.post(f"/api/v1/moments/{mid}/reply/", {"message": "Hey"}, format="json").status_code == 403
    assert mid not in [m["id"] for m in carol_client.get(f"/api/v1/moments/containers/{bob.pk}/").data["moments"]]

    req = APIRequestFactory().get("/")
    req.user = carol
    preview = EncryptedMessageSerializer(context={"request": req}).get_moment_preview(
        SimpleNamespace(is_encrypted=False, plaintext=f"http://testserver{link}")
    )
    assert preview is None
    req.user = alice
    assert EncryptedMessageSerializer(context={"request": req}).get_moment_preview(
        SimpleNamespace(is_encrypted=False, plaintext=f"http://testserver{link}")
    ) is not None

@pytest.mark.django_db
def test_individual_moment_selected_followers(story_users):
    alice, bob, carol = (story_users[name] for name in ("alice", "bob", "carol"))
    UserFollow.objects.create(follower=bob, followed_user=alice)
    UserFollow.objects.create(follower=carol, followed_user=alice)
    owner = _auth_client(alice)
    response = owner.post("/api/v1/moments/", {
        "media_url": "https://cdn.example.com/photo.jpg", "privacy": "only_followers",
        "follower_ids": [str(bob.pk)],
    }, format="json")
    assert response.status_code == 201, response.content
    moment_id = response.json()["id"]
    for client, allowed in ((_auth_client(bob), True), (_auth_client(carol), False), (APIClient(), False)):
        ids = [item["id"] for item in client.get("/api/v1/moments/").json()["results"]]
        assert (moment_id in ids) == allowed
        assert (client.get(f"/api/v1/stories/{moment_id}/").status_code == 200) == allowed
    UserFollow.objects.filter(follower=bob, followed_user=alice).delete()
    assert _auth_client(bob).get(f"/api/v1/stories/{moment_id}/").status_code != 200
