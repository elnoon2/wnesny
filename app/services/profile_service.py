"""Profile editing rules."""

from collections.abc import Iterable, Mapping

from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import EDUCATION_VISIBILITIES, Interest, Ride, RideRequest, User
from app.services import gender_service
from app.services.validation import EDUCATION_LEVEL_LABELS, clean_conversation_preference, clean_name

BIO_MAX_LENGTH = 500
TEXT_FIELD_MAX_LENGTH = 150
ACADEMIC_YEAR_RANGE = (1, 10)
GRADUATION_YEAR_RANGE = (1950, 2100)
VEHICLE_MODEL_MAX_LENGTH = 60
VEHICLE_COLOR_MAX_LENGTH = 30
VEHICLE_PLATE_MAX_LENGTH = 20


def _optional_text(value: str | None, label: str) -> str | None:
    value = (value or "").strip()
    if len(value) > TEXT_FIELD_MAX_LENGTH:
        raise BusinessRuleError(f"{label} must be at most {TEXT_FIELD_MAX_LENGTH} characters.")
    return value or None


def _optional_int(value: str | int | None, low: int, high: int, message: str) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = int(str(value).strip())
    except ValueError:
        raise BusinessRuleError(message) from None
    if not low <= number <= high:
        raise BusinessRuleError(message)
    return number


def _vehicle_text(value: str | None, label: str, max_length: int) -> str | None:
    value = " ".join((value or "").split())
    if len(value) > max_length:
        raise BusinessRuleError(f"{label} can be at most {max_length} characters.")
    return value or None


def clean_vehicle_plate(value: str | None) -> str | None:
    """Letters in any script, digits, spaces and hyphens. Stripped, with runs of spaces collapsed. Empty clears it."""
    plate = " ".join((value or "").split())
    if not plate:
        return None
    if len(plate) > VEHICLE_PLATE_MAX_LENGTH:
        raise BusinessRuleError(f"Plate number can be at most {VEHICLE_PLATE_MAX_LENGTH} characters.")
    if not all(ch.isalpha() or ch.isdigit() or ch in " -" for ch in plate):
        raise BusinessRuleError("Plate number can only contain letters, numbers, spaces and hyphens.")
    return plate


def _interests_by_ids(interest_ids: Iterable[str | int]) -> list[Interest]:
    try:
        ids = {int(i) for i in interest_ids}
    except (TypeError, ValueError):
        raise BusinessRuleError("One of the selected interests is invalid.") from None
    if not ids:
        return []
    interests = list(db.session.scalars(select(Interest).where(Interest.id.in_(ids))))
    if len(interests) != len(ids):
        raise BusinessRuleError("One of the selected interests is invalid.")
    return interests


def update_profile(user: User, data: Mapping[str, str], interest_ids: Iterable[str | int]) -> User:
    """Validate everything first, then apply all changes in one commit (or none)."""
    name = clean_name(data.get("name"))
    conversation_preference = clean_conversation_preference(data.get("conversation_preference"))

    bio = (data.get("bio") or "").strip()
    if len(bio) > BIO_MAX_LENGTH:
        raise BusinessRuleError(f"Bio must be at most {BIO_MAX_LENGTH} characters.")

    education_level = (data.get("education_level") or "").strip() or None
    if education_level is not None and education_level not in EDUCATION_LEVEL_LABELS:
        raise BusinessRuleError("Please choose a valid education level.")

    institution = _optional_text(data.get("institution"), "Institution")
    field_of_study = _optional_text(data.get("field_of_study"), "Field of study")
    academic_year = _optional_int(
        data.get("academic_year"), *ACADEMIC_YEAR_RANGE,
        f"Academic year must be a number from {ACADEMIC_YEAR_RANGE[0]} to {ACADEMIC_YEAR_RANGE[1]}.",
    )
    graduation_year = _optional_int(
        data.get("graduation_year"), *GRADUATION_YEAR_RANGE,
        f"Expected graduation year must be between {GRADUATION_YEAR_RANGE[0]} and {GRADUATION_YEAR_RANGE[1]}.",
    )

    education_visibility = (data.get("education_visibility") or "private").strip()
    if education_visibility not in EDUCATION_VISIBILITIES:
        raise BusinessRuleError("Please choose a valid visibility option for your education details.")

    vehicle_model = _vehicle_text(data.get("vehicle_model"), "Car model", VEHICLE_MODEL_MAX_LENGTH)
    vehicle_color = _vehicle_text(data.get("vehicle_color"), "Car color", VEHICLE_COLOR_MAX_LENGTH)
    vehicle_plate = clean_vehicle_plate(data.get("vehicle_plate"))

    interests = _interests_by_ids(interest_ids)

    # Gender can be set or changed here, never cleared (a blank field keeps the saved one).
    gender = gender_service.clean_gender(data.get("gender"), required=False) or user.gender
    same_gender_only = gender_service.clean_preference(data.get("same_gender_only") == "yes", gender)

    user.name = name
    user.gender = gender
    user.same_gender_only = same_gender_only
    user.bio = bio or None
    user.conversation_preference = conversation_preference
    user.education_level = education_level
    user.institution = institution
    user.field_of_study = field_of_study
    user.academic_year = academic_year
    user.graduation_year = graduation_year
    user.education_visibility = education_visibility
    user.vehicle_model = vehicle_model
    user.vehicle_color = vehicle_color
    user.vehicle_plate = vehicle_plate
    user.interests = interests
    db.session.commit()
    return user


def can_view_education(owner: User, viewer: User | None) -> bool:
    """Whether viewer may see owner's education details.

    public: everyone. private: only the owner. matches: the owner, plus anyone who shares
    an accepted ride with them (either as driver or as passenger).
    """
    return owner.id in education_visible_ids([owner], viewer)


def education_visible_ids(owners, viewer: User | None) -> set[int]:
    """The ids of `owners` whose education `viewer` may see (the rule of can_view_education), in at most ONE query."""
    viewer_id = getattr(viewer, "id", None)
    visible = {o.id for o in owners if o.id == viewer_id or o.education_visibility == "public"}
    matches = {o.id for o in owners if o.id not in visible and o.education_visibility == "matches"}
    if not matches or viewer_id is None:
        return visible
    as_driver = select(RideRequest.passenger_id).join(Ride, RideRequest.ride_id == Ride.id).where(
        RideRequest.status == "accepted", Ride.driver_id == viewer_id, RideRequest.passenger_id.in_(matches))
    as_passenger = select(Ride.driver_id).join(RideRequest, RideRequest.ride_id == Ride.id).where(
        RideRequest.status == "accepted", RideRequest.passenger_id == viewer_id, Ride.driver_id.in_(matches))
    return visible | set(db.session.scalars(as_driver.union(as_passenger)))


def get_user(user_id: int) -> User:
    user = db.session.get(User, user_id)
    if user is None:
        raise BusinessRuleError("User not found.")
    return user
