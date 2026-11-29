"""Regression: the passenger and the driver see the SAME amount before either side commits.

Before the fix, a scheduled request sent with "Request to join" had no amount, the driver's request card showed none,
and the amount first appeared after acceptance (computed then). "Ride now" offers had no price at all until then.
"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import FareQuote, RideRequest
from app.models.base import local_now, set_clock
from app.services import fare_service, geo_service, instant_service, payment_service, request_service
from tests.factories import make_request, make_ride, make_user

PICKUP = (30.03823, 31.21136)
DROPOFF = (30.04439, 31.23575)
ZERO = __import__("re").compile(r"(?<![\d.])0(\.00)? EGP|EGP 0")   # a price shown as zero
ROUTE = {"points": [[30.03823, 31.21136], [30.04439, 31.23575]], "distance_m": 4100, "duration_s": 600}


@pytest.fixture
def routed(monkeypatch):
    calls = []

    def fake(*args):
        calls.append(args)
        return dict(ROUTE)

    monkeypatch.setattr(geo_service, "get_route", fake)
    return calls


@pytest.fixture
def ride(app):
    ride = make_ride(make_user(), origin="Mohandessin", destination="Downtown", origin_lat=30.05326,
                     origin_lng=31.20186, destination_lat=30.0618, destination_lng=31.246, distance_m=9000,
                     duration_s=1200, route_geometry="[[30.05326,31.20186],[30.0618,31.246]]")
    db.session.commit()
    return ride


def page(client, ride):
    return client.get(f"/rides/{ride.id}").get_data(as_text=True)


# ---- Scheduled shared rides ----------------------------------------------------------------------------


def test_request_without_seen_price_is_not_sent_but_priced_first(app, ride, routed, client_for):
    """Pressing the button without a quote shows the contribution and asks to confirm; nothing is sent yet."""
    c = client_for(make_user())
    response = c.post(f"/rides/{ride.id}/request", data={"csrf_token": c.csrf_token})
    assert response.status_code == 302 and response.headers["Location"].endswith("#join")
    assert db.session.scalar(select(func.count()).select_from(RideRequest)) == 0
    quote = db.session.scalar(select(FareQuote))
    html = page(c, ride)
    assert fare_service.egp_label(quote.total_piasters) in html and "shared-ride contribution" in html.lower()
    assert f'name="quote_id" value="{quote.id}"' in html


def test_whole_ride_is_priced_without_points_and_without_network(app, ride, monkeypatch):
    def refuse(*a):
        raise AssertionError("the ride's own stored route is enough")

    monkeypatch.setattr(geo_service, "get_route", refuse)
    passenger = make_user()
    quote = fare_service.create_quote(passenger, ride.id)
    assert quote.total_piasters == fare_service.quote_price(9000, 1200, "shared", ride.departure_time)["total_piasters"]
    request = request_service.create_request(ride.id, passenger, quote_id=quote.id)
    assert request.confirmed_amount_piasters == quote.total_piasters and request.price_status == "quoted"


def test_driver_sees_the_same_amount_before_accepting_and_it_stays(app, ride, routed, client_for):
    passenger = make_user()
    quote = fare_service.create_quote(passenger, ride.id, "Dokki", *PICKUP, "Tahrir", *DROPOFF)
    request = request_service.create_request(ride.id, passenger, "Dokki", *PICKUP, "Tahrir", *DROPOFF, quote_id=quote.id)
    label = fare_service.egp_label(quote.total_piasters)
    driver = client_for(ride.driver)
    incoming = driver.get("/requests/incoming").get_data(as_text=True)
    visible = __import__("html").unescape(__import__("re").sub(r"<[^>]+>", "", incoming))
    assert f"Passenger's shared-ride contribution: {label}" in visible
    assert f" for {label}? All other pending requests for this ride will be declined." in __import__("html").unescape(incoming)
    request_service.accept_request(request.id, ride.driver)
    box = payment_service.payment_box(db.session.get(RideRequest, request.id), passenger)
    assert box["amount"] == quote.total_piasters
    assert payment_service.create_payment(request.id, passenger, "demo_wallet").amount_piasters == quote.total_piasters


def test_changed_pickup_needs_a_new_quote(app, ride, routed):
    passenger = make_user()
    quote = fare_service.create_quote(passenger, ride.id, "Dokki", *PICKUP, "Tahrir", *DROPOFF)
    with pytest.raises(BusinessRuleError, match="changed since the price was calculated"):
        request_service.create_request(ride.id, passenger, "Other", 30.0401, 31.2150, "Tahrir", *DROPOFF,
                                       quote_id=quote.id)
    # A quote for the whole ride cannot confirm a request with points either (and the other way round).
    whole = fare_service.create_quote(passenger, ride.id)
    with pytest.raises(BusinessRuleError, match="changed since the price was calculated"):
        request_service.create_request(ride.id, passenger, "Dokki", *PICKUP, "Tahrir", *DROPOFF, quote_id=whole.id)


def test_expired_quote_is_refused_and_page_offers_a_new_one(app, ride, routed, client_for):
    passenger = make_user()
    quote = fare_service.create_quote(passenger, ride.id)
    later = local_now() + timedelta(minutes=app.config["QUOTE_TTL_MIN"], seconds=5)
    set_clock(lambda: later)
    try:
        c = client_for(passenger)
        c.post(f"/rides/{ride.id}/request", data={"csrf_token": c.csrf_token, "quote_id": quote.id})
        assert db.session.scalar(select(func.count()).select_from(RideRequest)) == 0
        html = page(c, ride)
        assert "expired" in html and 'id="fare-retry"' in html
    finally:
        set_clock(None)


def test_unavailable_quote_never_shows_zero_and_offers_retry(app, ride, monkeypatch, client_for):
    def down(*a):
        raise BusinessRuleError(geo_service.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(geo_service, "get_route", down)
    c = client_for(make_user())
    form = {"csrf_token": c.csrf_token, "pickup_text": "Dokki", "pickup_lat": PICKUP[0], "pickup_lng": PICKUP[1],
            "dropoff_text": "Tahrir", "dropoff_lat": DROPOFF[0], "dropoff_lng": DROPOFF[1]}
    c.post(f"/rides/{ride.id}/request", data=form)
    assert db.session.scalar(select(func.count()).select_from(RideRequest)) == 0
    html = page(c, ride)
    assert not ZERO.search(html) and 'id="fare-retry"' in html and "calculate the road route" in html
    # The passenger may still choose to send it without a price, explicitly.
    c.post(f"/rides/{ride.id}/request", data={**form, "without_price": "1"})
    request = db.session.scalar(select(RideRequest))
    assert request.price_status == "unpriced" and request.confirmed_amount_piasters is None
    request_service.accept_request(request.id, ride.driver)
    # No amount appears after acceptance: the payment box asks to agree in the chat.
    assert payment_service.payment_box(db.session.get(RideRequest, request.id), request.passenger)["amount"] is None


def test_older_request_without_a_saved_quote_is_labelled(app, ride, client_for):
    passenger = make_user()
    make_request(ride, passenger)   # created before quotes existed: price_status is NULL
    db.session.commit()
    html = client_for(ride.driver).get("/requests/incoming").get_data(as_text=True)
    assert "Estimated contribution" in html and "sent before prices were confirmed" in html


def test_ride_without_a_route_says_why_there_is_no_price(app, client_for):
    plain = make_ride(make_user())
    db.session.commit()
    c = client_for(make_user())
    html = page(c, plain)
    assert "be calculated for this ride" in html and not ZERO.search(html)
    c.post(f"/rides/{plain.id}/request", data={"csrf_token": c.csrf_token})
    request = db.session.scalar(select(RideRequest))
    assert request is not None and request.price_status == "unpriced"


# ---- Instant rides ---------------------------------------------------------------------------------------


@pytest.fixture
def online_driver(app, monkeypatch):
    start = local_now()
    set_clock(lambda: start)
    monkeypatch.setattr(geo_service, "get_route", lambda o_lat, o_lng, d_lat, d_lng: {
        "points": [[o_lat, o_lng], [d_lat, d_lng]], "distance_m": 6000, "duration_s": 600})
    driver = make_user()
    instant_service.go_online(driver, "Nasr City", 30.07327, 31.34587, 30.04439, 31.23575)
    yield driver
    set_clock(None)


def test_instant_fare_is_shown_to_the_driver_before_accepting(app, online_driver):
    passenger = make_user()
    quote = fare_service.create_quote(passenger, None, "Gate", 30.05314, 31.2544, "Badya", 30.06355, 31.3219, mode="instant")
    request = instant_service.request_now(passenger, "Gate", 30.05314, 31.2544, "Badya", 30.06355, 31.3219, quote_id=quote.id)
    assert request.confirmed_amount_piasters == quote.total_piasters
    [offer] = instant_service.list_incoming_instant(online_driver)
    assert offer["price"]["amount"] == quote.total_piasters and offer["price"]["kind"] == "Instant ride fare"
    status = instant_service.get_instant_status(request.id, passenger)
    assert status["price"]["amount"] == quote.total_piasters


def test_instant_amount_follows_the_trip_to_the_next_driver(app, online_driver):
    from datetime import timedelta as td
    second = make_user()
    instant_service.go_online(second, "Nasr City", 30.07327, 31.34587, 30.04439, 31.23675)
    passenger = make_user()
    quote = fare_service.create_quote(passenger, None, "Gate", 30.05314, 31.2544, "Badya", 30.06355, 31.3219, mode="instant")
    first = instant_service.request_now(passenger, "Gate", 30.05314, 31.2544, "Badya", 30.06355, 31.3219, quote_id=quote.id)
    request_service.reject_request(first.id, first.ride.driver)
    nxt = instant_service.advance_dispatch(first.id, passenger)
    assert nxt.id != first.id and nxt.confirmed_amount_piasters == quote.total_piasters
    assert nxt.price_status == "quoted"
