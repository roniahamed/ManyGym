from decimal import Decimal
from rest_framework import serializers


class StrictCharField(serializers.CharField):
    """CharField that enforces strict string types, preventing silent coercion of numbers or booleans."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("This field must be a valid string.")
        return super().to_internal_value(data)


class MealItemInputSerializer(serializers.Serializer):
    food_name = StrictCharField(max_length=255, required=True)
    serving_quantity = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=True,
        min_value=Decimal("0.01"),
    )
    serving_unit = StrictCharField(max_length=50, required=True)
    calories_kcal = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0.00"),
    )
    protein_g = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0.00"),
    )
    carbs_g = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0.00"),
    )
    fat_g = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0.00"),
    )
    sort_order = serializers.IntegerField(required=False, default=0)
    notes = StrictCharField(required=False, allow_blank=True, allow_null=True)

    def validate_food_name(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("food_name cannot be blank.")
        return val

    def validate_serving_unit(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("serving_unit cannot be blank.")
        return val


class MealInputSerializer(serializers.Serializer):
    name = StrictCharField(max_length=255, required=True)
    suggested_time = serializers.TimeField(required=False, allow_null=True)
    sort_order = serializers.IntegerField(required=False, default=0)
    notes = StrictCharField(required=False, allow_blank=True, allow_null=True)
    items = MealItemInputSerializer(many=True, required=False, default=list)

    def validate_name(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("Meal name cannot be blank.")
        return val


class DayInputSerializer(serializers.Serializer):
    day_of_week = serializers.IntegerField(required=True, min_value=1, max_value=7)
    meals = MealInputSerializer(many=True, required=False, default=list)
