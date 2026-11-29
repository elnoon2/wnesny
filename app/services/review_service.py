"""Review rules. See docs/development-guide.md, "Reviews".

A review is a rating from another rider about one shared ride. It is never a safety or trust score.
"""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Review, Ride, RideRequest, User
from app.services import links, notification_service, ride_service

COMMENT_MAX_LENGTH = 500
DUPLICATE_MESSAGE = "You have already reviewed this ride."
_RATING_PATTERN = re.compile(r"^\s*[1-5]\s*$")


@dataclass
class ReviewContext:
    ride: Ride
    reviewee: User | None  # who this user would review; None if they are not a participant
    role: str | None  # "driver" or "passenger" for participants
    existing_review: Review | None
    can_review: bool
    reason: str | None  # why can_review is False


def _participants(ride: Ride) -> tuple[User, User | None]:
    """The ride's driver and the passenger of its accepted request (None if nobody was accepted)."""
    accepted = ride_service.accepted_request(ride)
    return ride.driver, (accepted.passenger if accepted else None)


def _existing_review(ride: Ride, reviewer: User) -> Review | None:
    return db.session.scalar(select(Review).where(Review.ride_id == ride.id, Review.reviewer_id == reviewer.id))


def get_review_context(ride_id: int, acting_user: User | None) -> ReviewContext:
    """Everything the ride page and the review form need. All review-permission rules live here."""
    ride = ride_service.get_ride(ride_id)
    user_id = getattr(acting_user, "id", None)
    driver, passenger = _participants(ride)

    if user_id is not None and user_id == driver.id:
        role, reviewee = "driver", passenger
    elif passenger is not None and user_id == passenger.id:
        role, reviewee = "passenger", driver
    else:
        role, reviewee = None, None
    existing = _existing_review(ride, acting_user) if role else None

    if user_id is None:
        reason = "Log in to review this ride."
    elif ride.status != "completed":
        reason = "You can only review a ride after it has been completed."
    elif role is None or reviewee is None:
        reason = "Only the driver and the accepted passenger of this ride can review it."
    elif reviewee.id == user_id:
        reason = "You cannot review yourself."
    elif existing is not None:
        reason = DUPLICATE_MESSAGE
    else:
        reason = None
    return ReviewContext(ride, reviewee, role, existing, reason is None, reason)


def _parse_rating(value) -> int:
    if isinstance(value, bool):
        raise BusinessRuleError("Please choose a rating from 1 to 5 stars.")
    if isinstance(value, int) and 1 <= value <= 5:
        return value
    if isinstance(value, str) and _RATING_PATTERN.match(value):
        return int(value)
    raise BusinessRuleError("Please choose a rating from 1 to 5 stars.")


def create_review(ride_id: int, acting_user: User, rating, comment: str | None = None) -> Review:
    context = get_review_context(ride_id, acting_user)
    if not context.can_review:
        raise BusinessRuleError(context.reason)
    rating = _parse_rating(rating)
    comment = (comment or "").strip()
    if len(comment) > COMMENT_MAX_LENGTH:
        raise BusinessRuleError(f"Comment must be at most {COMMENT_MAX_LENGTH} characters.")

    ride, reviewee = context.ride, context.reviewee  # the reviewee always comes from the ride, never the form
    try:
        review = Review(ride_id=ride.id, reviewer_id=acting_user.id, reviewee_id=reviewee.id,
                        rating=rating, comment=comment or None)
        db.session.add(review)
        notification_service.create_notification(
            reviewee.id, "review_received",
            f"{acting_user.name} rated your ride {ride.origin} → {ride.destination}.",
            link=links.user(reviewee.id),
        )
        db.session.commit()
    except IntegrityError:
        # e.g. two submits at the same moment: the unique (ride, reviewer) constraint stops the second one.
        db.session.rollback()
        raise BusinessRuleError(DUPLICATE_MESSAGE) from None
    except Exception:
        db.session.rollback()
        raise
    return review


@dataclass
class RatingSummary:
    average: float | None  # None when there are no reviews (never show it as 0)
    count: int


def get_rating_summary(user: User) -> RatingSummary:
    average, count = db.session.execute(
        select(func.avg(Review.rating), func.count(Review.id)).where(Review.reviewee_id == user.id)
    ).one()
    return _summary(average, count)


def _summary(average, count) -> RatingSummary:
    if not count:
        return RatingSummary(None, 0)
    rounded = Decimal(str(average)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return RatingSummary(float(rounded), count)


def get_rating_summaries(user_ids) -> dict:
    """{user_id: RatingSummary} for many users in ONE query (users without reviews get "No reviews yet")."""
    ids = set(user_ids)
    rows = db.session.execute(
        select(Review.reviewee_id, func.avg(Review.rating), func.count(Review.id))
        .where(Review.reviewee_id.in_(ids)).group_by(Review.reviewee_id)
    ).all() if ids else []
    found = {user_id: _summary(average, count) for user_id, average, count in rows}
    return {user_id: found.get(user_id, RatingSummary(None, 0)) for user_id in ids}


def list_reviews_received(user: User) -> list[Review]:
    query = select(Review).where(Review.reviewee_id == user.id).order_by(Review.created_at.desc(), Review.id.desc())
    return list(db.session.scalars(query))


def list_pending_reviews(user: User) -> list[Ride]:
    """Completed rides the user took part in (driver or accepted passenger) and has not reviewed yet."""
    already_reviewed = exists().where(Review.ride_id == Ride.id, Review.reviewer_id == user.id)
    query = (
        select(Ride)
        .join(RideRequest, (RideRequest.ride_id == Ride.id) & (RideRequest.status == "accepted"))
        .where(
            Ride.status == "completed",
            or_(Ride.driver_id == user.id, RideRequest.passenger_id == user.id),
            ~already_reviewed,
        )
        .order_by(Ride.departure_time.desc(), Ride.id.desc())
    )
    return list(db.session.scalars(query))
