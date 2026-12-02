"""Insert rows directly for tests (bypasses services, so any state can be built)."""

from datetime import timedelta
from itertools import count

from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now

_seq = count(1)


def make_user(**overrides) -> User:
    n = next(_seq)
    user = User(
        name=overrides.pop("name", f"User {n}"),
        email=overrides.pop("email", f"user{n}@example.com"),
        password_hash="not-a-real-hash",
        **overrides,
    )
    db.session.add(user)
    db.session.flush()
    return user


def make_ride(driver: User, **overrides) -> Ride:
    ride = Ride(
        driver=driver,
        origin=overrides.pop("origin", "Sheikh Zayed"),
        destination=overrides.pop("destination", "Badya University"),
        departure_time=overrides.pop("departure_time", local_now() + timedelta(days=1)),
        **overrides,
    )
    db.session.add(ride)
    db.session.flush()
    return ride


def make_request(ride: Ride, passenger: User, status: str = "pending") -> RideRequest:
    request = RideRequest(ride=ride, passenger=passenger, status=status)
    db.session.add(request)
    db.session.flush()
    return request


def make_message(ride_request: RideRequest, sender: User, body: str = "Hello!") -> "Message":
    from app.models import Message

    message = Message(ride_request_id=ride_request.id, sender_id=sender.id, body=body)
    db.session.add(message)
    db.session.flush()
    return message


def make_review(ride: Ride, reviewer: User, reviewee: User, rating: int = 5, comment: str | None = None):
    from app.models import Review

    review = Review(ride_id=ride.id, reviewer_id=reviewer.id, reviewee_id=reviewee.id, rating=rating, comment=comment)
    db.session.add(review)
    db.session.flush()
    return review


def start_trip(ride_id: int, driver: User):
    """Walk an accepted ride through the real trip stages up to "started" (en route, arrived, the passenger's PIN),
    as a driver must before completing it (trip_service)."""
    from app.models import Ride
    from app.services import ride_service, trip_service

    ride = db.session.get(Ride, ride_id)
    accepted = ride_service.accepted_request(ride)
    if ride.trip_stage is None:
        trip_service.mark_en_route(ride_id, driver)
    if ride.trip_stage == "en_route":
        trip_service.mark_arrived(ride_id, driver)
    if ride.trip_stage == "arrived":
        trip_service.start_trip(ride_id, driver, accepted.pickup_pin)
    return ride


def make_completed_ride(driver: User | None = None, passenger: User | None = None, **ride_overrides):
    """A completed ride with an accepted passenger. Returns (ride, driver, passenger)."""
    driver = driver or make_user()
    passenger = passenger or make_user()
    ride = make_ride(driver, status="completed", **ride_overrides)
    make_request(ride, passenger, status="accepted")
    return ride, driver, passenger
