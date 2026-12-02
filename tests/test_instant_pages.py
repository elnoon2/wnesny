"""Instant "Ride now" / "Drive now" pages, the two state endpoints, navigation and front-end safety rules."""

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Notification, RideRequest
from app.models.base import local_now
from app.services import request_service
from tests.factories import make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
JS = ROOT / "app" / "static" / "js"
EVIL = """<script>alert("x")</script> O'Neil"""


def html(response) -> str:
    assert response.status_code == 200
    return response.get_data(as_text=True)


def json_script(page: str, element_id: str):
    match = re.search(rf'<script type="application/json" id="{element_id}">(.*?)</script>', page, re.S)
    assert match, element_id
    return match.group(1), json.loads(match.group(1))


def instant_ride(driver, fresh=True, **overrides):
    seen = local_now() if fresh else local_now() - timedelta(minutes=10)
    return make_ride(driver, mode="instant", departure_time=local_now(),
                     origin=overrides.pop("origin", "Current location"),
                     destination=overrides.pop("destination", "Smart Village"),
                     origin_lat=30.04439, origin_lng=31.23575, destination_lat=30.07327, destination_lng=31.34587,
                     current_lat=30.04439, current_lng=31.23575, location_updated_at=seen, **overrides)


def instant_request(ride, passenger, status="pending", seconds=30, **overrides):
    req = RideRequest(ride=ride, passenger=passenger, status=status, is_instant=True,
                      offer_expires_at=local_now() + timedelta(seconds=seconds),
                      pickup_text=overrides.get("pickup_text", "Arkan Plaza gate"), pickup_lat=30.05314, pickup_lng=31.2544,
                      dropoff_text=overrides.get("dropoff_text", "Smart Village gate 2"), dropoff_lat=30.06355,
                      dropoff_lng=31.3219)
    db.session.add(req)
    db.session.flush()
    return req


# ---- Pages ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/instant/drive", "/instant/ride"])
def test_instant_pages_require_login(client, url):
    response = client.get(url)
    assert response.status_code == 302 and "/login" in response.headers["Location"]


@pytest.mark.parametrize("url, script, state_url", [
    ("/instant/drive", "js/instant_driver.js", "/api/instant/driver/state"),
    ("/instant/ride", "js/instant_passenger.js", "/api/instant/passenger/state"),
])
def test_instant_pages_render_with_config_leaflet_and_notes(app, client_for, url, script, state_url):
    page = html(client_for(make_user()).get(url))
    _, config = json_script(page, "instant-config")
    assert config["stateUrl"] == state_url and config["offerTtl"] == app.config["INSTANT_OFFER_TTL_S"]
    assert "leaflet@1.9.4/dist/leaflet.js" in page and 'integrity="sha256-' in page
    assert "js/instant_common.js" in page and script in page
    assert "works while this page stays open and your screen stays on" in page
    assert "Browsers share your location only on localhost or HTTPS." in page
    assert 'data-csrf-token="' in page


def test_driver_page_has_manual_position_and_buttons(app, client_for):
    page = html(client_for(make_user()).get("/instant/drive"))
    for text in ("Go online", "Go offline", "Use my location", "drag the amber", "Accept", "Decline",
                 "Complete ride", "Open chat", "You appear offline. Resume to receive requests.", "Resume"):
        assert text in page, text
    assert 'id="tpl-badge-online"' in page and "wn-status--online" in page


def test_passenger_page_has_pickers_states_and_meeting_point_note(app, client_for):
    page = html(client_for(make_user()).get("/instant/ride"))
    for text in ("Request ride", "Cancel request", "Cancel ride", "Message", "Use my location", "Try again",
                 "No drivers are available near you right now.", "Rate your driver",
                 "Choose a public meeting point, not your home address."):
        assert text in page, text
    assert page.count("data-picker") == 2
    assert "wn-sheet" in page and "wn-status--waiting" in page


def test_leaflet_is_not_loaded_on_unrelated_pages(app, client_for):
    assert "leaflet.js" not in html(client_for(make_user()).get("/"))


# ---- Navigation ---------------------------------------------------------------------------------------------

def test_navigation_enables_ride_now_and_adds_drive_now(app, client_for):
    page = html(client_for(make_user()).get("/"))
    assert page.count('href="/instant/ride"') >= 3          # top bar, tab bar, home page
    assert page.count('href="/instant/drive"') >= 2         # account menu, home page
    assert "Soon" not in page and "wn-soon" not in page and 'aria-disabled="true"' not in page
    assert 'id="instant-actions"' in page


def test_ride_now_tab_is_marked_current_on_its_page(app, client_for):
    page = html(client_for(make_user()).get("/instant/ride"))
    assert 'href="/instant/ride" aria-current="page"' in page


