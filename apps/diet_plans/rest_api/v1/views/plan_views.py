import uuid
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.diet_plans.selectors import (
    get_diet_plan_detail,
    list_diet_plans,
)
from apps.diet_plans.services import (
    create_diet_plan,
    delete_diet_plan,
    publish_diet_plan,
    update_diet_plan,
)
from apps.diet_plans.rest_api.v1.serializers import (
    DietPlanCreateSerializer,
    DietPlanDetailSerializer,
    DietPlanListSerializer,
    DietPlanUpdateSerializer,
)
from apps.diet_plans.rest_api.v1.views.base_views import (
    check_diet_plan_permission,
    resolve_diet_plan_gym,
)
from common.pagination import StandardResultsSetPagination
from common.serializers import ErrorDetailSerializer, MessageResponseSerializer


class DietPlanListCreateView(APIView):
    """
    List gym-owned diet plans or create a new diet plan with structured weekdays (1-7), meals, and food items.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Diet Plans"],
        summary="List Gym Diet Plans",
        description="Retrieves gym diet plans filtered by publication status ('draft', 'published', 'all') and search keyword.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name="status", type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name="search", type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name="page", type=int, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name="page_size", type=int, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: DietPlanListSerializer(many=True),
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
        },
    )
    def get(self, request):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:read", "trainers:read"])

        status_filter = request.query_params.get("status")
        search = request.query_params.get("search")
        qs = list_diet_plans(gym=gym, status_filter=status_filter, search=search)

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        if page is not None:
            serializer = DietPlanListSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = DietPlanListSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Diet Plans"],
        summary="Create Diet Plan",
        description="Creates a gym diet plan (draft by default, or published immediately if publish=true) with nested days (1-7), meals, and meal items.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        request=DietPlanCreateSerializer,
        responses={
            201: DietPlanDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
        },
    )
    def post(self, request):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:manage"])

        serializer = DietPlanCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        plan = create_diet_plan(
            gym=gym,
            name=data["name"],
            description=data.get("description"),
            days=data.get("days"),
            created_by_user=request.user,
            publish=data.get("publish", False),
        )

        detail = get_diet_plan_detail(gym=gym, plan_id=plan.id)
        return Response(DietPlanDetailSerializer(detail).data, status=status.HTTP_201_CREATED)


class DietPlanDetailView(APIView):
    """
    Retrieve full diet plan structure, update/revise plan, or delete an unassigned diet plan.
    Editing a published diet plan creates a new draft copy (`source_plan_id` pointing to the original)
    so assigned plans remain immutable.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Diet Plans"],
        summary="Get Diet Plan Detail",
        description="Retrieves a complete structured diet plan with days (1-7), meals, meal items, and daily macro totals.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: DietPlanDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
        },
    )
    def get(self, request, plan_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:read", "trainers:read"])

        plan = get_diet_plan_detail(gym=gym, plan_id=plan_id)
        return Response(DietPlanDetailSerializer(plan).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Diet Plans"],
        summary="Full Update / Revise Diet Plan",
        description="Updates a draft diet plan in place. If the plan is already published, clones it into a new draft copy with the changes applied.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        request=DietPlanUpdateSerializer,
        responses={
            200: DietPlanDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
        },
    )
    def put(self, request, plan_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:manage"])

        plan = get_diet_plan_detail(gym=gym, plan_id=plan_id)
        serializer = DietPlanUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        resulting_plan = update_diet_plan(
            plan=plan,
            actor_user=request.user,
            name=data.get("name"),
            description=data.get("description"),
            days=data.get("days"),
        )

        detail = get_diet_plan_detail(gym=gym, plan_id=resulting_plan.id)
        return Response(DietPlanDetailSerializer(detail).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Diet Plans"],
        summary="Partial Update / Revise Diet Plan",
        description="Partially updates a draft diet plan in place. If published, clones it into a new draft copy with the revised fields.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        request=DietPlanUpdateSerializer,
        responses={
            200: DietPlanDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
        },
    )
    def patch(self, request, plan_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:manage"])

        plan = get_diet_plan_detail(gym=gym, plan_id=plan_id)
        serializer = DietPlanUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        resulting_plan = update_diet_plan(
            plan=plan,
            actor_user=request.user,
            name=data.get("name"),
            description=data.get("description"),
            days=data.get("days"),
        )

        detail = get_diet_plan_detail(gym=gym, plan_id=resulting_plan.id)
        return Response(DietPlanDetailSerializer(detail).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Diet Plans"],
        summary="Delete Diet Plan",
        description="Deletes a diet plan if it has never been assigned to any member.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: MessageResponseSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
            409: ErrorDetailSerializer,
        },
    )
    def delete(self, request, plan_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:manage"])

        plan = get_diet_plan_detail(gym=gym, plan_id=plan_id)
        delete_diet_plan(plan)
        return Response({"message": "Diet plan deleted successfully."}, status=status.HTTP_200_OK)


class DietPlanPublishView(APIView):
    """
    Publishes a draft diet plan so it becomes immutable and eligible for member assignment.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Diet Plans"],
        summary="Publish Diet Plan",
        description="Sets `published_at` on a draft diet plan, locking its meals against in-place edits.",
        parameters=[
            OpenApiParameter(name="gym_id", type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        request=None,
        responses={
            200: DietPlanDetailSerializer,
            400: ErrorDetailSerializer,
            401: ErrorDetailSerializer,
            403: ErrorDetailSerializer,
            404: ErrorDetailSerializer,
            409: ErrorDetailSerializer,
        },
    )
    def post(self, request, plan_id: uuid.UUID):
        gym = resolve_diet_plan_gym(request)
        check_diet_plan_permission(request, gym, required_scopes=["routines:manage"])

        plan = get_diet_plan_detail(gym=gym, plan_id=plan_id)
        publish_diet_plan(plan)

        detail = get_diet_plan_detail(gym=gym, plan_id=plan.id)
        return Response(DietPlanDetailSerializer(detail).data, status=status.HTTP_200_OK)
