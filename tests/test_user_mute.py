import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.notifications.models import Notification
from apps.posts.models import GymPost
from apps.posts.selectors import list_gym_feed
from apps.stories.models import Story
from apps.stories.selectors.story_selectors import list_active_stories
from apps.users.models import User


@pytest.mark.django_db
def test_private_independent_mutes():
    viewer = User.objects.create_user("viewer@example.com")
    author = User.objects.create_user("author@example.com")
    post = GymPost.objects.create(owner_type="user", author_user=author, privacy="public")
    moment = Story.objects.create(user=author, privacy="public")
    client = APIClient()
    client.force_authenticate(viewer)
    url = reverse("user-mute", args=[author.pk])
    notifications = Notification.objects.count()

    assert client.get(url).data == {"posts": False, "moments": False}
    for changes, posts, moments in [
        ({"posts": True}, True, False),
        ({"moments": True}, True, True),
        ({"posts": False}, False, True),
        ({"moments": False}, False, False),
    ]:
        response = client.patch(url, changes, format="json")
        assert response.status_code == 200
        assert response.data == {"posts": posts, "moments": moments}
        assert list_gym_feed(requesting_user=viewer).filter(pk=post.pk).exists() == (not posts)
        assert list_active_stories(viewer).filter(pk=moment.pk).exists() == (not moments)
        assert list_active_stories(author).filter(pk=moment.pk).exists()
        assert list_gym_feed(requesting_user=author).filter(pk=post.pk).exists()

    assert Notification.objects.count() == notifications