# ---- Driver state ----------------------------------------------------------------------------------------------

def test_driver_state_is_null_when_offline(app, client_for):
    me = make_user()
    db.session.commit()
    assert client_for(me).get("/api/instant/driver/state").get_json() == {"ride": None, "accepted": None}


def test_driver_state_returns_the_online_ride(app, client_for):
    driver = make_user()
    ride = instant_ride(driver)
    db.session.commit()
    state = client_for(driver).get("/api/instant/driver/state").get_json()
    assert state["accepted"] is None
    assert state["ride"]["id"] == ride.id and state["ride"]["destination"] == "Smart Village"
    assert state["ride"]["position"] == {"lat": 30.04439, "lng": 31.23575}
    assert state["ride"]["fresh"] is True and state["ride"]["updated_at"]


def test_driver_state_says_when_the_position_is_stale(app, client_for):
    driver = make_user()
    instant_ride(driver, fresh=False)
    db.session.commit()
    assert client_for(driver).get("/api/instant/driver/state").get_json()["ride"]["fresh"] is False


def test_driver_state_includes_accepted_passenger_with_private_points(app, client_for):
    driver, passenger = make_user(), make_user(name="Nour Salah")
    ride = instant_ride(driver)
    req = instant_request(ride, passenger, status="accepted")
    db.session.commit()
    accepted = client_for(driver).get("/api/instant/driver/state").get_json()["accepted"]
    assert accepted["request_id"] == req.id and accepted["passenger_name"] == "Nour Salah"
    assert accepted["points"] == request_service.private_points(req, driver)
    assert accepted["points"]["pickup"]["label"] == "Arkan Plaza gate"
    assert accepted["chat_url"] == f"/requests/{req.id}/chat"


def test_driver_state_never_shows_another_users_ride(app, client_for):
    driver, other = make_user(), make_user()
    ride = instant_ride(driver)
    instant_request(ride, make_user(), status="accepted")
    db.session.commit()
    assert client_for(other).get("/api/instant/driver/state").get_json() == {"ride": None, "accepted": None}


# ---- Passenger state ------------------------------------------------------------------------------------------

def test_passenger_state_is_null_without_a_request(app, client_for):
    me = make_user()
    db.session.commit()
    assert client_for(me).get("/api/instant/passenger/state").get_json() == {"request": None}


def test_passenger_state_returns_a_waiting_request(app, client_for):
    passenger = make_user()
    req = instant_request(instant_ride(make_user(name="Karim")), passenger)
    db.session.commit()
    data = client_for(passenger).get("/api/instant/passenger/state").get_json()["request"]
    assert data["request_id"] == req.id
    assert data["status"]["state"] == "waiting" and data["status"]["driver_name"] == "Karim"
    assert 0 < data["status"]["seconds_left"] <= 30
    assert data["status"]["driver_location"] is None
    assert data["points"]["pickup"]["label"] == "Arkan Plaza gate"


def test_passenger_state_returns_accepted_with_live_driver_position(app, client_for):
    passenger = make_user()
    req = instant_request(instant_ride(make_user()), passenger, status="accepted")
    db.session.commit()
    status = client_for(passenger).get("/api/instant/passenger/state").get_json()["request"]["status"]
    assert status["state"] == "accepted" and status["request_id"] == req.id
    assert status["driver_location"]["lat"] == 30.04439 and status["location_age_s"] is not None


def test_passenger_state_is_null_after_the_passenger_withdrew(app, client_for):
    passenger = make_user()
    req = instant_request(instant_ride(make_user()), passenger)
    db.session.commit()
    request_service.cancel_request(req.id, passenger)
    assert client_for(passenger).get("/api/instant/passenger/state").get_json() == {"request": None}


def test_passenger_state_shows_a_completed_ride_for_the_review_link(app, client_for):
    passenger = make_user()
    ride = instant_ride(make_user())
    instant_request(ride, passenger, status="accepted")
    ride.status = "completed"
    db.session.commit()
    status = client_for(passenger).get("/api/instant/passenger/state").get_json()["request"]["status"]
    assert status["state"] == "completed" and status["ride_id"] == ride.id


def test_live_driver_position_is_only_for_the_accepted_passenger(app, client_for):
    driver, passenger, other = make_user(), make_user(), make_user()
    ride = instant_ride(driver)
    req = instant_request(ride, passenger, status="accepted")
    db.session.commit()
    assert client_for(other).get("/api/instant/passenger/state").get_json() == {"request": None}
    assert client_for(other).get(f"/api/instant/requests/{req.id}/status").status_code == 404
    assert client_for(driver).get("/api/instant/passenger/state").get_json() == {"request": None}
    body = client_for(other).get("/api/instant/driver/state").get_data(as_text=True)
    assert "30.0" not in body


