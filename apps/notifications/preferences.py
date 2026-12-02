from apps.notifications.models import NotificationPreference

CHANNEL_DEFAULTS = {"in_app": True, "push": True, "email": False}
CATEGORIES = {
    "post_activity": {"reaction", "post_liked", "comment", "comment_reply", "post_shared", "story_shared"},
    "follows": {"follow", "follow_requested"},
    "mentions": {"mention_requested"},
    "assignments": {"workout_assigned", "diet_assigned"},
    "gym_activity": {"new_enquiry", "membership_expiring", "membership_expired", "member_invitation", "gym_invite", "member_request", "member_request_accepted", "member_request_rejected"},
    "system": {"system"},
}


def channels_for(user, notification_type):
    category = next(key for key, types in CATEGORIES.items() if notification_type in types)
    overrides = NotificationPreference.objects.filter(user=user, category=category)
    return {**CHANNEL_DEFAULTS, **dict(overrides.values_list("channel", "enabled"))}
