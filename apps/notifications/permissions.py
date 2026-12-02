from rest_framework.permissions import BasePermission


class IsNotificationRecipient(BasePermission):
    """
    Ensures that only the recipient user can access/mutate the notification.
    """

    def has_object_permission(self, request, view, obj):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False

        return obj.recipient_id == user.id