def test_waiting_passenger_does_not_get_the_driver_position(app, client_for):
    passenger = make_user()
    instant_request(instant_ride(make_user()), passenger)
    db.session.commit()
    status = client_for(passenger).get("/api/instant/passenger/state").get_json()["request"]["status"]
    assert status["driver_location"] is None and status["location_age_s"] is None


# ---- Notification link -------------------------------------------------------------------------------------------

def test_instant_request_notification_links_to_the_drive_page(app):
    driver, passenger = make_user(), make_user()
    ride = instant_ride(driver)
    db.session.commit()
    request_service.create_request(ride.id, passenger, pickup_text="Gate", pickup_lat=30.05314, pickup_lng=31.2544,
                                   dropoff_text="Mall", dropoff_lat=30.06355, dropoff_lng=31.3219,
                                   offer_expires_at=local_now() + timedelta(seconds=30))
    note = db.session.query(Notification).filter_by(type="instant_request").one()
    assert note.link == "/instant/drive"


# ---- Front-end safety ---------------------------------------------------------------------------------------------

NEW_FILES = [JS / "instant_common.js", JS / "instant_driver.js", JS / "instant_passenger.js", JS / "map.js",
             TEMPLATES / "instant" / "drive.html", TEMPLATES / "instant" / "ride.html"]


def test_new_js_and_templates_never_assign_inner_html():
    for path in NEW_FILES:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text), path.name
        assert "insertAdjacentHTML" not in text and "document.write" not in text, path.name


@pytest.mark.parametrize("url", ["/instant/drive", "/instant/ride"])
def test_rendered_instant_pages_have_no_inner_html(app, client_for, url):
    assert "innerHTML" not in html(client_for(make_user()).get(url))


def test_instant_templates_use_only_sprite_icons_and_no_emoji():
    sprite = (ROOT / "app" / "static" / "icons" / "tabler-sprite.svg").read_text(encoding="utf-8")
    symbols = set(re.findall(r'<symbol[^>]*id="([^"]+)"', sprite))
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐]")
    for path in (TEMPLATES / "instant").glob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not emoji.search(text), path.name
        assert set(re.findall(r"icon\(\s*'([a-z0-9-]+)'", text)) <= symbols, path.name
    for name in ("steering-wheel", "current-location", "broadcast", "power", "refresh", "wifi-off"):
        assert name in symbols
    assert "LICENSE-tabler" in sprite or "MIT" in sprite


def test_user_text_is_escaped_in_pages_and_json(app, client_for):
    driver = make_user(name=EVIL)
    passenger = make_user(name=EVIL)
    ride = instant_ride(driver, destination=EVIL)
    instant_request(ride, passenger, status="accepted", pickup_text=EVIL)
    db.session.commit()
    for user, url in ((driver, "/instant/drive"), (passenger, "/instant/ride")):
        page = html(client_for(user).get(url))
        assert '<script>alert("x")' not in page
        assert "&lt;script&gt;alert(" in page                    # the account name in the header
        raw, _ = json_script(page, "instant-config")
        assert "</" not in raw and "<script" not in raw
    driver_state = client_for(driver).get("/api/instant/driver/state")
    assert driver_state.mimetype == "application/json"
    assert driver_state.get_json()["ride"]["destination"] == EVIL
    assert driver_state.get_json()["accepted"]["points"]["pickup"]["label"] == EVIL
    passenger_state = client_for(passenger).get("/api/instant/passenger/state")
    assert passenger_state.mimetype == "application/json"
    assert passenger_state.get_json()["request"]["status"]["driver_name"] == EVIL


def test_posts_without_csrf_token_are_still_rejected(app, client_for):
    driver = make_user()
    ride = instant_ride(driver)
    instant_request(ride, make_user(), status="accepted")
    db.session.commit()
    c = client_for(driver)
    assert c.post("/api/instant/location", json={"lat": 30.0, "lng": 31.0}).status_code == 400
    assert c.post("/api/instant/offline", json={}).status_code == 400
    assert c.post(f"/rides/{ride.id}/complete").status_code == 400
    assert c.post(f"/rides/{ride.id}/complete", headers={"X-CSRFToken": c.csrf_token}).status_code == 302


def test_state_endpoints_take_no_parameters_and_need_login(client):
    for url in ("/api/instant/driver/state", "/api/instant/passenger/state"):
        response = client.get(url)
        assert response.status_code == 302 and "/login" in response.headers["Location"]
