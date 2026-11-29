"""Regression for the reported "rider sees No driver available although a driver account exists".

Reproduced with two local accounts (see the report): the symptom is correct while the driver is not online, but two
integration defects made a driver who WAS there invisible or unusable:
1. Drive now placed the driver at the map centre (Cairo default) when GPS was blocked and let them go online there,
   so riders near the driver's real position got "No drivers" (instant_driver.js now refuses the placeholder).
2. The ride page sent the tracking URLs under keys live_tracking.js does not read (GET /rides/undefined), so a
   scheduled ride's driver could not share a position and the passenger's live map never loaded.
The "No drivers" answer now says WHY (offline, stale, too far, busy, another way), so a real empty result can be told
apart from a setup problem. Coordinates below are the ones used in the two-account browser run (Giza and Downtown).
"""

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models.base import set_clock
from app.services import fare_service, geo_service, instant_service, request_service
from tests.factories import make_request, make_ride, make_user

START = datetime(2030, 3, 1, 8, 0, 0)
CAIRO_UNIVERSITY = (30.02671, 31.20564)     # driver's position (as stored in the browser run)
TAHRIR = (30.04439, 31.23575)               # driver's destination and rider's drop-off
DOKKI = (30.03823, 31.21136)                # rider's pickup, about 1.3 km from the driver
ROOT = Path(__file__).resolve().parents[1]


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


@pytest.fixture
def clock(app, monkeypatch):
    c = Clock()
    set_clock(c)

    def route(o_lat, o_lng, d_lat, d_lng):   # a straight road line, 1.3 x the distance, at 30 km/h
        from app.services.tracking_service import distance_m
        metres = distance_m((o_lat, o_lng), (d_lat, d_lng)) * 1.3
        return {"points": [[o_lat, o_lng], [d_lat, d_lng]], "distance_m": int(metres), "duration_s": int(metres / 8.33)}

    monkeypatch.setattr(geo_service, "get_route", route)
    yield c
    set_clock(None)


def online(driver, at=CAIRO_UNIVERSITY, dest=TAHRIR):
    return instant_service.go_online(driver, "Tahrir Square", dest[0], dest[1], at[0], at[1])


def ride_now(rider):
    quote = fare_service.create_quote(rider, None, "Dokki Square", *DOKKI, "Tahrir Square", *TAHRIR, mode="instant")
    return instant_service.request_now(rider, "Dokki Square", *DOKKI, "Tahrir Square", *TAHRIR, quote_id=quote.id)


def test_online_nearby_driver_is_found_and_both_accounts_see_the_request(clock):
    driver, rider = make_user(name="Dina Driver"), make_user(name="Rana Rider")
    online(driver)
    request = ride_now(rider)
    assert request.ride.driver_id == driver.id
    [offer] = instant_service.list_incoming_instant(driver)                 # the driver's screen
    assert offer["request_id"] == request.id and offer["price"]["amount"] == request.confirmed_amount_piasters
    status = instant_service.get_instant_status(request.id, rider)          # the rider's screen
    assert status["state"] == "waiting" and status["driver_name"] == "Dina Driver"
    request_service.accept_request(request.id, driver)
    assert instant_service.get_instant_status(request.id, rider)["state"] == "accepted"
    assert instant_service.driver_state(driver)["accepted"]["request_id"] == request.id


@pytest.mark.parametrize("setup, reason", [
    ("nobody", "No driver is online right now."),
    ("stale", "have not shared their location in the last 60 seconds"),
    ("far", "No online driver can reach your pickup within 15 minutes right now."),
    ("busy", "already have a passenger or were already asked"),
    ("other_way", "heading another way"),
])
def test_each_ineligible_driver_gets_a_specific_reason(clock, setup, reason):
    driver, rider = make_user(), make_user()
    if setup == "stale":
        online(driver)
        clock.now += timedelta(seconds=61)
    elif setup == "far":
        online(driver, at=(29.99728, 30.96498))                             # Mall of Arabia, 6th of October
    elif setup == "busy":
        ride = online(driver)
        make_request(ride, make_user(), status="accepted")
        db.session.commit()
    elif setup == "other_way":
        online(driver, at=(30.05326, 31.20186), dest=(30.05326, 31.18835))  # Mohandessin, a short trip west
    with pytest.raises(BusinessRuleError) as error:
        ride_now(rider)
    assert error.value.message.startswith(instant_service.NO_DRIVERS_MESSAGE)
    assert reason in error.value.message


def test_offline_driver_is_excluded_and_going_online_fixes_it(clock):
    driver, rider = make_user(), make_user()
    with pytest.raises(BusinessRuleError, match="No driver is online"):
        ride_now(rider)
    online(driver)
    assert ride_now(rider).ride.driver_id == driver.id


def test_scheduled_ride_page_wires_the_tracking_urls_the_script_reads(clock, client_for):
    driver, rider = make_user(), make_user()
    ride = make_ride(driver, origin_lat=CAIRO_UNIVERSITY[0], origin_lng=CAIRO_UNIVERSITY[1],
                     destination_lat=TAHRIR[0], destination_lng=TAHRIR[1])
    make_request(ride, rider, status="accepted")
    db.session.commit()
    rider_page = client_for(rider).get(f"/rides/{ride.id}").get_data(as_text=True)
    driver_page = client_for(driver).get(f"/rides/{ride.id}").get_data(as_text=True)
    assert f'"trackingUrl": "/api/rides/{ride.id}/tracking"' in rider_page
    assert f'"locationUrl": "/api/rides/{ride.id}/location"' in driver_page
    script = (ROOT / "app" / "static" / "js" / "live_tracking.js").read_text(encoding="utf-8")
    assert "cfg.trackingUrl" in script and "cfg.locationUrl" in script


def test_drive_now_refuses_the_map_centre_placeholder():
    script = (ROOT / "app" / "static" / "js" / "instant_driver.js").read_text(encoding="utf-8")
    assert "if (!position || placeholder)" in script


def test_empty_search_with_a_time_explains_the_window(app, client_for):
    page = client_for(make_user()).get("/rides?time=09:00").get_data(as_text=True)
    assert "No rides match your search." in page
    assert "within 15 minutes of your preferred time" in page


def test_drive_now_does_not_claim_online_while_the_position_is_stale():
    script = (ROOT / "app" / "static" / "js" / "instant_driver.js").read_text(encoding="utf-8")
    stale_branch = script[script.index("if (!ride.fresh && !locationLoop.active)"):script.index("startLoops();")]
    assert 'W.setBadge(els.badge, "offline")' in stale_branch
