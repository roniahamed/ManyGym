from rest_framework import serializers

from apps.diet_plans.models import MemberDietPlanAssignment
from apps.diet_plans.rest_api.v1.serializers.base_serializers import StrictCharField
from apps.diet_plans.rest_api.v1.serializers.plan_serializers import DietPlanDaySerializer


class MemberDietPlanAssignmentListSerializer(serializers.ModelSerializer):
    gym_id = serializers.UUIDField(source="gym_membership.gym_id", read_only=True)
    gym_name = serializers.CharField(source="gym_membership.gym.name", read_only=True)
    gym_membership_id = serializers.UUIDField(read_only=True)
    member_name = serializers.CharField(source="gym_membership.full_name", read_only=True)
    diet_plan_id = serializers.UUIDField(read_only=True)
    diet_plan_name = serializers.CharField(source="diet_plan.name", read_only=True)
    diet_plan_description = serializers.CharField(source="diet_plan.description", read_only=True)
    diet_plan_published_at = serializers.DateTimeField(source="diet_plan.published_at", read_only=True)
    assigned_by_user_id = serializers.UUIDField(read_only=True, allow_null=True)
    assigned_by_user_name = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = MemberDietPlanAssignment
        fields = [
            "id",
            "gym_id",
            "gym_name",
            "gym_membership_id",
            "member_name",
            "diet_plan_id",
            "diet_plan_name",
            "diet_plan_description",
            "diet_plan_published_at",
            "assigned_by_user_id",
            "assigned_by_user_name",
            "starts_on",
            "ends_on",
            "ended_at",
            "is_active",
            "notes",
            "created_at",
        ]

    def get_assigned_by_user_name(self, obj) -> str | None:
        if obj.assigned_by_user:
            u = obj.assigned_by_user
            return f"{u.first_name} {u.last_name}".strip() or u.email
        return None


class MemberDietPlanAssignmentDetailSerializer(MemberDietPlanAssignmentListSerializer):
    days = DietPlanDaySerializer(source="diet_plan.days", many=True, read_only=True)

    class Meta(MemberDietPlanAssignmentListSerializer.Meta):
        fields = MemberDietPlanAssignmentListSerializer.Meta.fields + ["days"]


class MemberDietPlanAssignSerializer(serializers.Serializer):
    diet_plan_id = serializers.UUIDField(required=True)
    starts_on = serializers.DateField(required=False)
    ends_on = serializers.DateField(required=False, allow_null=True)
    notes = StrictCharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        starts_on = attrs.get("starts_on")
        ends_on = attrs.get("ends_on")
        if starts_on and ends_on and ends_on < starts_on:
            raise serializers.ValidationError({"ends_on": "ends_on cannot be earlier than starts_on."})
        return attrs


class MemberDietPlanEndSerializer(serializers.Serializer):
    ends_on = serializers.DateField(required=False, allow_null=True)
