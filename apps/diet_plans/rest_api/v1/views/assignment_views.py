import uuid
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.diet_plans.models import DietPlan
from apps.diet_plans.selectors import (
    get_member_diet_plan_assignment_by_id,
    list_member_diet_plan_assignments,
)
from apps.diet_plans.services import (
    assign_diet_plan_to_member,
    end_member_diet_plan_assignment,
)
from apps.diet_plans.rest_api.v1.serializers import (
    MemberDietPlanAssignSerializer,
    MemberDietPlanAssignmentDetailSerializer,
    MemberDietPlanEndSerializer,
)
from apps.diet_plans.rest_api.v1.views.base_views import (
    check_diet_plan_permission,
    resolve_diet_plan_gym,
)
from apps.members.models import Member
from common.exceptions import ResourceNotFoundError
from common.serializers import ErrorDetailSerializer


class MemberDietPlanListView(APIView):
    """
    List diet plan assignments (active and historical) for a gym member.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Member Diet Plans"],
        summary="List Member Diet Plan Assignments",
        description="Retrieves current active and historical diet plan assignments for a gym member.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name="active_only", type=bool, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: MemberDietPlanAssignmentDetailSerializer(many=True),
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
        },
    )
    def get(self, request, member_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:read", "members:read"])

        active_only_raw = (request.query_params.get("active_only") or "").strip().lower()
        active_only = active_only_raw in {"1", "true", "yes"}

        assignments = list_member_diet_plan_assignments(
            gym=gym,
            member_id=member_id,
            active_only=active_only,
        )
        serializer = MemberDietPlanAssignmentDetailSerializer(assignments, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class MemberDietPlanAssignView(APIView):
    """
    Assign a published gym diet plan to a gym membership (`members.Member`).
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Member Diet Plans"],
        summary="Assign Diet Plan to Member",
        description="Assigns a published diet plan to a gym membership, ending any current assignment when the replacement begins.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        request=MemberDietPlanAssignSerializer,
        responses={
            201: MemberDietPlanAssignmentDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
            409: ErrorDetailSerializer,
        },
    )
    def post(self, request, member_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:assign", "routines:manage"])

        try:
            member = Member.objects.get(id=member_id, gym=gym)
        except Member.DoesNotExist:
            raise ResourceNotFoundError("Member not found.")

        serializer = MemberDietPlanAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            diet_plan = DietPlan.objects.get(id=data["diet_plan_id"])
        except DietPlan.DoesNotExist:
            raise ResourceNotFoundError("Diet plan not found.")

        assignment = assign_diet_plan_to_member(
            gym=gym,
            gym_membership=member,
            diet_plan=diet_plan,
            assigned_by_user=request.user,
            starts_on=data.get("starts_on"),
            ends_on=data.get("ends_on"),
            notes=data.get("notes"),
        )

        detail = get_member_diet_plan_assignment_by_id(
            gym=gym,
            member_id=member.id,
            assignment_id=assignment.id,
        )
        return Response(MemberDietPlanAssignmentDetailSerializer(detail).data, status=status.HTTP_201_CREATED)


class MemberDietPlanDetailView(APIView):
    """
    Retrieve a specific member diet plan assignment with full structured meal schedule.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Member Diet Plans"],
        summary="Get Member Diet Plan Assignment",
        description="Retrieves a specific diet plan assignment for a member with full days, meals, and items.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: MemberDietPlanAssignmentDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
        },
    )
    def get(self, request, member_id: uuid.UUID, assignment_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:read", "members:read"])

        assignment = get_member_diet_plan_assignment_by_id(
            gym=gym,
            member_id=member_id,
            assignment_id=assignment_id,
        )
        return Response(MemberDietPlanAssignmentDetailSerializer(assignment).data, status=status.HTTP_200_OK)


class MemberDietPlanEndView(APIView):
    """
    Ends a member's diet plan assignment early (`ended_at`).
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Member Diet Plans"],
        summary="End Member Diet Plan Assignment",
        description="Stops an ongoing or scheduled member diet plan assignment by setting `ended_at`.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        request=MemberDietPlanEndSerializer,
        responses={
            200: MemberDietPlanAssignmentDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
            409: ErrorDetailSerializer,
        },
    )
    def post(self, request, member_id: uuid.UUID, assignment_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:assign", "routines:manage"])

        assignment = get_member_diet_plan_assignment_by_id(
            gym=gym,
            member_id=member_id,
            assignment_id=assignment_id,
        )

        serializer = MemberDietPlanEndSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        ends_on = serializer.validated_data.get("ends_on")

        end_member_diet_plan_assignment(assignment=assignment, ends_on=ends_on)

        updated = get_member_diet_plan_assignment_by_id(
            gym=gym,
            member_id=member_id,
            assignment_id=assignment_id,
        )
        return Response(MemberDietPlanAssignmentDetailSerializer(updated).data, status=status.HTTP_200_OK)
