from datetime import datetime, timezone

import pytest
from rest_framework.test import APIClient

from apps.notifications.models import Notification
from apps.notifications.services import send_notification
from apps.posts.services import create_post
from apps.users.models import User


@pytest.fixture
def users(db):
    return [User.objects.create_user(email=f"{name}@example.test", first_name=name) for name in ("Sara", "Ari", "Jo")]


def client(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


def test_late_likes_retry_read_versions_and_cursor(users):
    sara, ari, jo = users
    api = client(jo)
    base = "/api/v1/notifications/"

    def like(actor, key, hour, day=2):
        return send_notification(jo, "post_liked", "Like", "Like", actor=actor, target_type="post",
                                 target_id="post-1", event_key=key, send_push=False,
                                 occurred_at=datetime(2026, 12, day, hour, tzinfo=timezone.utc))

    latest = like(sara, "like-1", 10)
    read_url = f"{base}{latest.id}/read/"
    assert api.patch(read_url, {"version": 1}, format="json").data["is_read"]
    like(ari, "like-2", 8)
    like(ari, "like-2", 8)
    result = api.patch(read_url, {"version": 1}, format="json").data
    assert (result["version"], result["actor_count"], result["is_read"]) == (2, 2, False)
    assert result["title"] == "Sara and 1 other liked your post"
    assert api.get(base + "unread-count/").data["unread_count"] == 1
    like(sara, "like-3", 1, day=3)
    first = api.get(base, {"cursor": "", "page_size": 1}).data
    second = api.get(base, {"cursor": first["next_cursor"], "page_size": 1}).data
    assert second["results"][0]["id"] == str(latest.id)
    assert api.patch(read_url, {"version": 2}, format="json").data["is_read"]


def test_preference_suppresses_feed_and_keeps_email(users, django_capture_on_commit_callbacks, mailoutbox):
    sara, _, jo = users
    api = client(jo)
    url = "/api/v1/notifications/preferences/"
    for channel, enabled in (("in_app", False), ("email", True)):
        assert api.patch(url, {"category": "follows", "channel": channel, "enabled": enabled},
                         format="json").status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(2):
            send_notification(jo, "follow_requested", "Follow request", "New request", actor=sara,
                              event_key="follow:1", send_push=False)
    assert not Notification.objects.filter(recipient=jo).exists()
    assert len(mailoutbox) == 1


def test_mention_actions_use_source_status(users):
    sara, ari, jo = users
    post = create_post(author_user=sara, content_text="Training", privacy="public")
    url = f"/api/v1/posts/{post.pk}/mentions/"
    assert client(sara).post(url, {"user_id": str(jo.pk)}, format="json").status_code == 201
    api = client(jo)
    base = "/api/v1/notifications/"
    item = api.get(base).data["results"][0]
    assert item["request_status"] == "pending"
    assert client(ari).post(item["actions"]["approve"]).status_code == 404
    assert api.post(item["actions"]["approve"]).status_code == 200
    detail = api.get(base + item["id"] + "/").data
    assert detail["request_status"] == "approved" and detail["actions"] == {}
    assert api.get(url).data[0]["recipient_id"] == jo.pk


def test_join_request_fans_out_and_decision_reaches_other_reviewer(users):
    from apps.access_control.models import GymStaffAssignment, Permission, Role
    from apps.gyms.models import Gym, GymSetting
    from apps.members.services.request_services import create_member_request, reject_member_request

    owner, reviewer, applicant = users
    gym = Gym.objects.create(name="Studio", owner_user=owner)
    GymSetting.objects.create(gym=gym, who_can_send_joining_request="everyone")
    role = Role.objects.create(gym=gym, name="Reviewer", slug="reviewer")
    permission, _ = Permission.objects.get_or_create(scope_code="members:edit", defaults={"name": "Edit", "topic": "Members"})
    role.permissions.add(permission)
    GymStaffAssignment.objects.create(gym=gym, user=reviewer, role=role, status="active")
    result = create_member_request(applicant, gym.pk)
    rows = Notification.objects.filter(target_id=result["request_id"], notification_type="member_request")
    assert set(rows.values_list("recipient_id", flat=True)) == {owner.pk, reviewer.pk}
    reject_member_request(request_id=result["request_id"], gym=gym, reviewer=owner)
    item = client(reviewer).get("/api/v1/notifications/").data["results"][0]
    assert item["request_status"] == "rejected" and item["actions"] == {}


def test_assignment_links_open_for_member(users):
    from django.utils import timezone as django_timezone
    from apps.diet_plans.models import DietPlan
    from apps.diet_plans.services.assignment_services import assign_diet_plan_to_member
    from apps.gyms.models import Gym
    from apps.members.models import Member
    from apps.routines.services.assignment_services import assign_routine_to_member

    owner, member_user, other = users
    gym = Gym.objects.create(owner_user=owner, name="Studio")
    member = Member.objects.create(gym=gym, user=member_user, email=member_user.email, joining_status="joined")
    routine = assign_routine_to_member(gym, member, routine_name="Week 1")
    plan = DietPlan.objects.create(gym=gym, name="Meal plan", published_at=django_timezone.now())
    diet = assign_diet_plan_to_member(gym, member, plan)
    for assignment in (routine, diet):
        item = Notification.objects.get(recipient=member_user, target_id=assignment.pk)
        assert client(member_user).get(item.action_url).status_code == 200
        assert client(other).get(item.action_url).status_code in (403, 404)


@pytest.mark.django_db(transaction=True)
def test_concurrent_likes_deduplicate_per_recipient():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from unittest.mock import patch
    from django.db import connections

    author = User.objects.create_user(email="author@example.test")
    actor = User.objects.create_user(email="actor@example.test")
    gate = Barrier(3)

    def publish(key):
        try:
            gate.wait(timeout=10)
            send_notification(author, "post_liked", "Like", "Like", actor=actor, target_type="post",
                              target_id="post-2", event_key=key, send_push=False)
        finally:
            connections.close_all()

    with patch("apps.notifications.services.notification_services._dispatch_realtime_broadcast_safely"):
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(publish, ["like-a", "like-b", "like-a"]))
    item = Notification.objects.get(recipient=author)
    assert item.version == item.events.count() == 2


