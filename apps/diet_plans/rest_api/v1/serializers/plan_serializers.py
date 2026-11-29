from decimal import Decimal
from rest_framework import serializers

from apps.diet_plans.models import (
    DietPlan,
    DietPlanDay,
    DietPlanMeal,
    DietPlanMealItem,
)
from apps.diet_plans.rest_api.v1.serializers.base_serializers import (
    StrictCharField,
    DayInputSerializer,
)
from apps.diet_plans.services.validation_services import WEEKDAY_NAMES


def _sum_optional_macro(items, attr: str):
    values = [getattr(item, attr) for item in items if getattr(item, attr) is not None]
    if not values:
        return None
    total = sum(values, Decimal("0.00"))
    return f"{total:.2f}"


class DietPlanMealItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = DietPlanMealItem
        fields = [
            "id",
            "food_name",
            "serving_quantity",
            "serving_unit",
            "calories_kcal",
            "protein_g",
            "carbs_g",
            "fat_g",
            "sort_order",
            "notes",
        ]


class DietPlanMealSerializer(serializers.ModelSerializer):
    items = DietPlanMealItemSerializer(many=True, read_only=True)

    class Meta:
        model = DietPlanMeal
        fields = [
            "id",
            "name",
            "suggested_time",
            "sort_order",
            "notes",
            "items",
        ]


class DietPlanDaySerializer(serializers.ModelSerializer):
    day_name = serializers.SerializerMethodField()
    meals_count = serializers.SerializerMethodField()
    total_calories_kcal = serializers.SerializerMethodField()
    total_protein_g = serializers.SerializerMethodField()
    total_carbs_g = serializers.SerializerMethodField()
    total_fat_g = serializers.SerializerMethodField()
    meals = DietPlanMealSerializer(many=True, read_only=True)

    class Meta:
        model = DietPlanDay
        fields = [
            "id",
            "day_of_week",
            "day_name",
            "meals_count",
            "total_calories_kcal",
            "total_protein_g",
            "total_carbs_g",
            "total_fat_g",
            "meals",
        ]

    def get_day_name(self, obj) -> str:
        return WEEKDAY_NAMES.get(obj.day_of_week, "")

    def _all_items(self, obj) -> list:
        items = []
        for meal in obj.meals.all():
            items.extend(meal.items.all())
        return items

    def get_meals_count(self, obj) -> int:
        return len(obj.meals.all())

    def get_total_calories_kcal(self, obj) -> str | None:
        return _sum_optional_macro(self._all_items(obj), "calories_kcal")

    def get_total_protein_g(self, obj) -> str | None:
        return _sum_optional_macro(self._all_items(obj), "protein_g")

    def get_total_carbs_g(self, obj) -> str | None:
        return _sum_optional_macro(self._all_items(obj), "carbs_g")

    def get_total_fat_g(self, obj) -> str | None:
        return _sum_optional_macro(self._all_items(obj), "fat_g")


class DietPlanListSerializer(serializers.ModelSerializer):
    gym_id = serializers.UUIDField(read_only=True)
    created_by_user_id = serializers.UUIDField(read_only=True, allow_null=True)
    source_plan_id = serializers.UUIDField(read_only=True, allow_null=True)
    is_published = serializers.BooleanField(read_only=True)
    created_by_user_name = serializers.SerializerMethodField()
    days_count = serializers.SerializerMethodField()
    meals_count = serializers.SerializerMethodField()
    active_assignments_count = serializers.SerializerMethodField()

    class Meta:
        model = DietPlan
        fields = [
            "id",
            "gym_id",
            "created_by_user_id",
            "created_by_user_name",
            "source_plan_id",
            "name",
            "description",
            "is_published",
            "published_at",
            "days_count",
            "meals_count",
            "active_assignments_count",
            "created_at",
            "updated_at",
        ]

    def get_created_by_user_name(self, obj) -> str | None:
        if obj.created_by_user:
            u = obj.created_by_user
            return f"{u.first_name} {u.last_name}".strip() or u.email
        return None

    def get_days_count(self, obj) -> int:
        if hasattr(obj, "annotated_days_count"):
            return obj.annotated_days_count
        if hasattr(obj, "_prefetched_objects_cache") and "days" in obj._prefetched_objects_cache:
            return len(obj.days.all())
        return obj.days.count()

    def get_meals_count(self, obj) -> int:
        if hasattr(obj, "annotated_meals_count"):
            return obj.annotated_meals_count
        if hasattr(obj, "_prefetched_objects_cache") and "days" in obj._prefetched_objects_cache:
            return sum(len(d.meals.all()) for d in obj.days.all())
        return 0

    def get_active_assignments_count(self, obj) -> int:
        if hasattr(obj, "annotated_assignments_count"):
            return obj.annotated_assignments_count
        return obj.member_assignments.filter(ended_at__isnull=True).count()


class DietPlanDetailSerializer(DietPlanListSerializer):
    days = DietPlanDaySerializer(many=True, read_only=True)

    class Meta(DietPlanListSerializer.Meta):
        fields = DietPlanListSerializer.Meta.fields + ["days"]


class DietPlanCreateSerializer(serializers.Serializer):
    name = StrictCharField(max_length=255, required=True)
    description = StrictCharField(required=False, allow_blank=True, allow_null=True)
    publish = serializers.BooleanField(required=False, default=False)
    days = DayInputSerializer(many=True, required=False, default=list)

    def validate_name(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("Diet plan name cannot be blank.")
        return val


class DietPlanUpdateSerializer(serializers.Serializer):
    name = StrictCharField(max_length=255, required=False)
    description = StrictCharField(required=False, allow_blank=True, allow_null=True)
    days = DayInputSerializer(many=True, required=False)

    def validate_name(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("Diet plan name cannot be blank.")
        return val
