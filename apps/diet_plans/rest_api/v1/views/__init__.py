from apps.diet_plans.rest_api.v1.views.base_views import (
    resolve_diet_plan_gym,
    check_diet_plan_permission,
)
from apps.diet_plans.rest_api.v1.views.plan_views import (
    DietPlanListCreateView,
    DietPlanDetailView,
    DietPlanPublishView,
)
from apps.diet_plans.rest_api.v1.views.assignment_views import (
    MemberDietPlanListView,
    MemberDietPlanAssignView,
    MemberDietPlanDetailView,
    MemberDietPlanEndView,
)
from apps.diet_plans.rest_api.v1.views.member_views import (
    MyDietPlanListView,
    MyDietPlanDetailView,
)

__all__ = [
    "resolve_diet_plan_gym",
    "check_diet_plan_permission",
    "DietPlanListCreateView",
    "DietPlanDetailView",
    "DietPlanPublishView",
    "MemberDietPlanListView",
    "MemberDietPlanAssignView",
    "MemberDietPlanDetailView",
    "MemberDietPlanEndView",
    "MyDietPlanListView",
    "MyDietPlanDetailView",
]