def test_recipient_constraint_rejects_cross_recipient_event(users):
    from django.db import IntegrityError, connection, transaction
    from apps.notifications.models import NotificationEvent

    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL composite foreign key")
    sara, ari, _ = users
    item = send_notification(sara, "system", "Update", "Update", send_push=False)
    with pytest.raises(IntegrityError), transaction.atomic():
        NotificationEvent.objects.create(notification=item, recipient=ari, event_key="wrong-recipient")
        connection.check_constraints()


def test_post_like_route_and_repeated_follow_requests(users):
    from apps.posts.services import create_post
    from apps.reactions.services import seed_default_reaction_items, toggle_or_set_reaction
    from apps.users.services.social_services import follow_user, reject_follow_request

    author, first, second = users
    seed_default_reaction_items()
    post = create_post(author_user=author, content_text="Test", privacy="public")
    for actor in (first, second):
        toggle_or_set_reaction(actor_user=actor, post_id=post.pk, reaction_code="like")
    item = Notification.objects.get(recipient=author)
    assert item.notification_type == "post_liked" and item.version == 2
    settings = author.get_settings()
    settings.require_follow_approval = True
    settings.save()
    old, _ = follow_user(first, author)
    reject_follow_request(author, old.pk)
    new, _ = follow_user(first, author)
    assert new.pk != old.pk
    result = client(author).get("/api/v1/notifications/", {"type": "follow_requested"}).data
    assert [entry["request_status"] for entry in result["results"]] == ["pending", "rejected"]
