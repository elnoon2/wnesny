"""Pre-booking quotes: server-side price from the route, expiry, ownership, matching details, payment amount."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import FareQuote, Payment, RideRequest
from app.models.base import local_now, set_clock
from app.services import fare_service, geo_service, payment_service, request_service
from tests.factories import make_request, make_ride, make_user

PICKUP = (30.03823, 31.21136)   # Dokki Square
DROPOFF = (30.04439, 31.23575)  # Tahrir Square
ROUTE = {"points": [[30.03823, 31.21136], [30.0412, 31.222], [30.04439, 31.23575]], "distance_m": 4100,
         "duration_s": 600}


@pytest.fixture
def routed(monkeypatch):
    calls = []

    def fake_route(*args):
        calls.append(args)
        return dict(ROUTE)

    monkeypatch.setattr(geo_service, "get_route", fake_route)
    return calls


@pytest.fixture
def ride(app):
    driver = make_user()
    ride = make_ride(driver, origin="Mohandessin", destination="Downtown", origin_lat=30.05326, origin_lng=31.20186,
                     destination_lat=30.0618, destination_lng=31.246, distance_m=9000, duration_s=1200,
                     route_geometry="[[30.05326,31.20186],[30.0382,31.2114],[30.0444,31.2357],[30.0618,31.246]]")
    db.session.commit()
    return ride


def quote_for(user, ride):
    return fare_service.create_quote(user, ride.id, "Dokki Square", *PICKUP, "Tahrir Square", *DROPOFF)


def send(user, ride, quote_id, pickup=PICKUP, dropoff=DROPOFF):
    return request_service.create_request(ride.id, user, "Dokki Square", *pickup, "Tahrir Square", *dropoff,
                                          quote_id=quote_id)


def test_quote_is_priced_on_the_server_with_a_breakdown(app, ride, routed):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    expected = fare_service.quote_price(4100, 600, "shared", ride.departure_time)
    assert quote.total_piasters == expected["total_piasters"] > 0
    assert quote.ride_mode == "shared" and quote.status == "active"
    assert quote.expires_at == quote.created_at + timedelta(minutes=app.config["QUOTE_TTL_MIN"])
    view = fare_service.quote_view(quote, passenger)
    assert view["comparison"]["mode"] == "instant"
    assert view["comparison"]["total_piasters"] > quote.total_piasters  # instant fare differs from the contribution
    assert view["route"] and len(routed) == 1
    assert fare_service.quote_view(quote, make_user()) is None  # private to its owner


def test_confirming_stores_the_amount_and_payment_uses_it(app, ride, routed):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    request = send(passenger, ride, quote.id)
    assert request.confirmed_amount_piasters == quote.total_piasters and request.quote_id == quote.id
    assert db.session.get(FareQuote, quote.id).status == "confirmed"
    request_service.accept_request(request.id, ride.driver)
    payment = payment_service.create_payment(request.id, passenger, "demo_wallet")
    assert payment.status == "paid" and payment.amount_piasters == quote.total_piasters


def test_expired_quote_is_refused(app, ride, routed):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    later = local_now() + timedelta(minutes=app.config["QUOTE_TTL_MIN"], seconds=1)
    set_clock(lambda: later)
    try:
        with pytest.raises(BusinessRuleError, match="expired"):
            send(passenger, ride, quote.id)
    finally:
        set_clock(None)
    assert db.session.scalar(select(func.count()).select_from(RideRequest)) == 0
    assert db.session.get(FareQuote, quote.id).status == "active"


@pytest.mark.parametrize("pickup,dropoff", [((30.039, 31.2114), DROPOFF), (PICKUP, (30.05, 31.24))])
def test_changed_pickup_or_dropoff_is_refused(app, ride, routed, pickup, dropoff):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    with pytest.raises(BusinessRuleError, match="changed since the price was calculated"):
        send(passenger, ride, quote.id, pickup, dropoff)


def test_someone_elses_quote_looks_missing(app, ride, routed):
    quote = quote_for(make_user(), ride)
    with pytest.raises(BusinessRuleError, match="Quote not found"):
        send(make_user(), ride, quote.id)


def test_quote_for_another_ride_is_refused(app, ride, routed):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    other = make_ride(make_user(), origin_lat=ride.origin_lat, origin_lng=ride.origin_lng,
                      destination_lat=ride.destination_lat, destination_lng=ride.destination_lng)
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="another ride"):
        send(passenger, other, quote.id)


def test_repeated_confirmation_never_creates_a_second_request(app, ride, routed):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    send(passenger, ride, quote.id)
    with pytest.raises(BusinessRuleError):
        send(passenger, ride, quote.id)
    assert db.session.scalar(select(func.count()).select_from(RideRequest)) == 1


def test_used_quote_cannot_be_reused_on_another_ride(app, ride, routed):
    passenger = make_user()
    quote = quote_for(passenger, ride)
    send(passenger, ride, quote.id)
    with pytest.raises(BusinessRuleError, match="already used"):
        fare_service.claim_quote(quote.id, passenger, ride, PICKUP, DROPOFF)


def test_routing_failure_saves_no_quote(app, ride, monkeypatch):
    def down(*args):
        raise BusinessRuleError(geo_service.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(geo_service, "get_route", down)
    with pytest.raises(BusinessRuleError, match="calculate the road route"):
        quote_for(make_user(), ride)
    assert db.session.scalar(select(func.count()).select_from(FareQuote)) == 0


def test_quote_needs_a_priceable_trip_and_a_requestable_ride(app, ride, routed):
    # Without points, a ride with a map route is priced for the whole ride (its own stored route).
    whole = fare_service.create_quote(make_user(), ride.id, "Somewhere", None, None, "Else", None, None)
    assert whole.distance_m == ride.distance_m and not routed
    # A ride without a map route cannot be priced without both points; "Ride now" always needs both.
    plain = make_ride(make_user())
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="no map route"):
        fare_service.create_quote(make_user(), plain.id)
    with pytest.raises(BusinessRuleError, match="Choose your pickup"):
        fare_service.create_quote(make_user(), None, "A", 30.0, 31.0, "B", None, None, mode="instant")
    with pytest.raises(BusinessRuleError, match="your own ride"):
        quote_for(ride.driver, ride)


def test_existing_request_without_a_quote_keeps_the_old_contribution(app, ride):
    passenger = make_user()
    request = make_request(ride, passenger, status="accepted")
    db.session.commit()
    assert request.confirmed_amount_piasters is None
    payment = payment_service.create_payment(request.id, passenger, "cash")
    assert payment.amount_piasters == fare_service.suggest_contribution(ride, request)
    assert db.session.scalar(select(func.count()).select_from(Payment)) == 1


def test_quote_routes_and_json_endpoint(app, ride, routed, client_for):
    passenger = make_user()
    c = client_for(passenger)
    form = {"csrf_token": c.csrf_token, "pickup_text": "Dokki Square", "pickup_lat": PICKUP[0], "pickup_lng": PICKUP[1],
            "dropoff_text": "Tahrir Square", "dropoff_lat": DROPOFF[0], "dropoff_lng": DROPOFF[1]}
    assert c.post(f"/rides/{ride.id}/quote", data=form).status_code == 302
    page = c.get(f"/rides/{ride.id}").get_data(as_text=True)
    assert 'id="quote-breakdown"' in page and "shared-ride contribution" in page and "instant ride fare" in page
    quote = db.session.scalar(select(FareQuote))
    response = c.post("/api/quotes", json={k: v for k, v in form.items() if k != "csrf_token"} | {"ride_id": ride.id},
                      headers={"X-CSRFToken": c.csrf_token})
    assert response.status_code == 201 and response.get_json()["quote"]["total_piasters"] == quote.total_piasters
    assert c.get(f"/api/quotes/{quote.id}").status_code == 200
    assert client_for(make_user()).get(f"/api/quotes/{quote.id}").status_code == 404
    # Confirm through the page form.
    c.post(f"/rides/{ride.id}/request", data={**form, "quote_id": quote.id})
    request = db.session.scalar(select(RideRequest))
    assert request.confirmed_amount_piasters == quote.total_piasters
