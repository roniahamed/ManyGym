from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.gyms.models import Gym, GymBlockedUser, GymFollow
from apps.stories.permissions import check_story_creation_permission, resolve_story_owner_context
from apps.stories.models import MomentAudience, MomentCollaboration
from apps.stories.rest_api.v1.serializers import StorySerializer
from apps.stories.selectors import list_active_stories
from apps.users.models import User, UserBlockedUser, UserFollow


class ContainerView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, user_id=None, gym_id=None, story_id=None):
        owner_model = Gym if gym_id else User
        get_object_or_404(owner_model.objects.only("id"), pk=gym_id or user_id)
        stories = list_active_stories(request.user, user_id=user_id, gym_id=gym_id)
        context = {"request": request}
        if story_id:
            story = get_object_or_404(stories, pk=story_id)
            return Response(StorySerializer(story, context=context).data)
        return Response({
            "user_id": user_id,
            "gym_id": gym_id,
            "container_url": request.build_absolute_uri(request.path),
            "moments": StorySerializer(stories.order_by("published_at", "id"), many=True, context=context).data,
        })


class AudienceInput(serializers.Serializer):
    mode = serializers.ChoiceField(choices=MomentAudience.Mode.choices)
    follower_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


def managed_gym(request):
    owner_type, gym = resolve_story_owner_context(request)
    check_story_creation_permission(request.user, owner_type, gym)
    return gym


class AudienceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        gym = managed_gym(request)
        audience = MomentAudience.objects.filter(gym=gym).first() if gym else MomentAudience.objects.filter(owner=request.user).first()
        return Response({
            "mode": audience.mode if audience else MomentAudience.Mode.EVERYONE,
            "follower_ids": list(audience.selected.values_list("pk", flat=True)) if audience else [],
        })

    @transaction.atomic
    def put(self, request):
        payload = AudienceInput(data=request.data)
        payload.is_valid(raise_exception=True)
        mode = payload.validated_data["mode"]
        ids = set(payload.validated_data["follower_ids"])
        if ids and mode not in (MomentAudience.Mode.EXCEPT, MomentAudience.Mode.ONLY):
            raise serializers.ValidationError({"follower_ids": "This mode has no follower selection."})
        gym = managed_gym(request)
        followers = (GymFollow.objects.filter(gym=gym, user_id__in=ids) if gym else
                     UserFollow.objects.filter(followed_user=request.user, follower_id__in=ids))
        if ids and followers.count() != len(ids):
            raise serializers.ValidationError({"follower_ids": "Select current followers only."})
        audience, _ = MomentAudience.objects.update_or_create(owner=None if gym else request.user, gym=gym, defaults={"mode": mode})
        audience.selected.set(ids)
        return self.get(request)


class InvitationInput(serializers.Serializer):
    moment_id = serializers.UUIDField()
    recipient_id = serializers.UUIDField()
    recipient_type = serializers.ChoiceField(choices=("user", "gym"), default="user")


class CollaborationView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        gym = managed_gym(request)
        visible = (Q(story__gym=gym) | Q(recipient_gym=gym) if gym else
                   Q(story__gym__isnull=True, story__user=request.user) | Q(recipient=request.user))
        invitations = MomentCollaboration.objects.filter(visible).select_related("story").order_by("-created_at")
        return Response([{
            "id": invite.pk, "moment_id": invite.story_id,
            "sender_type": invite.story.owner_type, "sender_id": invite.story.gym_id or invite.story.user_id,
            "recipient_type": "gym" if invite.recipient_gym_id else "user",
            "recipient_id": invite.recipient_gym_id or invite.recipient_id,
            "created_at": invite.created_at,
        } for invite in invitations])

    def post(self, request):
        payload = InvitationInput(data=request.data)
        payload.is_valid(raise_exception=True)
        gym = managed_gym(request)
        active = list_active_stories(request.user, gym_id=gym.pk if gym else None,
                                     user_id=None if gym else request.user.pk)
        story = get_object_or_404(active, pk=payload.validated_data["moment_id"])
        target_id = payload.validated_data["recipient_id"]
        if payload.validated_data["recipient_type"] == "gym":
            target = get_object_or_404(Gym, pk=target_id)
            forbidden = target == gym or GymBlockedUser.objects.filter(gym=target, user=request.user).exists()
            recipient = {"recipient_gym": target}
        else:
            target = get_object_or_404(User, pk=target_id)
            forbidden = target == request.user or UserBlockedUser.objects.filter(
                Q(blocker=request.user, blocked_user=target) | Q(blocker=target, blocked_user=request.user)
            ).exists()
            if gym and GymBlockedUser.objects.filter(gym=gym, user=target).exists():
                forbidden = True
            recipient = {"recipient": target}
        if forbidden:
            raise serializers.ValidationError({"recipient_id": "Cannot invite this profile."})
        invitation, created = MomentCollaboration.objects.get_or_create(story=story, **recipient)
        return Response({"id": invitation.pk}, status=201 if created else 200)
