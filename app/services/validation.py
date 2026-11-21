"""Validation rules and display choices shared by several services."""

from app.exceptions import BusinessRuleError
from app.models import CONVERSATION_PREFERENCES, EDUCATION_VISIBILITIES

NAME_MAX_LENGTH = 120

CONVERSATION_PREFERENCE_LABELS = {
    "talkative": "Talkative",
    "quiet": "Quiet",
    "depends": "Depends on my mood",
}

EDUCATION_VISIBILITY_LABELS = {
    "public": "Everyone",
    "matches": "Only my matches",
    "private": "Only me",
}

EDUCATION_LEVEL_LABELS = {
    "high_school": "High school",
    "diploma": "Diploma",
    "bachelor": "Bachelor's",
    "master": "Master's",
    "phd": "PhD",
    "other": "Other",
}

assert set(CONVERSATION_PREFERENCE_LABELS) == set(CONVERSATION_PREFERENCES)
assert set(EDUCATION_VISIBILITY_LABELS) == set(EDUCATION_VISIBILITIES)


def clean_name(name: str | None) -> str:
    name = (name or "").strip()
    if not name:
        raise BusinessRuleError("Name is required.")
    if len(name) > NAME_MAX_LENGTH:
        raise BusinessRuleError(f"Name must be at most {NAME_MAX_LENGTH} characters.")
    return name


def clean_conversation_preference(value: str | None) -> str:
    value = (value or "").strip()
    if value not in CONVERSATION_PREFERENCES:
        raise BusinessRuleError("Please choose a valid conversation preference: talkative, quiet, or depends.")
    return value


# Coordinates

COORDINATE_DECIMALS = 5  # about 1 m; more precision adds nothing and reveals more
POINT_TEXT_MAX_LENGTH = 255


def _parse_coordinate(value, low: float, high: float, message: str) -> float | None:
    """None/"" means missing. Anything else must be a finite number in [low, high]."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise BusinessRuleError(message)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise BusinessRuleError(message) from None
    if number != number or number in (float("inf"), float("-inf")) or not low <= number <= high:
        raise BusinessRuleError(message)
    return round(number, COORDINATE_DECIMALS)


def clean_point(text: str | None, lat, lng, label: str) -> tuple[str, float | None, float | None]:
    """Validate and normalise a map point (text, lat, lng).

    Returns (text, lat, lng): text stripped ("" if none), coordinates rounded to 5 decimals or both None.
    A point either has both coordinates (and then it needs a text) or neither; one alone is rejected.
    Whether the text itself is required is decided by the caller.
    """
    text = (text or "").strip()
    if len(text) > POINT_TEXT_MAX_LENGTH:
        raise BusinessRuleError(f"{label} must be at most {POINT_TEXT_MAX_LENGTH} characters.")
    lat = _parse_coordinate(lat, -90, 90, f"{label}: latitude must be a number between -90 and 90.")
    lng = _parse_coordinate(lng, -180, 180, f"{label}: longitude must be a number between -180 and 180.")
    if (lat is None) != (lng is None):
        raise BusinessRuleError(f"{label}: both latitude and longitude are needed. Pick the point on the map again.")
    if lat is not None and not text:
        raise BusinessRuleError(f"{label}: please also type a short description of the place.")
    return text, lat, lng
