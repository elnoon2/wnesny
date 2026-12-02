"""The step-by-step trip on the live screens (Uber style): JSON trip actions, the trip in the Drive now / Ride now
states, and the ride page's banner and auto-update. Rules themselves are tested in test_trip_service. No network."""

from datetime import datetime

import pytest

from app.extensions import db
from app.models import Ride, RideRequest
from app.models.base import set_clock
from app.services import geo_service, instant_service, request_service
from tests.factories import make_ride, make_user

START = datetime(2030, 3, 1, 8, 0, 0)
ONLINE = {"dest_text": "Nasr City", "dest_lat": 30.07327, "dest_lng": 31.34587, "current_lat": 30.04439,
          "current_lng": 31.23575}
RIDE_NOW = {"pickup_text": "Downtown gate", "pickup_lat": 30.05314, "pickup_lng": 31.2544,
            "dropoff_text": "Nasr City gate", "dropoff_lat": 30.06355, "dropoff_lng": 31.3219, "without_price": True}


@pytest.fixture(autouse=True)
def frozen(app, monkeypatch):
    set_clock(lambda: START)
    monkeypatch.setattr(geo_service, "get_route", lambda *a: {"points": [[30.04439, 31.23575], [30.07327, 31.34587]],
                                                               "distance_m": 11000, "duration_s": 900})
    yield
    set_clock(None)


def api(client, method, url, payload=None):
    if method == "GET":
        return client.get(url, headers={"Accept": "application/json"})
    return client.post(url, json=payload or {}, headers={"X-CSRFToken": client.csrf_token, "Accept": "application/json"})


@pytest.fixture
def booked(app):
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    ride = make_ride(driver)
    db.session.commit()
    request = request_service.create_request(ride.id, passenger)
    request_service.accept_request(request.id, driver)
    return ride.id, driver, passenger, request.id


# ---- JSON trip actions ----------------------------------------------------------------------------


def test_the_driver_moves_the_trip_step_by_step_with_json(app, booked, client_for):
    ride_id, driver, passenger, request_id = booked
    d = client_for(driver)
    base = f"/rides/{ride_id}/trip"

    first = api(d, "GET", base).get_json()["trip"]
    assert first["stage"] is None and first["next_stage"] == "en_route" and first["next_label"] == "I'm on my way"
    assert first["pin"] is None                                    # the driver never receives the PIN

    went = api(d, "POST", base + "/en-route")
    assert went.status_code == 200 and went.get_json()["trip"]["stage"] == "en_route"
    there = api(d, "POST", base + "/arrived").get_json()["trip"]
    assert there["stage"] == "arrived" and there["needs_pin"] is True

    pin = db.session.get(RideRequest, request_id).pickup_pin
    wrong = api(d, "POST", base + "/start", {"pin": "0000" if pin != "0000" else "1111"})
    assert wrong.status_code == 400 and "not right" in wrong.get_json()["error"]
    assert wrong.get_json()["trip"]["pin_attempts_left"] == app.config["TRIP_PIN_MAX_ATTEMPTS"] - 1
    started = api(d, "POST", base + "/start", {"pin": pin})
    assert started.status_code == 200 and started.get_json()["trip"]["stage"] == "started"
    assert started.get_json()["trip"]["next_label"] == "Complete ride"

    done = api(d, "POST", base + "/complete")
    assert done.status_code == 200 and done.get_json()["trip"]["stage"] == "completed"
    assert db.session.get(Ride, ride_id).status == "completed"


def test_steps_out_of_order_are_refused_with_json(booked, client_for):
    ride_id, driver, _, _ = booked
    d = client_for(driver)
    refused = api(d, "POST", f"/rides/{ride_id}/trip/complete")
    assert refused.status_code == 400 and "Start the ride" in refused.get_json()["error"]
    refused = api(d, "POST", f"/rides/{ride_id}/trip/arrived")
    assert refused.status_code == 400 and "can't move" in refused.get_json()["error"]
    assert db.session.get(Ride, ride_id).trip_stage is None


def test_only_the_driver_moves_the_trip(booked, client_for):
    ride_id, _, passenger, _ = booked
    response = api(client_for(passenger), "POST", f"/rides/{ride_id}/trip/en-route")
    assert response.status_code == 400 and "Only the driver" in response.get_json()["error"]


def test_trip_state_pin_only_for_the_passenger_and_nothing_for_others(booked, client_for):
    ride_id, driver, passenger, request_id = booked
    pin = db.session.get(RideRequest, request_id).pickup_pin
    mine = api(client_for(passenger), "GET", f"/rides/{ride_id}/trip").get_json()["trip"]
    assert mine["role"] == "passenger" and mine["pin"] == pin and mine["next_stage"] is None
    assert api(client_for(make_user()), "GET", f"/rides/{ride_id}/trip").get_json()["trip"] is None


