"""Regression: two simultaneous dispatches must never offer the same passenger's trip to two drivers.

The race is reproduced deterministically: while the first dispatch is choosing a candidate, a second status check
runs dispatch to completion (as another web request would) and commits its own offer. The first dispatch then tries
to offer the trip to the next driver. Before the fix both offers were saved (two drivers asked); now the one-pending-
instant-offer index refuses the second and the first call returns the winner's offer.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.extensions import db
from app.models import Notification, RideRequest
from app.models.base import set_clock
from app.services import geo_service, instant_service
from tests.factories import make_user

START = datetime(2030, 3, 1, 8, 0, 0)


class FakeNow:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


@pytest.fixture
def now(app, monkeypatch):
    fake = FakeNow()
    set_clock(fake)

    def fake_route(o_lat, o_lng, d_lat, d_lng):
        return {"points": [[o_lat, o_lng], [d_lat, d_lng]], "distance_m": 10000, "duration_s": 900}

    monkeypatch.setattr(geo_service, "get_route", fake_route)
    yield fake
    set_clock(None)


def _pending_instant(passenger):
    return db.session.scalar(select(func.count()).select_from(RideRequest).where(
        RideRequest.passenger_id == passenger.id, RideRequest.is_instant.is_(True), RideRequest.status == "pending"))


def test_simultaneous_dispatch_offers_only_one_driver(now, monkeypatch):
    drivers = [make_user(name=f"Driver {i}") for i in range(3)]
    for i, driver in enumerate(drivers):
        instant_service.go_online(driver, "Nasr City", 30.07327, 31.34587, 30.04439, 31.23575 + i * 0.001)
    passenger = make_user()
    first = instant_service.request_now(passenger, "Arkan gate", 30.05314, 31.2544, "Badya gate", 30.06355, 31.3219)

    now.now += timedelta(seconds=31)  # the first offer expired: both status checks will dispatch
    real_find = instant_service.find_candidates
    state = {"raced": False}

    def find_then_race(*args, **kwargs):
        candidates = real_find(*args, **kwargs)
        if not state["raced"]:
            state["raced"] = True
            instant_service.advance_dispatch(first.id, passenger)   # the "other request" wins the race
            # It offered candidates[0]; the losing call will now try a DIFFERENT driver (the old bug).
            return candidates[1:]
        return candidates

    monkeypatch.setattr(instant_service, "find_candidates", find_then_race)
    result = instant_service.advance_dispatch(first.id, passenger)

    assert _pending_instant(passenger) == 1
    offered = db.session.scalars(select(Notification.user_id).where(Notification.type == "instant_request")).all()
    assert len(offered) == 2  # the first (expired) offer and exactly ONE new offer
    winner = db.session.scalar(select(RideRequest).where(RideRequest.passenger_id == passenger.id,
                                                         RideRequest.status == "pending"))
    assert result.id == winner.id


def test_new_search_after_no_driver_retires_the_stale_offer(now):
    driver = make_user()
    instant_service.go_online(driver, "Nasr City", 30.07327, 31.34587, 30.04439, 31.23575)
    passenger = make_user()
    first = instant_service.request_now(passenger, "Arkan gate", 30.05314, 31.2544, "Badya gate", 30.06355, 31.3219)
    now.now += timedelta(seconds=31)
    assert instant_service.get_instant_status(first.id, passenger)["state"] == "no_driver"  # stays pending, expired

    other = make_user()
    instant_service.go_online(other, "Nasr City", 30.07327, 31.34587, 30.04439, 31.23675)
    second = instant_service.request_now(passenger, "Arkan gate", 30.05314, 31.2544, "Badya gate", 30.06355, 31.3219)
    db.session.expire_all()
    assert db.session.get(RideRequest, first.id).status == "cancelled"
    assert second.status == "pending" and _pending_instant(passenger) == 1


def test_database_refuses_two_pending_instant_offers(now):
    from sqlalchemy.exc import IntegrityError
    from tests.factories import make_ride
    passenger = make_user()
    for _ in range(2):
        db.session.add(RideRequest(ride=make_ride(make_user(), mode="instant"), passenger=passenger, status="pending",
                                   is_instant=True, offer_expires_at=START))
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()
