import io
import uuid
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status
from rest_framework.test import APIClient

from apps.users.models import User, UserProfile, UserBlockedUser, UserFollow
from apps.authentication.services import issue_context_token
from common.enums import TokenContextType


def _make_image_file(name="photo.png", color=(255, 0, 0), size=(200, 200)):
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


def _auth_client(user):
    tokens = issue_context_token(user=user, context_type=TokenContextType.PERSONAL)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    return client


@pytest.fixture
def alice(db):
    user = User.objects.create_user(
        email=f"alice_media_{uuid.uuid4().hex[:6]}@example.com",
        password="Password123!",
        first_name="Alice",
        last_name="Media",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=user)
    user.get_settings()
    return user


@pytest.fixture
def bob(db):
    user = User.objects.create_user(
        email=f"bob_media_{uuid.uuid4().hex[:6]}@example.com",
        password="Password123!",
        first_name="Bob",
        last_name="Viewer",
        is_verified=True,
    )
    UserProfile.objects.get_or_create(user=user)
    user.get_settings()
    return user


@pytest.mark.django_db
class TestUserProfilePictureAndCoverPhoto:
    """Tests POST, PATCH, GET (own & public), and DELETE for User profile picture and cover photo."""

    def test_upload_and_get_profile_picture_and_cover_photo_via_media_endpoint(self, alice, bob):
        alice_client = _auth_client(alice)
        bob_client = _auth_client(bob)

        # 1. POST multipart files for both profile_picture (avatar) and cover_photo
        res = alice_client.post(
            "/api/v1/users/profile/media/",
            {
                "profile_picture": _make_image_file("avatar.png", color=(10, 120, 200)),
                "cover_photo": _make_image_file("cover.png", color=(40, 200, 90), size=(800, 450)),
            },
            format="multipart",
        )
        assert res.status_code == status.HTTP_200_OK
        assert res.data["avatar_url"].endswith(".webp")
        assert res.data["profile_picture_url"] == res.data["avatar_url"]
        assert res.data["cover_photo_url"].endswith(".webp")
        assert res.data["avatar_url"].startswith("http")
        assert res.data["cover_photo_url"].startswith("http")

        # 2. GET own media via /users/me/media/ and /users/me/ and /users/profile/about/
        me_media = alice_client.get("/api/v1/users/me/media/")
        assert me_media.status_code == status.HTTP_200_OK
        assert me_media.data["avatar_url"] == res.data["avatar_url"]
        assert me_media.data["cover_photo_url"] == res.data["cover_photo_url"]

        me_res = alice_client.get("/api/v1/users/me/")
        assert me_res.status_code == status.HTTP_200_OK
        assert me_res.data["user"]["profile"]["avatar_url"] == res.data["avatar_url"]
        assert me_res.data["user"]["profile"]["cover_photo_url"] == res.data["cover_photo_url"]

        about_res = alice_client.get("/api/v1/users/profile/about/")
        assert about_res.status_code == status.HTTP_200_OK
        assert about_res.data["avatar_url"] == res.data["avatar_url"]
        assert about_res.data["cover_photo_url"] == res.data["cover_photo_url"]

        # 3. GET public user's media & about by Bob
        pub_media = bob_client.get(f"/api/v1/users/{alice.id}/profile/media/")
        assert pub_media.status_code == status.HTTP_200_OK
        assert pub_media.data["avatar_url"] == res.data["avatar_url"]
        assert pub_media.data["cover_photo_url"] == res.data["cover_photo_url"]

        pub_about = bob_client.get(f"/api/v1/users/{alice.id}/profile/about/")
        assert pub_about.status_code == status.HTTP_200_OK
        assert pub_about.data["cover_photo_url"] == res.data["cover_photo_url"]

        # 4. DELETE cover_photo only, keeping avatar_url intact
        del_cover = alice_client.delete("/api/v1/users/profile/media/?type=cover_photo")
        assert del_cover.status_code == status.HTTP_200_OK
        assert del_cover.data["cover_photo_url"] is None
        assert del_cover.data["avatar_url"] is not None

    def test_upload_via_me_patch_and_about_patch(self, alice):
        alice_client = _auth_client(alice)

        # PATCH /users/me/ with cover_photo file + avatar_url
        res = alice_client.patch(
            "/api/v1/users/me/",
            {
                "cover_photo": _make_image_file("banner.png", size=(600, 300)),
                "avatar_url": "https://cdn.manygym.com/avatars/custom.webp",
            },
            format="multipart",
        )
        assert res.status_code == status.HTTP_200_OK
        assert res.data["user"]["profile"]["avatar_url"] == "https://cdn.manygym.com/avatars/custom.webp"
        assert res.data["user"]["profile"]["cover_photo_url"].endswith(".webp")

        # PATCH /users/profile/about/ with cover_photo_url
        about_patch = alice_client.patch(
            "/api/v1/users/profile/about/",
            {"cover_photo_url": "https://cdn.manygym.com/covers/updated.webp"},
            format="json",
        )
        assert about_patch.status_code == status.HTTP_200_OK
        assert about_patch.data["cover_photo_url"] == "https://cdn.manygym.com/covers/updated.webp"

    def test_public_media_privacy_and_validation(self, alice, bob):
        alice_client = _auth_client(alice)
        bob_client = _auth_client(bob)

        # Reject invalid image extension
        bad_file = SimpleUploadedFile("virus.exe", b"not-an-image", content_type="application/octet-stream")
        bad_res = alice_client.post("/api/v1/users/profile/media/", {"cover_photo": bad_file}, format="multipart")
        assert bad_res.status_code == status.HTTP_400_BAD_REQUEST

        # Empty media body returns 400
        empty_res = alice_client.post("/api/v1/users/profile/media/", {}, format="json")
        assert empty_res.status_code == status.HTTP_400_BAD_REQUEST

        # Private profile blocks non-followers from GET /<id>/profile/media/
        alice.profile.is_private = True
        alice.profile.save()
        assert bob_client.get(f"/api/v1/users/{alice.id}/profile/media/").status_code == status.HTTP_403_FORBIDDEN

        # Follower can view private user's media unless blocked
        UserFollow.objects.create(follower=bob, followed_user=alice)
        assert bob_client.get(f"/api/v1/users/{alice.id}/profile/media/").status_code == status.HTTP_200_OK

        UserBlockedUser.objects.create(blocker=alice, blocked_user=bob)
        assert bob_client.get(f"/api/v1/users/{alice.id}/profile/media/").status_code == status.HTTP_404_NOT_FOUND
