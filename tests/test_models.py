"""Database-level constraints. Business rules themselves are tested at the service layer."""

from datetime import datetime, timedelta, timezone
from itertools import count

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db, load_user
from app.models import Review, Ride, RideRequest, User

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
        origin="Sheikh Zayed",
        destination="Badya University",
        departure_time=datetime.now(timezone.utc) + timedelta(days=1),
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


# 1. One accepted request per ride (partial unique index)


def test_second_accepted_request_on_same_ride_is_rejected(app):
    ride = make_ride(make_user())
    make_request(ride, make_user(), status="accepted")

    with pytest.raises(IntegrityError):
        make_request(ride, make_user(), status="accepted")
    db.session.rollback()


def test_many_pending_and_rejected_requests_are_allowed_beside_one_accepted(app):
    ride = make_ride(make_user())
    make_request(ride, make_user(), status="accepted")
    for status in ("pending", "pending", "rejected", "rejected", "cancelled"):
        make_request(ride, make_user(), status=status)

    db.session.commit()

    assert db.session.query(RideRequest).filter_by(ride_id=ride.id).count() == 6


def test_accepted_requests_on_different_rides_are_allowed(app):
    passenger = make_user()
    make_request(make_ride(make_user()), passenger, status="accepted")
    make_request(make_ride(make_user()), passenger, status="accepted")

    db.session.commit()


# 2. Rating range check constraint


@pytest.mark.parametrize("rating", [0, 6])
def test_rating_outside_1_to_5_is_rejected(app, rating):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.add(Review(ride=ride, reviewer=passenger, reviewee=driver, rating=rating))

    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()


@pytest.mark.parametrize("rating", [1, 5])
def test_rating_at_bounds_is_allowed(app, rating):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.add(Review(ride=ride, reviewer=passenger, reviewee=driver, rating=rating))

    db.session.commit()


# 3. Unique email


def test_duplicate_email_is_rejected(app):
    make_user(email="sara@example.com")

    with pytest.raises(IntegrityError):
        make_user(email="sara@example.com")
    db.session.rollback()


# 4. One request per passenger per ride


def test_passenger_cannot_request_same_ride_twice(app):
    ride = make_ride(make_user())
    passenger = make_user()
    make_request(ride, passenger)

    with pytest.raises(IntegrityError):
        make_request(ride, passenger, status="rejected")
    db.session.rollback()


def test_passenger_can_request_different_rides(app):
    passenger = make_user()
    make_request(make_ride(make_user()), passenger)
    make_request(make_ride(make_user()), passenger)

    db.session.commit()


# user_loader


def test_user_loader_returns_user_by_id_or_none(app):
    user = make_user()
    db.session.commit()

    assert load_user(str(user.id)) == user
    assert load_user("999999") is None
    assert load_user("not-a-number") is None
