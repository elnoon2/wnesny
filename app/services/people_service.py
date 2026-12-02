"""People cards: what one rider may see about another (instant mode, ride pages).

A card is a plain dict, never a model, so the frontend can only ever get these fields. It never contains the
email or anything private. Education follows profile_service.can_view_education. Vehicle details are included
ONLY when the caller passes include_vehicle=True, which vehicle_visible() decides in one place.
"""

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import RideRequest, User
from app.services import links, profile_service, review_service, safety_service
from app.services.validation import EDUCATION_LEVEL_LABELS

BIO_MAX_LENGTH = 160


def short_bio(bio: str | None, limit: int = BIO_MAX_LENGTH) -> str | None:
    """Stripped, whitespace collapsed, and cut at a word boundary with an ellipsis when longer than `limit`."""
    text = " ".join((bio or "").split())
    if not text:
        return None
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,.;:") + "…"


def _education(owner: User, allowed: bool) -> dict | None:
    if not allowed:
        return None
    education = {
        "level": EDUCATION_LEVEL_LABELS.get(owner.education_level) if owner.education_level else None,
        "institution": owner.institution,
        "field_of_study": owner.field_of_study,
    }
    return education if any(education.values()) else None


def vehicle_visible(ride_request: RideRequest | None, viewer: User | None) -> bool:
    """The ONE rule for vehicle details: only the passenger of this request, only while it is accepted, only when
    the ride is not cancelled, and never across a block (either direction)."""
    if ride_request is None or viewer is None or getattr(viewer, "id", None) != ride_request.passenger_id:
        return False
    ride = ride_request.ride
    return (ride_request.status == "accepted" and ride.status != "cancelled"
            and not safety_service.is_blocked_between(ride.driver_id, ride_request.passenger_id))


def vehicle_of(driver: User) -> dict:
    """The driver's car as a plain dict (values may be None: "Car details not added")."""
    return {"model": driver.vehicle_model, "color": driver.vehicle_color, "plate": driver.vehicle_plate}


def person_card(viewer: User, other: User, include_vehicle: bool = False) -> dict:
    """What `viewer` may see about `other`. Shared interests are the names both have, sorted."""
    return _card(viewer, other, review_service.get_rating_summary(other),
                 profile_service.can_view_education(other, viewer), include_vehicle)


def person_cards(viewer: User, others) -> dict[int, dict]:
    """{user_id: card} for many people (no vehicle), with a fixed number of queries, never one per person:
    interests (one), ratings (one), education visibility (at most one)."""
    others = {o.id: o for o in others}
    if not others:
        return {}
    db.session.scalars(select(User).where(User.id.in_(others)).options(selectinload(User.interests))).all()
    ratings = review_service.get_rating_summaries(others)
    allowed = profile_service.education_visible_ids(others.values(), viewer)
    return {uid: _card(viewer, other, ratings[uid], uid in allowed) for uid, other in others.items()}


def _card(viewer: User, other: User, summary, education_allowed: bool, include_vehicle: bool = False) -> dict:
    mine = {i.name.casefold() for i in viewer.interests}
    theirs = sorted((i.name for i in other.interests), key=str.casefold)
    shared = [name for name in theirs if name.casefold() in mine]
    card = {
        "id": other.id,
        "name": other.name,
        "rating": {"average": summary.average, "count": summary.count} if summary.count else None,
        "shared_interests": shared,
        "other_interests": [name for name in theirs if name.casefold() not in mine],
        "other_interests_count": len(theirs) - len(shared),
        "bio": short_bio(other.bio),
        "education": _education(other, education_allowed),
        "profile_url": links.user(other.id),
    }
    if include_vehicle:
        card["vehicle"] = vehicle_of(other)
    return card


def vehicle_for_ride_page(ride, viewer: User | None) -> dict | None:
    """The driver's car for the scheduled ride page, or None when this viewer may not see it."""
    if viewer is None:
        return None
    accepted = next((r for r in ride.requests if r.status == "accepted"), None)
    return vehicle_of(ride.driver) if vehicle_visible(accepted, viewer) else None
