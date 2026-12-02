from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.notifications.services import send_notification
from apps.posts.models import PostMentionRequest
from apps.posts.selectors import get_post_detail_by_id
from apps.users.models import User


class MentionInput(serializers.Serializer):
    user_id = serializers.UUIDField()


class PostMentionsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, post_id):
        post = get_post_detail_by_id(post_id, requesting_user=request.user)
        mentions = post.mention_requests.filter(status="approved")
        return Response(list(mentions.values("id", "recipient_id")))

    @transaction.atomic
    def post(self, request, post_id):
        post = get_post_detail_by_id(post_id, requesting_user=request.user)
        if post.author_user_id != request.user.pk:
            raise PermissionDenied()
        data = MentionInput(data=request.data)
        data.is_valid(raise_exception=True)
        recipient = get_object_or_404(User, pk=data.validated_data["user_id"], is_active=True)
        if recipient == request.user:
            raise ValidationError("Choose another user.")
        get_post_detail_by_id(post_id, requesting_user=recipient)
        mention, created = PostMentionRequest.objects.get_or_create(post=post, recipient=recipient)
        if created:
            send_notification(recipient, "mention_requested", "Post mention request",
                              "You were asked to approve a mention.", actor=request.user,
                              target_type="mention_request", target_id=mention.pk,
                              action_url=f"/api/v1/posts/{post.pk}/", event_key=f"mention_requested:{mention.pk}")
        return Response({"id": mention.pk, "status": mention.status}, status=201 if created else 200)


class MentionDecisionView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, request_id, decision):
        mention = get_object_or_404(PostMentionRequest.objects.select_for_update(),
                                    pk=request_id, recipient=request.user)
        if mention.status != "pending":
            return Response({"status": mention.status}, status=409)
        if decision == "approved":
            get_post_detail_by_id(mention.post_id, requesting_user=request.user)
        mention.status = decision
        mention.save(update_fields=["status"])
        return Response({"id": mention.pk, "status": mention.status})
