from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.models import User, UserMute


class UserMuteSerializer(serializers.Serializer):
    posts = serializers.BooleanField()
    moments = serializers.BooleanField()


class UserMuteView(APIView):
    permission_classes = [IsAuthenticated]

    def get_target(self, request, user_id):
        if request.user.pk == user_id:
            raise serializers.ValidationError("Choose another user to mute.")
        return get_object_or_404(User, pk=user_id, is_active=True)

    @extend_schema(responses=UserMuteSerializer)
    def get(self, request, user_id):
        target = self.get_target(request, user_id)
        preference = request.user.mute_preferences.filter(target=target).first()
        return Response(UserMuteSerializer(preference or UserMute()).data)

    @extend_schema(request=UserMuteSerializer, responses=UserMuteSerializer)
    def patch(self, request, user_id):
        target = self.get_target(request, user_id)
        serializer = UserMuteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data or set(request.data) - set(serializer.fields):
            raise serializers.ValidationError("Supply posts, moments, or both.")
        preference, _ = UserMute.objects.update_or_create(
            viewer=request.user, target=target, defaults=serializer.validated_data
        )
        return Response(UserMuteSerializer(preference).data)
