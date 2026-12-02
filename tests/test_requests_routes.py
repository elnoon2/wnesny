import re

import pytest

from app.extensions import db
from app.models import RideRequest
from app.services import request_service
from tests.factories import make_request, make_ride, make_user


def html_of(response) -> str:
    return response.get_data(as_text=True)


def status_of(request) -> str:
    db.session.expire_all()
    return db.session.get(RideRequest, request.id).status


# Access


@pytest.mark.parametrize("url", ["/requests/incoming", "/requests/mine"])
def test_pages_require_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?next=")


@pytest.mark.parametrize("url", ["/rides/1/request", "/requests/1/accept", "/requests/1/reject", "/requests/1/cancel"])
def test_actions_require_login(client, csrf_post, url):
    response = csrf_post(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


# CSRF


def test_send_request_without_csrf_token_is_rejected(logged_in_client):
    ride = make_ride(make_user())
    db.session.commit()

    response = logged_in_client.post(f"/rides/{ride.id}/request")

    assert response.status_code == 400
    assert db.session.query(RideRequest).count() == 0


@pytest.mark.parametrize("action", ["accept", "reject"])
def test_driver_actions_without_csrf_token_are_rejected(logged_in_client, user, action):
    req = make_request(make_ride(user), make_user())
    db.session.commit()

    response = logged_in_client.post(f"/requests/{req.id}/{action}")

    assert response.status_code == 400
    assert status_of(req) == "pending"


def test_cancel_without_csrf_token_is_rejected(logged_in_client, user):
    req = make_request(make_ride(make_user()), user)
    db.session.commit()

    response = logged_in_client.post(f"/requests/{req.id}/cancel")

    assert response.status_code == 400
    assert status_of(req) == "pending"


# Sending a request


def test_send_request_and_see_status_on_ride_page(logged_in_client, csrf_post, user):
    ride = make_ride(make_user())
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/request", follow_redirects=True)

    html = html_of(response)
    assert response.request.path == f"/rides/{ride.id}"
    assert "Your request has been sent to the driver." in html
    assert "Your request:" in html and "Pending" in html
    assert "Request to join" not in html
    assert db.session.query(RideRequest).filter_by(passenger_id=user.id).count() == 1


def test_requesting_own_ride_via_route_flashes_error(logged_in_client, csrf_post, user):
    ride = make_ride(user)
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/request", follow_redirects=True)

    assert "You cannot request your own ride." in html_of(response)
    assert db.session.query(RideRequest).count() == 0


# Ride detail page


def test_detail_shows_request_button_to_logged_in_non_driver(logged_in_client):
    ride = make_ride(make_user())
    db.session.commit()

    assert "Request to join" in html_of(logged_in_client.get(f"/rides/{ride.id}"))


def test_detail_shows_login_prompt_to_anonymous_visitor(client):
    ride = make_ride(make_user())
    db.session.commit()

    html = html_of(client.get(f"/rides/{ride.id}"))
    assert "Log in to request a seat" in html
    assert "Request to join" not in html


def test_detail_hides_request_button_from_driver_and_shows_request_count(logged_in_client, user):
    ride = make_ride(user)
    make_request(ride, make_user())
    make_request(ride, make_user(), status="rejected")
    db.session.commit()

    html = html_of(logged_in_client.get(f"/rides/{ride.id}"))
    assert "Request to join" not in html
    assert "Requests (2)" in html


def test_detail_shows_full_and_hides_request_button_when_passenger_accepted(logged_in_client):
    ride = make_ride(make_user())
    make_request(ride, make_user(), status="accepted")
    db.session.commit()

    html = html_of(logged_in_client.get(f"/rides/{ride.id}"))
    assert "This ride is full" in html
    assert "Request to join" not in html


@pytest.mark.parametrize("status", ["cancelled", "completed"])
def test_detail_hides_request_button_on_closed_ride(logged_in_client, status):
    ride = make_ride(make_user(), status=status)
    db.session.commit()

    assert "Request to join" not in html_of(logged_in_client.get(f"/rides/{ride.id}"))


def test_cancel_from_ride_page_returns_to_ride_page(logged_in_client, csrf_post, user):
    ride = make_ride(make_user())
    req = make_request(ride, user)
    db.session.commit()

    response = csrf_post(f"/requests/{req.id}/cancel", {"next": f"/rides/{ride.id}"})

    assert response.headers["Location"] == f"/rides/{ride.id}"
    assert status_of(req) == "cancelled"


def test_unsafe_next_is_ignored(logged_in_client, csrf_post, user):
    req = make_request(make_ride(make_user()), user)
    db.session.commit()

    response = csrf_post(f"/requests/{req.id}/cancel", {"next": "https://evil.example"})

    assert response.headers["Location"] == "/requests/mine"


# Incoming requests (driver)


def test_incoming_groups_by_ride_with_passenger_info_and_buttons_only_for_pending(logged_in_client, user):
    ride = make_ride(user, origin="Zayed Gate")
    pending_passenger = make_user(name="Pending Paula", bio="Loves jazz.", institution="Hidden Uni",
                                  education_visibility="matches")
    make_request(ride, pending_passenger)
    make_request(ride, make_user(name="Rejected Rami"), status="rejected")
    db.session.commit()

    html = html_of(logged_in_client.get("/requests/incoming"))

    assert f'id="ride-{ride.id}"' in html
    assert "Zayed Gate" in html
    assert "Pending Paula" in html and "Loves jazz." in html and "Rejected Rami" in html
    assert "Hidden Uni" not in html  # "matches" only, and not accepted yet
    assert html.count("/accept\"") == 1
    assert html.count("/reject\"") == 1


def test_incoming_shows_education_of_accepted_passenger_with_matches_visibility(logged_in_client, user):
    make_request(make_ride(user), make_user(institution="Shared Uni", education_visibility="matches"), status="accepted")
    db.session.commit()

    assert "Shared Uni" in html_of(logged_in_client.get("/requests/incoming"))


def test_incoming_does_not_show_other_drivers_requests(logged_in_client):
    make_request(make_ride(make_user(), origin="Someone Else Origin"), make_user())
    db.session.commit()

    html = html_of(logged_in_client.get("/requests/incoming"))
    assert "Someone Else Origin" not in html
    assert "No requests yet." in html


def test_accept_confirmation_escapes_passenger_name(logged_in_client, user):
    make_request(make_ride(user), make_user(name="x');alert(1);//"))
    db.session.commit()

    html = html_of(logged_in_client.get("/requests/incoming"))
    assert "alert(1)" in html  # the name is shown...
    assert "x');alert(1)" not in html  # ...but never as raw JavaScript


def test_driver_accepts_via_route(logged_in_client, csrf_post, user):
    ride = make_ride(user)
    chosen = make_request(ride, make_user())
    other = make_request(ride, make_user())
    db.session.commit()

    response = csrf_post(f"/requests/{chosen.id}/accept", follow_redirects=True)

    assert "Request accepted." in html_of(response)
    assert status_of(chosen) == "accepted"
    assert status_of(other) == "rejected"


def test_driver_rejects_via_route(logged_in_client, csrf_post, user):
    req = make_request(make_ride(user), make_user())
    db.session.commit()

    response = csrf_post(f"/requests/{req.id}/reject", follow_redirects=True)

    assert "Request declined." in html_of(response)
    assert status_of(req) == "rejected"


def test_non_driver_cannot_accept_via_route(logged_in_client, csrf_post):
    req = make_request(make_ride(make_user()), make_user())
    db.session.commit()

    response = csrf_post(f"/requests/{req.id}/accept", follow_redirects=True)

    assert "Only the driver can accept this request." in html_of(response)
    assert status_of(req) == "pending"


def test_second_accept_via_route_shows_message(logged_in_client, csrf_post, user):
    ride = make_ride(user)
    first = make_request(ride, make_user(), status="accepted")
    late = make_request(ride, make_user())
    db.session.commit()

    response = csrf_post(f"/requests/{late.id}/accept", follow_redirects=True)

    assert "This ride already has an accepted passenger." in html_of(response)
    assert (status_of(first), status_of(late)) == ("accepted", "pending")


# My requests (passenger)


def test_my_requests_lists_with_badges_and_cancel_only_where_allowed(logged_in_client, user):
    pending = make_request(make_ride(make_user(), origin="Pending Origin"), user)
    accepted = make_request(make_ride(make_user(), origin="Accepted Origin"), user, status="accepted")
    make_request(make_ride(make_user(), origin="Rejected Origin"), user, status="rejected")
    on_closed = make_request(make_ride(make_user(), origin="Closed Origin", status="completed"), user, status="accepted")
    db.session.commit()

    html = html_of(logged_in_client.get("/requests/mine"))

    for text in ("Pending Origin", "Accepted Origin", "Rejected Origin", "Closed Origin", "wn-status--pending"):
        assert text in html
    assert f"/requests/{pending.id}/cancel" in html
    assert f"/requests/{accepted.id}/cancel" in html
    assert f"/requests/{on_closed.id}/cancel" not in html
    assert html.count("/cancel\"") == 2


def test_passenger_cancels_via_route(logged_in_client, csrf_post, user):
    req = make_request(make_ride(make_user()), user)
    db.session.commit()

    response = csrf_post(f"/requests/{req.id}/cancel", follow_redirects=True)

    assert response.request.path == "/requests/mine"
    assert "Your request has been cancelled." in html_of(response)
    assert status_of(req) == "cancelled"


def test_other_user_cannot_cancel_via_route(logged_in_client, csrf_post):
    req = make_request(make_ride(make_user()), make_user())
    db.session.commit()

    response = csrf_post(f"/requests/{req.id}/cancel", follow_redirects=True)

    assert "Only the passenger who sent this request can cancel it." in html_of(response)
    assert status_of(req) == "pending"


# Navbar


def test_navbar_has_request_links_when_logged_in(logged_in_client, client):
    html = html_of(logged_in_client.get("/"))
    assert 'href="/requests/incoming"' in html
    assert 'href="/requests/mine"' in html


def test_navbar_hides_request_links_when_logged_out(client):
    html = html_of(client.get("/"))
    assert "/requests/incoming" not in html
    assert "/requests/mine" not in html


# ---- Maps: request form and private points --------------------------------------------------------

SECRET = "Secret Spot Gate 7"


def make_request_with_points(driver=None, passenger=None):
    driver = driver or make_user(name="Driver Dina")
    passenger = passenger or make_user(name="Passenger Pat")
    ride = make_ride(driver, origin_lat=30.0, origin_lng=31.0, destination_lat=30.1, destination_lng=31.1)
    req = make_request(ride, passenger)
    req.pickup_text, req.pickup_lat, req.pickup_lng = SECRET, 30.05, 31.05
    req.dropoff_text, req.dropoff_lat, req.dropoff_lng = "Hidden Dropoff", 30.09, 31.09
    db.session.commit()
    return ride, req, driver, passenger


def test_request_form_has_optional_map_section(logged_in_client):
    ride = make_ride(make_user())
    db.session.commit()

    html = html_of(logged_in_client.get(f"/rides/{ride.id}"))

    assert 'class="collapse mt-3" id="request-points"' in html  # collapsed by default
    assert 'name="pickup_text"' in html and 'name="dropoff_lat"' in html
    assert "Choose a public meeting point, not your home address." in html


def test_send_request_with_points_through_form(logged_in_client, csrf_post, user):
    ride = make_ride(make_user())
    db.session.commit()

    csrf_post(f"/rides/{ride.id}/request", {
        "pickup_text": "Arkan gate", "pickup_lat": "30.0225312", "pickup_lng": "30.97876",
        "dropoff_text": "", "dropoff_lat": "", "dropoff_lng": "",
    })

    req = db.session.query(RideRequest).one()
    assert (req.pickup_text, req.pickup_lat, req.dropoff_text) == ("Arkan gate", 30.02253, None)


def test_send_request_with_half_point_is_rejected(logged_in_client, csrf_post):
    ride = make_ride(make_user())
    db.session.commit()

    response = csrf_post(f"/rides/{ride.id}/request", {"pickup_text": "Gate", "pickup_lat": "30"}, follow_redirects=True)

    assert "both latitude and longitude are needed" in html_of(response)
    assert db.session.query(RideRequest).count() == 0


def test_send_request_with_points_without_csrf_is_rejected(logged_in_client):
    ride = make_ride(make_user())
    db.session.commit()

    response = logged_in_client.post(f"/rides/{ride.id}/request", data={"pickup_text": "Gate"})

    assert response.status_code == 400
    assert db.session.query(RideRequest).count() == 0


def test_driver_sees_passenger_points_and_map_on_incoming(app, client_for):
    ride, req, driver, _ = make_request_with_points()

    html = html_of(client_for(driver).get("/requests/incoming"))

    assert SECRET in html and "Hidden Dropoff" in html
    assert f'id="req-map-canvas-{req.id}-data"' in html and "View on map" in html


def test_passenger_sees_own_points_on_my_requests_and_ride_page(app, client_for):
    ride, req, _, passenger = make_request_with_points()
    c = client_for(passenger)

    assert SECRET in html_of(c.get("/requests/mine"))
    assert SECRET in html_of(c.get(f"/rides/{ride.id}"))


def test_third_user_and_visitor_never_see_passenger_points(app, client, client_for):
    ride, req, driver, passenger = make_request_with_points()
    stranger = client_for(make_user())
    pages = ["/", "/rides", f"/rides/{ride.id}", f"/users/{driver.id}", f"/users/{passenger.id}",
             "/requests/incoming", "/requests/mine", "/dashboard", "/history", "/chats"]

    for page in pages:
        for label, viewer in (("stranger", stranger), ("visitor", client)):
            html = viewer.get(page, follow_redirects=True).get_data(as_text=True)
            # The public map config lists the covered area's fixed points (not user data): leave it out of the check.
            html = re.sub(r'<script type="application/json" id="map-config">.*?</script>', "", html, flags=re.S)
            assert SECRET not in html, f"{label} saw the pickup on {page}"
            assert "Hidden Dropoff" not in html, f"{label} saw the drop-off on {page}"
            assert "31.05" not in html and "30.05" not in html, f"{label} saw pickup coordinates on {page}"
