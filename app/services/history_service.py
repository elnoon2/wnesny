"""Ride history and the dashboard summary."""

from dataclasses import dataclass

from sqlalchemy import func, or_, select

from app.extensions import db
from app.models import Review, Ride, RideRequest, User
from app.models.base import local_now
from app.services import chat_service, instant_service, notification_service, review_service, ride_service


@dataclass
class RideEntry:
    ride: Ride
    role: str  # "driver" or "passenger"
    other_person: User | None  # the accepted passenger (for a driver) or the driver (for a passenger)
    status: str
    reviewed: bool = False
    given_rating: int | None = None  # the stars THIS user gave on this ride (their own review only)


def _rides_taken_part_in(user: User, *conditions):
    """Rides where the user is the driver or the passenger of the ride's accepted request."""
    accepted = (RideRequest.ride_id == Ride.id) & (RideRequest.status == "accepted")
    return (
        select(Ride)
        .outerjoin(RideRequest, accepted)
        .where(or_(Ride.driver_id == user.id, RideRequest.passenger_id == user.id), *conditions)
        .distinct()
    )


def _entry(ride: Ride, user: User) -> RideEntry:
    if ride.driver_id == user.id:
        accepted = ride_service.accepted_request(ride)
        return RideEntry(ride, "driver", accepted.passenger if accepted else None, ride.status)
    return RideEntry(ride, "passenger", ride.driver, ride.status)


def list_ride_history(user: User) -> list[RideEntry]:
    """Completed and cancelled rides the user took part in, newest first.

    A cancelled ride where the user only had a pending or rejected request is not part of their history.
    """
    query = _rides_taken_part_in(user, Ride.status.in_(("completed", "cancelled"))).order_by(
        Ride.departure_time.desc(), Ride.id.desc()
    )
    rides = list(db.session.scalars(query))
    given = dict(db.session.execute(
        select(Review.ride_id, Review.rating).where(Review.reviewer_id == user.id,
                                                    Review.ride_id.in_([r.id for r in rides]))
    ).all())
    entries = []
    for ride in rides:
        entry = _entry(ride, user)
        entry.reviewed = ride.id in given
        entry.given_rating = given.get(ride.id)
        entries.append(entry)
    return entries


def get_dashboard(user: User) -> dict:
    upcoming = db.session.scalars(
        _rides_taken_part_in(user, Ride.status == "open", Ride.departure_time > local_now())
        .order_by(Ride.departure_time.asc(), Ride.id.asc())
    ).all()

    pending_incoming = db.session.scalar(
        select(func.count()).select_from(RideRequest).join(Ride, RideRequest.ride_id == Ride.id)
        .where(Ride.driver_id == user.id, RideRequest.status == "pending")
    )
    my_pending = db.session.scalar(
        select(func.count()).select_from(RideRequest)
        .where(RideRequest.passenger_id == user.id, RideRequest.status == "pending")
    )
    return {
        "upcoming_rides": [_entry(ride, user) for ride in upcoming],
        "pending_incoming_requests_count": pending_incoming,
        "my_pending_requests_count": my_pending,
        "unread_notifications_count": notification_service.count_unread(user),
        "active_chats": [chat for chat in chat_service.list_my_chats(user) if chat.is_active],
        "pending_reviews": review_service.list_pending_reviews(user),
        "rating": review_service.get_rating_summary(user),
        # Read-only lookups: the dashboard never writes and never advances the instant dispatch.
        "live_ride": instant_service.open_instant_ride(user),
        "instant_request": instant_service.active_instant_request(user),
    }
