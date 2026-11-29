import uuid
from datetime import date
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class DietPlan(models.Model):
    """
    A gym-owned weekly diet plan template.
    Once published (`published_at` is set), the plan becomes immutable so assigned
    members always see the exact plan they were prescribed. Revisions create a new copy.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gym = models.ForeignKey(
        "gyms.Gym",
        on_delete=models.CASCADE,
        related_name="diet_plans",
    )
    created_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_diet_plans",
    )
    source_plan = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revisions",
        help_text="Original published plan from which this revision was copied.",
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "diet_plans"
        verbose_name = "Diet Plan"
        verbose_name_plural = "Diet Plans"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["gym", "-created_at"], name="idx_dplan_gym_created"),
            models.Index(fields=["gym", "published_at"], name="idx_dplan_gym_published"),
        ]

    @property
    def is_published(self) -> bool:
        return self.published_at is not None

    def __str__(self):
        status_label = "Published" if self.is_published else "Draft"
        return f"{self.name} ({status_label})"


class DietPlanDay(models.Model):
    """
    One day slot in a diet plan's weekly schedule (1=Monday through 7=Sunday).
    Enforces at most one row per weekday per plan.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    diet_plan = models.ForeignKey(
        DietPlan,
        on_delete=models.CASCADE,
        related_name="days",
    )
    day_of_week = models.IntegerField(
        help_text="1=Monday through 7=Sunday",
    )

    class Meta:
        db_table = "diet_plan_days"
        verbose_name = "Diet Plan Day"
        verbose_name_plural = "Diet Plan Days"
        ordering = ["day_of_week"]
        constraints = [
            models.UniqueConstraint(
                fields=["diet_plan", "day_of_week"],
                name="uq_diet_plan_day_dow",
            ),
            models.CheckConstraint(
                condition=Q(day_of_week__gte=1) & Q(day_of_week__lte=7),
                name="chk_diet_plan_day_dow_1_7",
            ),
        ]
        indexes = [
            models.Index(fields=["diet_plan", "day_of_week"], name="idx_dpday_plan_dow"),
        ]

    def clean(self):
        super().clean()
        if self.day_of_week is None or not (1 <= self.day_of_week <= 7):
            raise ValidationError({"day_of_week": "day_of_week must be between 1 (Monday) and 7 (Sunday)."})

    def __str__(self):
        return f"{self.diet_plan.name} - Day {self.day_of_week}"


class DietPlanMeal(models.Model):
    """
    A meal within a diet plan day (e.g., Breakfast, Lunch, Dinner, Post-Workout Snack).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    diet_plan_day = models.ForeignKey(
        DietPlanDay,
        on_delete=models.CASCADE,
        related_name="meals",
    )
    name = models.CharField(max_length=255)
    suggested_time = models.TimeField(null=True, blank=True)
    sort_order = models.IntegerField(default=0)
    notes = models.TextField(blank=True, null=True)

    class Meta:
        db_table = "diet_plan_meals"
        verbose_name = "Diet Plan Meal"
        verbose_name_plural = "Diet Plan Meals"
        ordering = ["sort_order", "suggested_time", "id"]
        indexes = [
            models.Index(fields=["diet_plan_day", "sort_order"], name="idx_dpmeal_day_order"),
        ]

    def __str__(self):
        return f"{self.name} (Day {self.diet_plan_day.day_of_week})"


class DietPlanMealItem(models.Model):
    """
    A food item and portion within a meal, with optional macro/calorie info for that portion.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    diet_plan_meal = models.ForeignKey(
        DietPlanMeal,
        on_delete=models.CASCADE,
        related_name="items",
    )
    food_name = models.CharField(max_length=255)
    serving_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    serving_unit = models.CharField(max_length=50)
    calories_kcal = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    protein_g = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    carbs_g = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    fat_g = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    sort_order = models.IntegerField(default=0)
    notes = models.TextField(blank=True, null=True)

    class Meta:
        db_table = "diet_plan_meal_items"
        verbose_name = "Diet Plan Meal Item"
        verbose_name_plural = "Diet Plan Meal Items"
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(serving_quantity__gt=Decimal("0")),
                name="chk_dpmitem_serving_qty_pos",
            ),
            models.CheckConstraint(
                condition=Q(calories_kcal__isnull=True) | Q(calories_kcal__gte=Decimal("0")),
                name="chk_dpmitem_calories_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(protein_g__isnull=True) | Q(protein_g__gte=Decimal("0")),
                name="chk_dpmitem_protein_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(carbs_g__isnull=True) | Q(carbs_g__gte=Decimal("0")),
                name="chk_dpmitem_carbs_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(fat_g__isnull=True) | Q(fat_g__gte=Decimal("0")),
                name="chk_dpmitem_fat_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["diet_plan_meal", "sort_order"], name="idx_dpmitem_meal_order"),
        ]

    def __str__(self):
        return f"{self.serving_quantity} {self.serving_unit} {self.food_name}"


class MemberDietPlanAssignment(models.Model):
    """
    Assigns a published DietPlan to a gym membership (`members.Member`).
    Both the plan and membership must belong to the same gym.
    Only one non-overlapping active assignment may exist per gym membership at a time.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gym_membership = models.ForeignKey(
        "members.Member",
        on_delete=models.CASCADE,
        related_name="diet_plan_assignments",
    )
    diet_plan = models.ForeignKey(
        DietPlan,
        on_delete=models.PROTECT,
        related_name="member_assignments",
    )
    assigned_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_diet_plans",
    )
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "member_diet_plan_assignments"
        verbose_name = "Member Diet Plan Assignment"
        verbose_name_plural = "Member Diet Plan Assignments"
        ordering = ["-starts_on", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True) | Q(ends_on__gte=F("starts_on")),
                name="chk_mdpa_ends_on_gte_starts_on",
            ),
            models.UniqueConstraint(
                fields=["gym_membership"],
                condition=Q(ended_at__isnull=True, ends_on__isnull=True),
                name="uq_mdpa_one_ongoing_per_membership",
            ),
        ]
        indexes = [
            models.Index(fields=["gym_membership", "ended_at", "starts_on"], name="idx_mdpa_mem_end_start"),
            models.Index(fields=["diet_plan", "ended_at"], name="idx_mdpa_plan_ended"),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.gym_membership_id and self.diet_plan_id:
            if self.gym_membership.gym_id != self.diet_plan.gym_id:
                errors["diet_plan"] = "Diet plan and gym membership must belong to the same gym."
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            errors["ends_on"] = "ends_on cannot be earlier than starts_on."
        if errors:
            raise ValidationError(errors)

    def is_active_on(self, ref_date: date | None = None) -> bool:
        if self.ended_at is not None:
            return False
        check_date = ref_date or timezone.localdate()
        if self.starts_on > check_date:
            return False
        if self.ends_on is not None and self.ends_on < check_date:
            return False
        return True

    @property
    def is_active(self) -> bool:
        return self.is_active_on()

    def __str__(self):
        return f"{self.gym_membership.full_name} -> {self.diet_plan.name} (from {self.starts_on})"
