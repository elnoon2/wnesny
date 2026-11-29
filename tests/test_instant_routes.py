"""Instant JSON API. Fake clocks, no network."""

from datetime import datetime, timedelta

import pytest

from app.extensions import db
from app.models import Ride, RideRequest
from app.models.base import set_clock
from app.services import geo_service
from tests.factories import make_user

START = datetime(2030, 3, 1, 8, 0, 0)
# Supported map points: the driver drives Downtown -> Nasr City; the passenger rides between them.
ONLINE = {"dest_text": "Nasr City", "dest_lat": 30.07327, "dest_lng": 31.34587, "current_lat": 30.04439,
          "current_lng": 31.23575}
RIDE_NOW = {"pickup_text": "Downtown gate", "pickup_lat": 30.05314, "pickup_lng": 31.2544,
            "dropoff_text": "Nasr City gate", "dropoff_lat": 30.06355, "dropoff_lng": 31.3219}


class Fake:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


@pytest.fixture(autouse=True)
def frozen(app, monkeypatch):
    clock = Fake(START)
    set_clock(clock)
    monkeypatch.setattr(geo_service, "get_route", lambda *a: {"points": [[30.04439, 31.23575], [30.07327, 31.34587]],
                                                               "distance_m": 11000, "duration_s": 900})
    yield clock
    set_clock(None)


def api(client, method, url, payload=None):
    headers = {"X-CSRFToken": client.csrf_token}
    if method == "GET":
        return client.get(url)
    return client.post(url, json=payload or {}, headers=headers)


# ---- Access, CSRF, errors ------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "url"), [
    ("POST", "/api/instant/online"), ("POST", "/api/instant/location"), ("POST", "/api/instant/offline"),
    ("GET", "/api/instant/incoming"), ("POST", "/api/instant/requests/1/accept"),
    ("POST", "/api/instant/requests/1/reject"), ("POST", "/api/instant/request"),
    ("GET", "/api/instant/requests/1/status"), ("POST", "/api/instant/requests/1/cancel"),
])
def test_endpoints_need_login(client, csrf_post, method, url):
    response = client.get(url) if method == "GET" else csrf_post(url)

    assert response.status_code == 302 and response.headers["Location"].startswith("/login")


@pytest.mark.parametrize("url", ["/api/instant/online", "/api/instant/request", "/api/instant/offline"])
def test_post_without_csrf_is_rejected(app, client_for, url):
    response = client_for(make_user()).post(url, json=ONLINE)

    assert response.status_code == 400
    assert db.session.query(Ride).count() == 0


def test_errors_are_json(app, client_for):
    c = client_for(make_user())

    bad = api(c, "POST", "/api/instant/online", {"dest_text": "X"})
    offline = api(c, "POST", "/api/instant/offline")
    nobody = api(c, "POST", "/api/instant/request", RIDE_NOW)

    for response in (bad, offline, nobody):
        assert response.status_code == 400 and response.is_json
    assert offline.get_json() == {"error": "You are not online."}
    # The same first sentence, plus why: here nobody is online at all.
    assert nobody.get_json() == {"error": "No drivers are available near you right now. "
                                          "No driver is online right now. Try again in a few minutes."}


# ---- Full flow -----------------------------------------------------------------------------------


def test_full_flow_through_the_api(app, client_for, frozen):
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    d, p = client_for(driver), client_for(passenger)

    went_online = api(d, "POST", "/api/instant/online", ONLINE)
    assert went_online.status_code == 201 and went_online.get_json()["mode"] == "instant"
    assert went_online.get_json()["has_route"] is True

    asked = api(p, "POST", "/api/instant/request", RIDE_NOW)
    assert asked.status_code == 201
    status = asked.get_json()
    assert status["state"] == "waiting" and status["seconds_left"] == 30 and status["driver_location"] is None
    request_id = status["request_id"]

    incoming = api(d, "GET", "/api/instant/incoming").get_json()["requests"]
    assert [r["request_id"] for r in incoming] == [request_id]
    assert incoming[0]["passenger_name"] == "Passenger Pat"
    assert incoming[0]["points"]["dropoff"]["label"] == "Nasr City gate"

    assert api(d, "POST", f"/api/instant/requests/{request_id}/accept").get_json() == {"request_id": request_id,
                                                                                        "status": "accepted"}
    frozen.value = START + timedelta(seconds=4)
    assert api(d, "POST", "/api/instant/location", {"lat": 30.0, "lng": 31.01}).get_json()["ok"] is True

    live = api(p, "GET", f"/api/instant/requests/{request_id}/status").get_json()
    assert live["state"] == "accepted" and live["driver_location"]["lng"] == 31.01

    third = client_for(make_user())
    assert api(third, "GET", f"/api/instant/requests/{request_id}/status").status_code == 404
    assert api(d, "GET", f"/api/instant/requests/{request_id}/status").status_code == 404  # not the driver's to read

    off = api(d, "POST", "/api/instant/offline")
    assert off.get_json()["status"] == "cancelled"
    assert api(p, "GET", f"/api/instant/requests/{request_id}/status").get_json()["state"] == "cancelled"


