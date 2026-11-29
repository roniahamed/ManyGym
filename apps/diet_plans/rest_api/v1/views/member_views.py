import uuid
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.diet_plans.selectors import (
    get_user_diet_plan_assignment_by_id,
    list_user_diet_plan_assignments,
)
from apps.diet_plans.rest_api.v1.serializers import MemberDietPlanAssignmentDetailSerializer
from common.exceptions import DomainValidationError
from common.serializers import ErrorDetailSerializer


class MyDietPlanListView(APIView):
    """
    Allows an authenticated user to view their assigned diet plans across their gym memberships.
    If the user belongs to multiple gyms, each gym manages its own plan independently.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["My Diet Plans"],
        summary="List My Assigned Diet Plans",
        description="Retrieves the authenticated user's diet plan assignments across all gyms they belong to (or filtered by `gym_id`).",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name="active_only", type=bool, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: MemberDietPlanAssignmentDetailSerializer(many=True),
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
        },
    )
    def get(self, request):
        raw_gym_id = request.query_params.get("gym_id")
        parsed_gym_id = None
        if raw_gym_id:
            try:
                parsed_gym_id = uuid.UUID(str(raw_gym_id))
            except (ValueError, TypeError):
                raise DomainValidationError("Invalid 'gym_id' UUID.")

        active_only_raw = (request.query_params.get("active_only") or "true").strip().lower()
        active_only = active_only_raw not in {"0", "false", "no"}

        assignments = list_user_diet_plan_assignments(
            user=request.user,
            gym_id=parsed_gym_id,
            active_only=active_only,
        )
        serializer = MemberDietPlanAssignmentDetailSerializer(assignments, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class MyDietPlanDetailView(APIView):
    """
    Allows an authenticated user to inspect one of their own diet plan assignments in detail.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["My Diet Plans"],
        summary="Get My Diet Plan Assignment Detail",
        description="Retrieves full weekly meal breakdown for a specific diet plan assignment belonging to the authenticated user.",
        responses={
            200: MemberDietPlanAssignmentDetailSerializer,
            401: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
        },
    )
    def get(self, request, assignment_id: uuid.UUID):
        assignment = get_user_diet_plan_assignment_by_id(
            user=request.user,
            assignment_id=assignment_id,
        )
        return Response(MemberDietPlanAssignmentDetailSerializer(assignment).data, status=status.HTTP_200_OK)
