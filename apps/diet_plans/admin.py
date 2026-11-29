from django.contrib import admin

from apps.diet_plans.models import (
    DietPlan,
    DietPlanDay,
    DietPlanMeal,
    DietPlanMealItem,
    MemberDietPlanAssignment,
)

admin.site.register(DietPlan)
admin.site.register(DietPlanDay)
admin.site.register(DietPlanMeal)
admin.site.register(DietPlanMealItem)
admin.site.register(MemberDietPlanAssignment)
