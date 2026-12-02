import re
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Interest, Ride
from app.models.base import local_now
from tests.factories import start_trip, make_request, make_ride, make_user


def html_of(response) -> str:
    return response.get_data(as_text=True)


from app.services import geo_service  # noqa: E402


def new_ride_form(**overrides):
    data = {
        "origin": "Sheikh Zayed",
        "destination": "Badya University",
        "departure_time": (local_now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
        "notes": "Meet at the main gate.",
        # Supported map points (both are required): Sheikh Zayed -> 6th of October.
        "origin_lat": "30.02562", "origin_lng": "30.98684", "destination_lat": "29.97245", "destination_lng": "30.94481",
    }
    data.update(overrides)
    return data


# Access


@pytest.mark.parametrize("url", ["/rides/new", "/rides/mine"])
def test_pages_require_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?next=")


@pytest.mark.parametrize("action", ["cancel", "complete"])
def test_driver_actions_require_login(client, csrf_post, action):
    ride = make_ride(make_user())
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/{action}")

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")
    assert db.session.get(Ride, ride.id).status == "open"


def test_browse_and_detail_are_public(client):
    ride = make_ride(make_user(name="Driver Dina"))
    db.session.commit()

    assert client.get("/rides").status_code == 200
    detail = client.get(f"/rides/{ride.id}")
    assert detail.status_code == 200
    assert "Driver Dina" in html_of(detail)


def test_driver_actions_reject_get(logged_in_client):
    assert logged_in_client.get("/rides/1/cancel").status_code == 405


# Browse and search


def test_browse_lists_open_future_rides_and_hides_others(client):
    driver = make_user()
    make_ride(driver, origin="Visible Origin")
    make_ride(driver, origin="Cancelled Origin", status="cancelled")
    make_ride(driver, origin="Past Origin", departure_time=local_now() - timedelta(hours=2))
    db.session.commit()

    html = html_of(client.get("/rides"))

    assert "Visible Origin" in html
    assert "Cancelled Origin" not in html
    assert "Past Origin" not in html


def test_browse_search_filters_and_keeps_query_in_form(client):
    driver = make_user()
    make_ride(driver, origin="Sheikh Zayed", destination="Badya University")
    make_ride(driver, origin="Maadi", destination="Smart Village")
    db.session.commit()

    html = html_of(client.get("/rides?origin=zayed&destination=&date="))

    assert "Badya University" in html
    assert "Smart Village" not in html
    assert 'value="zayed"' in html


def test_browse_shows_empty_state(client):
    html = html_of(client.get("/rides?origin=Nowhere"))

    assert "No rides match your search." in html


def test_browse_with_invalid_date_flashes_error(client):
    response = client.get("/rides?date=not-a-date")

    assert response.status_code == 200
    assert "Please enter a valid date." in html_of(response)


def test_browse_hides_my_own_rides(logged_in_client, user):
    make_ride(user, origin="My Own Origin")
    make_ride(make_user(), origin="Someone Else Origin")
    db.session.commit()

    html = html_of(logged_in_client.get("/rides"))

    assert "Someone Else Origin" in html
    assert "My Own Origin" not in html


# Offer a ride


def test_offer_ride_creates_ride_and_redirects_to_details(logged_in_client, csrf_post, user, monkeypatch):
    monkeypatch.setattr(geo_service, "get_route", lambda *a: {"points": [[30.02562, 30.98684], [29.97245, 30.94481]],
                                                              "distance_m": 9000, "duration_s": 900})
    response = csrf_post("/rides/new", new_ride_form())

    ride = db.session.query(Ride).one()
    assert response.status_code == 302
    assert response.headers["Location"] == f"/rides/{ride.id}"
    assert ride.driver_id == user.id
    assert "Your ride has been published." in html_of(logged_in_client.get(f"/rides/{ride.id}"))


def test_offer_ride_page_has_datetime_local_input(logged_in_client):
    html = html_of(logged_in_client.get("/rides/new"))

    assert 'type="datetime-local"' in html
    assert 'name="csrf_token"' in html


def test_offer_ride_with_past_time_flashes_error_and_keeps_input(logged_in_client, csrf_post):
    past = (local_now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")

    response = csrf_post("/rides/new", new_ride_form(departure_time=past, origin="Kept Origin"))

    assert response.status_code == 400
    assert "Departure time must be in the future." in html_of(response)
    assert 'value="Kept Origin"' in html_of(response)
    assert db.session.query(Ride).count() == 0


def test_offer_ride_without_csrf_token_is_rejected(logged_in_client):
    response = logged_in_client.post("/rides/new", data=new_ride_form())

    assert response.status_code == 400
    assert db.session.query(Ride).count() == 0


# My rides


def test_my_rides_lists_all_my_rides_with_status_badges(logged_in_client, user):
    make_ride(user, origin="Open Origin")
    make_ride(user, origin="Cancelled Origin", status="cancelled")
    make_ride(user, origin="Completed Origin", status="completed")
    make_ride(make_user(), origin="Not Mine")
    db.session.commit()

    html = html_of(logged_in_client.get("/rides/mine"))

    for text in ("Open Origin", "Cancelled Origin", "Completed Origin",
                 "wn-status--open", "wn-status--cancelled", "wn-status--completed"):
        assert text in html
    assert "Not Mine" not in html


# Details page


def test_detail_shows_driver_public_info_and_hides_private_education(client):
    driver = make_user(name="Omar", bio="I love long drives.", institution="Secret University",
                       education_visibility="private")
    driver.interests = [Interest(name="Hiking")]
    ride = make_ride(driver, notes="Two seats, no smoking.")
    db.session.commit()

    html = html_of(client.get(f"/rides/{ride.id}"))

    for text in ("Omar", "I love long drives.", "Hiking", "Two seats, no smoking.", "Sheikh Zayed", "Open"):
        assert text in html
    assert "Secret University" not in html
    assert driver.email not in html


def test_detail_shows_public_education(client):
    driver = make_user(institution="Badya University", education_level="bachelor", education_visibility="public")
    ride = make_ride(driver)
    db.session.commit()

    html = html_of(client.get(f"/rides/{ride.id}"))

    assert "Badya University" in html
    assert "Bachelor&#39;s" in html or "Bachelor's" in html


def test_detail_for_missing_ride_redirects_with_message(client):
    response = client.get("/rides/9999", follow_redirects=True)

    assert response.request.path == "/rides"
    assert "Ride not found." in html_of(response)


def _has_driver_buttons(html: str) -> bool:
    return bool(re.search(r"/cancel\"", html)) and bool(re.search(r"/complete\"", html))


def test_driver_sees_cancel_and_complete_on_open_ride(logged_in_client, user):
    ride = make_ride(user)
    db.session.commit()

    page = html_of(logged_in_client.get(f"/rides/{ride.id}"))
    # Before a passenger is accepted and the trip is started with the PIN, only Cancel is offered.
    assert '/cancel"' in page and '/complete"' not in page

    make_request(ride, make_user(), status="accepted")
    db.session.commit()
    start_trip(ride.id, user)
    page = html_of(logged_in_client.get(f"/rides/{ride.id}"))
    # Once started: Complete ride, and a started ride can no longer be cancelled.
    assert '/complete"' in page and '/cancel"' not in page


def test_other_users_do_not_see_driver_buttons(logged_in_client):
    ride = make_ride(make_user())
    db.session.commit()

    assert not _has_driver_buttons(html_of(logged_in_client.get(f"/rides/{ride.id}")))


@pytest.mark.parametrize("status", ["cancelled", "completed"])
def test_driver_does_not_see_buttons_on_closed_ride(logged_in_client, user, status):
    ride = make_ride(user, status=status)
    db.session.commit()

    assert not _has_driver_buttons(html_of(logged_in_client.get(f"/rides/{ride.id}")))


# Cancel / complete through routes


def test_driver_can_cancel_via_route(logged_in_client, csrf_post, user):
    ride = make_ride(user)
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/cancel", follow_redirects=True)

    assert "The ride has been cancelled." in html_of(response)
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "cancelled"


def test_non_driver_cancel_via_route_is_refused_with_message(logged_in_client, csrf_post):
    ride = make_ride(make_user())
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/cancel", follow_redirects=True)

    assert "Only the driver can cancel this ride." in html_of(response)
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "open"


def test_complete_without_passenger_via_route_shows_message(logged_in_client, csrf_post, user):
    ride = make_ride(user)
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/complete", follow_redirects=True)

    assert "once a passenger has been accepted" in html_of(response)
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "open"


def test_complete_with_accepted_passenger_via_route(logged_in_client, csrf_post, user):
    ride = make_ride(user)
    make_request(ride, make_user(), status="accepted")
    db.session.commit()
    start_trip(ride.id, user)  # en route, arrived, started with the PIN

    response = csrf_post(f"/rides/{ride.id}/complete", follow_redirects=True)

    assert "The ride has been marked as completed." in html_of(response)
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "completed"


@pytest.mark.parametrize("action", ["cancel", "complete"])
def test_driver_actions_without_csrf_token_are_rejected(logged_in_client, user, action):
    ride = make_ride(user)
    make_request(ride, make_user(), status="accepted")
    db.session.commit()

    response = logged_in_client.post(f"/rides/{ride.id}/{action}")

    assert response.status_code == 400
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "open"


# Navbar and home


def test_navbar_and_home_link_to_rides(client, logged_in_client):
    html = html_of(logged_in_client.get("/"))

    assert 'href="/rides"' in html
    assert 'href="/rides/new"' in html
    assert 'href="/rides/mine"' in html
    assert "Find a ride" in html


# ---- Maps on ride pages --------------------------------------------------------------------------

import json  # noqa: E402

from app.services import geo_service  # noqa: E402

LEAFLET_JS = "leaflet@1.9.4/dist/leaflet.js"


def json_script(html: str, element_id: str):
    match = re.search(rf'<script type="application/json" id="{re.escape(element_id)}">(.*?)</script>', html, re.S)
    return match and match.group(1)


def test_offer_ride_with_map_points_stores_coordinates_and_route(logged_in_client, csrf_post, monkeypatch):
    monkeypatch.setattr(geo_service, "get_route",
                        lambda *a: {"points": [[30.04439, 31.23575], [30.07327, 31.34587]], "distance_m": 24000,
                                    "duration_s": 2100})

    csrf_post("/rides/new", new_ride_form(origin_lat="30.04439", origin_lng="31.23575",
                                          destination_lat="30.07327", destination_lng="31.34587"))

    ride = db.session.query(Ride).one()
    assert (ride.origin_lat, ride.destination_lng, ride.distance_m) == (30.04439, 31.34587, 24000)


def test_offer_ride_without_map_points_is_refused(logged_in_client, csrf_post):
    response = csrf_post("/rides/new", new_ride_form(origin_lat="", origin_lng="", destination_lat="",
                                                     destination_lng=""))

    assert db.session.query(Ride).count() == 0
    assert "matching needs both points" in html_of(response)


def test_offer_ride_with_half_given_point_is_rejected_and_keeps_input(logged_in_client, csrf_post):
    response = csrf_post("/rides/new", new_ride_form(origin_lng=""))

    assert response.status_code == 400
    assert "both latitude and longitude are needed" in html_of(response)
    assert db.session.query(Ride).count() == 0


def test_offer_ride_page_has_pickers_and_public_meeting_point_note(logged_in_client):
    html = html_of(logged_in_client.get("/rides/new"))

    assert html.count("data-picker") == 2
    assert 'name="origin_lat"' in html and 'name="destination_lng"' in html
    assert "Choose a public meeting point, not your home address." in html
    assert LEAFLET_JS in html and 'integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="' in html


def test_detail_shows_map_distance_and_time_only_with_coordinates(client):
    driver = make_user()
    with_map = make_ride(driver, origin_lat=30.0, origin_lng=31.0, destination_lat=30.1, destination_lng=31.1,
                         route_geometry="[[30.0,31.0],[30.1,31.1]]", distance_m=24000, duration_s=2100)
    without_map = make_ride(driver)
    db.session.commit()

    html = html_of(client.get(f"/rides/{with_map.id}"))
    data = json.loads(json_script(html, "ride-map-data"))
    assert data["route"] == [[30.0, 31.0], [30.1, 31.1]]
    assert [p["kind"] for p in data["points"]] == ["origin", "destination"]
    assert "about 24 km, about 35 min" in html
    assert LEAFLET_JS in html

    plain = html_of(client.get(f"/rides/{without_map.id}"))
    assert "ride-map" not in plain and LEAFLET_JS not in plain and "about 2" not in plain


def test_ride_list_shows_map_available_badge(client):
    make_ride(make_user(), origin="With Map", origin_lat=30.0, origin_lng=31.0)
    make_ride(make_user(), origin="No Map")
    db.session.commit()

    html = html_of(client.get("/rides"))
    assert html.count("Map available") == 1


def test_place_name_with_quotes_and_script_is_rendered_safely(client):
    nasty = "O'Reilly \"Cafe\" </script><script>alert(1)</script>"
    ride = make_ride(make_user(), origin=nasty, origin_lat=30.0, origin_lng=31.0)
    db.session.commit()

    html = html_of(client.get(f"/rides/{ride.id}"))

    assert "<script>alert(1)</script>" not in html
    raw_json = json_script(html, "ride-map-data")
    assert "</script>" not in raw_json and "'" not in raw_json  # tojson escapes them inside the script tag
    assert json.loads(raw_json)["points"][0]["label"] == nasty  # ...and the data still round-trips exactly
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_map_js_uses_text_content_never_inner_html(app):
    with app.open_resource("static/js/map.js") as f:
        source = f.read().decode("utf-8")

    assert "textContent" in source
    assert "innerHTML" not in source.replace("never innerHTML", "")
    assert "eval(" not in source
