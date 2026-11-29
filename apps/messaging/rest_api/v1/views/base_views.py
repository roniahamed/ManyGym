from typing import Optional
import uuid

from apps.gyms.models import Gym
from common.exceptions import ResourceNotFoundError


def resolve_gym_context(request) -> Optional[Gym]:
    """Helper to determine target gym from gym context header, query parameter, or request body."""
    gym_id = (
        request.query_params.get("gym_id")
        or getattr(request, "gym_id", None)
        or (request.data.get("gym_id") if isinstance(request.data, dict) else None)
    )
    if not gym_id:
        return None
    try:
        uuid_obj = uuid.UUID(str(gym_id))
        return Gym.objects.filter(id=uuid_obj).first()
    except (ValueError, TypeError, AttributeError):
        return None


def resolve_strict_gym_context(
    request,
    gym_id_override=None,
    require_gym: bool = False,
) -> Optional[Gym]:
    """
    Resolves Gym context strictly for E2EE backup endpoints.
    Unlike resolve_gym_context(), an invalid or non-existent gym_id raises ResourceNotFoundError
    instead of silently falling back to the user's personal backup.
    """
    raw_gym_id = (
        gym_id_override
        or request.query_params.get("gym_id")
        or (request.data.get("gym_id") if isinstance(request.data, dict) else None)
        or getattr(request, "gym_id", None)
    )
    if not raw_gym_id:
        if require_gym:
            raise ResourceNotFoundError("gym_id is required for Gym E2EE backup endpoints.")
        return None

    try:
        uuid_obj = uuid.UUID(str(raw_gym_id))
    except (ValueError, TypeError, AttributeError):
        raise ResourceNotFoundError("Invalid gym_id format.")

    gym = Gym.objects.filter(id=uuid_obj).first()
    if not gym:
        raise ResourceNotFoundError("Gym not found.")
    return gym
