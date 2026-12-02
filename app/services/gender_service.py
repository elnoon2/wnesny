"""The optional same-gender preference ("Only ride with people of my gender").

One rule, used by every place that pairs a driver with a passenger (scheduled search, Ride now matching, sending a
request): a pair is allowed unless one of them has the preference on and the other is not of the same gender. A
person whose gender is not set never matches someone who has the preference on.

Gender is self-declared and never shown to other users. The preference is a choice, not a verified safety guarantee.
"""

from sqlalchemy import and_, exists, false, or_

from app.exceptions import BusinessRuleError
from app.models import GENDERS, User

GENDER_LABELS = {"female": "Female", "male": "Male"}
assert set(GENDER_LABELS) == set(GENDERS)

GENDER_REQUIRED_MESSAGE = "Please choose your gender."
NEEDS_GENDER_MESSAGE = "Choose your gender first to ride with people of your gender only."
# Shown when a request is refused because of the DRIVER's preference: says why without naming anyone's gender.
DRIVER_PREFERENCE_MESSAGE = "This driver rides only with passengers of the same gender."
PASSENGER_PREFERENCE_MESSAGE = ("You chose to ride with people of your gender only, and this driver doesn't match "
                                "that. You can change this on your profile.")


def clean_gender(value, required: bool = True) -> str | None:
    value = (value or "").strip().lower()
    if not value:
        if required:
            raise BusinessRuleError(GENDER_REQUIRED_MESSAGE)
        return None
    if value not in GENDERS:
        raise BusinessRuleError(GENDER_REQUIRED_MESSAGE)
    return value


def clean_preference(same_gender_only: bool, gender: str | None) -> bool:
    if same_gender_only and gender is None:
        raise BusinessRuleError(NEEDS_GENDER_MESSAGE)
    return bool(same_gender_only)


def _accepts(person: User, other: User) -> bool:
    """Does `person`'s own preference allow riding with `other`?"""
    return not person.same_gender_only or (person.gender is not None and person.gender == other.gender)


def pair_allowed(driver: User, passenger: User) -> bool:
    return _accepts(driver, passenger) and _accepts(passenger, driver)


def check_pair(driver: User, passenger: User) -> None:
    """Raises BusinessRuleError with the reason when the pair breaks either person's preference."""
    if not _accepts(passenger, driver):
        raise BusinessRuleError(PASSENGER_PREFERENCE_MESSAGE)
    if not _accepts(driver, passenger):
        raise BusinessRuleError(DRIVER_PREFERENCE_MESSAGE)


def allowed_driver_clause(passenger: User, driver_id_column):
    """SQL condition on a driver id column (e.g. Ride.driver_id): the same rule as pair_allowed, for queries."""
    gender = passenger.gender
    if passenger.same_gender_only and gender is None:
        return false()
    if gender is None:
        driver_ok = User.same_gender_only.is_(False)
    elif passenger.same_gender_only:
        driver_ok = User.gender == gender                     # the driver must be of my gender (their pref is then met)
    else:
        driver_ok = or_(User.same_gender_only.is_(False), User.gender == gender)
    return exists().where(and_(User.id == driver_id_column, driver_ok))
