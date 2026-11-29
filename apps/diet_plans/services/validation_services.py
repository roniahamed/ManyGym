from datetime import time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from common.exceptions import DomainValidationError

WEEKDAY_NAMES = {
    1: "Monday",
    2: "Tuesday",
    3: "Wednesday",
    4: "Thursday",
    5: "Friday",
    6: "Saturday",
    7: "Sunday",
}


def _parse_non_negative_decimal(
    value: Any,
    field_name: str,
    context_label: str,
    allow_zero: bool = True,
) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, bool):
        raise DomainValidationError(f"Invalid numeric value for '{field_name}' on {context_label}.")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise DomainValidationError(f"Invalid numeric value for '{field_name}' on {context_label}.")
    if not dec.is_finite():
        raise DomainValidationError(f"Invalid numeric value for '{field_name}' on {context_label}.")
    if allow_zero:
        if dec < Decimal("0"):
            raise DomainValidationError(f"'{field_name}' cannot be negative on {context_label}.")
    else:
        if dec <= Decimal("0"):
            raise DomainValidationError(f"'{field_name}' must be greater than 0 on {context_label}.")
    return dec.quantize(Decimal("0.01"))


def _parse_suggested_time(value: Any, meal_label: str) -> Optional[time]:
    if value is None or value == "":
        return None
    if isinstance(value, time):
        return value
    if not isinstance(value, str):
        raise DomainValidationError(f"Invalid suggested_time format for {meal_label}. Expected HH:MM or HH:MM:SS.")
    cleaned = value.strip()
    if not cleaned:
        return None
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            from datetime import datetime
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    raise DomainValidationError(f"Invalid suggested_time '{value}' for {meal_label}. Expected HH:MM or HH:MM:SS.")


def validate_meal_item_data(item_data: Dict[str, Any], meal_label: str, default_order: int = 0) -> Dict[str, Any]:
    if not isinstance(item_data, dict):
        raise DomainValidationError(f"Invalid meal item object on {meal_label}.")

    food_name = (item_data.get("food_name") or "").strip() if isinstance(item_data.get("food_name"), str) else ""
    if not food_name:
        raise DomainValidationError(f"food_name cannot be blank on {meal_label}.")

    serving_quantity = _parse_non_negative_decimal(
        item_data.get("serving_quantity"),
        field_name="serving_quantity",
        context_label=f"item '{food_name}' on {meal_label}",
        allow_zero=False,
    )
    if serving_quantity is None:
        raise DomainValidationError(f"serving_quantity is required for item '{food_name}' on {meal_label}.")

    raw_unit = item_data.get("serving_unit")
    serving_unit = raw_unit.strip() if isinstance(raw_unit, str) else ""
    if not serving_unit:
        raise DomainValidationError(f"serving_unit cannot be blank for item '{food_name}' on {meal_label}.")
    if len(serving_unit) > 50:
        raise DomainValidationError(f"serving_unit cannot exceed 50 characters for item '{food_name}' on {meal_label}.")

    item_ctx = f"item '{food_name}' on {meal_label}"
    calories_kcal = _parse_non_negative_decimal(item_data.get("calories_kcal"), "calories_kcal", item_ctx)
    protein_g = _parse_non_negative_decimal(item_data.get("protein_g"), "protein_g", item_ctx)
    carbs_g = _parse_non_negative_decimal(item_data.get("carbs_g"), "carbs_g", item_ctx)
    fat_g = _parse_non_negative_decimal(item_data.get("fat_g"), "fat_g", item_ctx)

    raw_order = item_data.get("sort_order", default_order)
    if isinstance(raw_order, bool):
        raise DomainValidationError(f"Invalid integer value for sort_order on {item_ctx}.")
    try:
        sort_order = int(raw_order) if raw_order is not None else default_order
    except (ValueError, TypeError):
        raise DomainValidationError(f"Invalid integer value for sort_order on {item_ctx}.")

    raw_notes = item_data.get("notes")
    notes = raw_notes.strip() or None if isinstance(raw_notes, str) else None

    return {
        "food_name": food_name,
        "serving_quantity": serving_quantity,
        "serving_unit": serving_unit,
        "calories_kcal": calories_kcal,
        "protein_g": protein_g,
        "carbs_g": carbs_g,
        "fat_g": fat_g,
        "sort_order": sort_order,
        "notes": notes,
    }


def validate_meal_data(meal_data: Dict[str, Any], day_label: str, default_order: int = 0) -> Dict[str, Any]:
    if not isinstance(meal_data, dict):
        raise DomainValidationError(f"Invalid meal object on {day_label}.")

    raw_name = meal_data.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    if not name:
        raise DomainValidationError(f"Meal name cannot be blank on {day_label}.")

    meal_label = f"meal '{name}' on {day_label}"
    suggested_time = _parse_suggested_time(meal_data.get("suggested_time"), meal_label)

    raw_order = meal_data.get("sort_order", default_order)
    if isinstance(raw_order, bool):
        raise DomainValidationError(f"Invalid integer value for sort_order on {meal_label}.")
    try:
        sort_order = int(raw_order) if raw_order is not None else default_order
    except (ValueError, TypeError):
        raise DomainValidationError(f"Invalid integer value for sort_order on {meal_label}.")

    raw_notes = meal_data.get("notes")
    notes = raw_notes.strip() or None if isinstance(raw_notes, str) else None

    raw_items = meal_data.get("items", [])
    if raw_items is None:
        raw_items = []
    if not isinstance(raw_items, list):
        raise DomainValidationError(f"Items must be an array on {meal_label}.")

    validated_items = [
        validate_meal_item_data(item, meal_label, default_order=idx)
        for idx, item in enumerate(raw_items)
    ]

    return {
        "name": name,
        "suggested_time": suggested_time,
        "sort_order": sort_order,
        "notes": notes,
        "items": validated_items,
    }


def validate_days_payload(days: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(days, list):
        raise DomainValidationError("Days payload must be a list of day objects.")

    validated_days = []
    seen_days = set()

    for idx, day_data in enumerate(days):
        if not isinstance(day_data, dict):
            raise DomainValidationError(f"Invalid day structure at position {idx}.")

        raw_dow = day_data.get("day_of_week")
        if raw_dow is None or isinstance(raw_dow, bool):
            raise DomainValidationError(
                f"Day at position {idx} must include an integer 'day_of_week' between 1 (Monday) and 7 (Sunday)."
            )
        try:
            day_of_week = int(raw_dow)
        except (ValueError, TypeError):
            raise DomainValidationError(
                f"day_of_week must be an integer between 1 and 7 at position {idx}."
            )

        if not (1 <= day_of_week <= 7):
            raise DomainValidationError(
                f"day_of_week must be between 1 (Monday) and 7 (Sunday), got {day_of_week}."
            )

        if day_of_week in seen_days:
            raise DomainValidationError(f"Duplicate day_of_week {day_of_week} found in diet plan.")
        seen_days.add(day_of_week)

        day_label = f"Day {day_of_week} ({WEEKDAY_NAMES[day_of_week]})"
        raw_meals = day_data.get("meals", [])
        if raw_meals is None:
            raw_meals = []
        if not isinstance(raw_meals, list):
            raise DomainValidationError(f"Meals must be an array on {day_label}.")

        validated_meals = [
            validate_meal_data(meal, day_label, default_order=m_idx)
            for m_idx, meal in enumerate(raw_meals)
        ]

        validated_days.append({
            "day_of_week": day_of_week,
            "meals": validated_meals,
        })

    validated_days.sort(key=lambda d: d["day_of_week"])
    return validated_days