def test_reject_and_cancel_through_the_api(app, client_for):
    driver, passenger, other = make_user(), make_user(), make_user()
    d, p = client_for(driver), client_for(passenger)
    api(d, "POST", "/api/instant/online", ONLINE)
    request_id = api(p, "POST", "/api/instant/request", RIDE_NOW).get_json()["request_id"]

    assert api(client_for(other), "POST", f"/api/instant/requests/{request_id}/cancel").status_code == 404
    assert api(p, "POST", f"/api/instant/requests/{request_id}/cancel").get_json()["status"] == "cancelled"
    assert api(d, "POST", f"/api/instant/requests/{request_id}/reject").status_code == 400


def test_user_text_in_json_is_returned_as_data(app, client_for):
    driver, passenger = make_user(), make_user(name="<script>alert('x')</script>")
    d = client_for(driver)
    api(d, "POST", "/api/instant/online", ONLINE)
    api(client_for(passenger), "POST", "/api/instant/request", dict(RIDE_NOW, pickup_text="<b>Gate</b>"))

    response = api(d, "GET", "/api/instant/incoming")

    assert response.mimetype == "application/json"  # never rendered as HTML
    [item] = response.get_json()["requests"]
    assert item["passenger_name"] == "<script>alert('x')</script>"
    assert item["points"]["pickup"]["label"] == "<b>Gate</b>"


# ---- Rate limits ---------------------------------------------------------------------------------


def test_location_updates_are_limited_to_one_per_three_seconds(app, client_for):
    app.config["INSTANT_RATE_LIMIT_ENABLED"] = True
    mono = Fake(1000.0)
    app.extensions["instant_location_limiter"].clock = mono
    driver = make_user()
    d = client_for(driver)
    api(d, "POST", "/api/instant/online", ONLINE)

    assert api(d, "POST", "/api/instant/location", {"lat": 30.0, "lng": 31.0}).status_code == 200
    mono.value += 2.9
    limited = api(d, "POST", "/api/instant/location", {"lat": 30.0, "lng": 31.0})
    assert limited.status_code == 429 and "error" in limited.get_json()
    mono.value += 0.2
    assert api(d, "POST", "/api/instant/location", {"lat": 30.0, "lng": 31.0}).status_code == 200


def test_refused_instant_requests_do_not_use_up_the_limit(app, client_for):
    app.config["INSTANT_RATE_LIMIT_ENABLED"] = True
    app.extensions["instant_request_limiter"].clock = Fake(1000.0)
    p = client_for(make_user())

    codes = [api(p, "POST", "/api/instant/request", RIDE_NOW).status_code for _ in range(10)]

    assert codes == [400] * 10  # no drivers: refused every time, never limited


def test_created_instant_requests_are_limited_to_six_per_hour(app, client_for):
    app.config["INSTANT_RATE_LIMIT_ENABLED"] = True
    mono = Fake(1000.0)
    limiter = app.extensions["instant_request_limiter"]
    limiter.clock = mono
    driver, passenger = make_user(), make_user()
    d, p = client_for(driver), client_for(passenger)
    api(d, "POST", "/api/instant/online", ONLINE)
    for _ in range(5):                     # five requests already created this hour
        limiter.hit(f"user:{passenger.id}")

    asked = api(p, "POST", "/api/instant/request", RIDE_NOW)
    assert asked.status_code == 201        # the sixth is created and counted
    api(p, "POST", f"/api/instant/requests/{asked.get_json()['request_id']}/cancel")
    limited = api(p, "POST", "/api/instant/request", RIDE_NOW)
    assert limited.status_code == 429 and "Too many Ride now requests" in limited.get_json()["error"]
    mono.value += 3601
    assert api(p, "POST", "/api/instant/request", RIDE_NOW).status_code != 429   # the window has passed


def test_rate_limits_are_off_by_default_in_testing(app):
    assert app.config["INSTANT_RATE_LIMIT_ENABLED"] is False