def test_the_ride_page_forms_still_redirect(booked, client_for):
    ride_id, driver, _, _ = booked
    d = client_for(driver)
    response = d.post(f"/rides/{ride_id}/trip/en-route", data={"csrf_token": d.csrf_token})
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/rides/{ride_id}#trip")


# ---- the trip in Drive now / Ride now ---------------------------------------------------------------


def test_drive_now_and_ride_now_carry_the_trip(app, client_for):
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    d, p = client_for(driver), client_for(passenger)
    assert api(d, "POST", "/api/instant/online", ONLINE).status_code == 201
    asked = api(p, "POST", "/api/instant/request", RIDE_NOW).get_json()
    assert api(d, "POST", f"/api/instant/requests/{asked['request_id']}/accept").status_code == 200

    state = api(d, "GET", "/api/instant/driver/state").get_json()
    trip = state["accepted"]["trip"]
    assert trip["role"] == "driver" and trip["next_label"] == "I'm on my way" and trip["pin"] is None
    ride_id = state["ride"]["id"]

    status = api(p, "GET", f"/api/instant/requests/{asked['request_id']}/status").get_json()
    pin = db.session.get(RideRequest, asked["request_id"]).pickup_pin
    assert status["state"] == "accepted" and status["trip"]["pin"] == pin and status["trip"]["stage"] is None

    for step in ("en-route", "arrived"):
        assert api(d, "POST", f"/rides/{ride_id}/trip/{step}").status_code == 200
    status = api(p, "GET", f"/api/instant/requests/{asked['request_id']}/status").get_json()
    assert status["trip"]["stage"] == "arrived" and status["trip"]["pin"] == pin
    assert api(d, "POST", f"/rides/{ride_id}/trip/start", {"pin": pin}).status_code == 200
    status = api(p, "GET", f"/api/instant/requests/{asked['request_id']}/status").get_json()
    assert status["trip"]["stage"] == "started" and status["trip"]["pin"] is None   # one-time PIN, used

    assert api(d, "POST", f"/rides/{ride_id}/trip/complete").status_code == 200
    status = api(p, "GET", f"/api/instant/requests/{asked['request_id']}/status").get_json()
    assert status["state"] == "completed" and status["trip"]["stage"] == "completed"
    assert "payment" in status                                      # pay (if not yet) on the "arrived" screen
    assert api(d, "GET", "/api/instant/driver/state").get_json()["ride"] is None   # the instant ride is over


def test_live_screens_have_the_trip_panels(app, client_for):
    user = make_user()
    drive = client_for(user).get("/instant/drive").get_data(as_text=True)
    for marker in ('id="acc-trip-panel"', 'id="trip-next"', 'id="trip-start-form"', 'id="trip-pin"', '"tripUrl"'):
        assert marker in drive, marker
    ride = client_for(make_user()).get("/instant/ride").get_data(as_text=True)
    for marker in ('id="live-trip"', 'id="live-steps"', 'id="live-pin"', 'id="done-pay"'):
        assert marker in ride, marker


def test_ride_page_shows_the_trip_banner_and_updates_itself(booked, client_for):
    ride_id, driver, passenger, _ = booked
    page = client_for(passenger).get(f"/rides/{ride_id}").get_data(as_text=True)
    assert "Trip in progress" in page and "Your PIN is below." in page
    assert "js/trip_watch.js" in page and f'data-trip-url="/rides/{ride_id}/trip"' in page
    page = client_for(driver).get(f"/rides/{ride_id}").get_data(as_text=True)
    assert "Trip in progress" in page and "Next: I&#39;m on my way." in page
    assert "Trip in progress" not in client_for(make_user()).get(f"/rides/{ride_id}").get_data(as_text=True)


def test_trip_actions_on_a_missing_ride_or_with_a_bad_body_never_fail(booked, client_for):
    ride_id, driver, _, _ = booked
    d = client_for(driver)
    for step in ("en-route", "arrived", "start", "complete", "new-pin"):
        response = api(d, "POST", f"/rides/999999/trip/{step}")
        assert response.status_code == 400 and response.get_json()["trip"] is None
    assert api(d, "GET", "/rides/999999/trip").status_code == 404
    bad = d.post(f"/rides/{ride_id}/trip/start", data="[1, 2]", content_type="application/json",
                 headers={"X-CSRFToken": d.csrf_token, "Accept": "application/json"})
    assert bad.status_code == 400 and "error" in bad.get_json()
