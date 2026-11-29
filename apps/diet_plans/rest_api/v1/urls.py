from django.urls import path
from apps.diet_plans.rest_api.v1.views import (
    DietPlanListCreateView,
    DietPlanDetailView,
    DietPlanPublishView,
    MemberDietPlanListView,
    MemberDietPlanAssignView,
    MemberDietPlanDetailView,
    MemberDietPlanEndView,
    MyDietPlanListView,
    MyDietPlanDetailView,
)

urlpatterns = [
    # Gym Diet Plans
    path("diet-plans/", DietPlanListCreateView.as_view(), name="diet-plan-list-create"),
    path("diet-plans/<uuid:plan_id>/", DietPlanDetailView.as_view(), name="diet-plan-detail"),
    path("diet-plans/<uuid:plan_id>/publish/", DietPlanPublishView.as_view(), name="diet-plan-publish"),

    # Member Diet Plan Assignments (per gym membership)
    path("members/<uuid:member_id>/diet-plans/", MemberDietPlanListView.as_view(), name="member-diet-plan-list"),
    path("members/<uuid:member_id>/diet-plans/assign/", MemberDietPlanAssignView.as_view(), name="member-diet-plan-assign"),
    path("members/<uuid:member_id>/diet-plans/<uuid:assignment_id>/", MemberDietPlanDetailView.as_view(), name="member-diet-plan-detail"),
    path("members/<uuid:member_id>/diet-plans/<uuid:assignment_id>/end/", MemberDietPlanEndView.as_view(), name="member-diet-plan-end"),

    # Member Personal Diet Plan Views (across all gyms the user belongs to)
    path("me/diet-plans/", MyDietPlanListView.as_view(), name="my-diet-plan-list"),
    path("me/diet-plans/<uuid:assignment_id>/", MyDietPlanDetailView.as_view(), name="my-diet-plan-detail"),
]
