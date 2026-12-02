"""Authorization: a signed-in stranger (not the driver, passenger or admin) is refused on every route that reads
private data or changes state, and nothing in the database changes. Also: the instant ride page and quote limits."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import FareQuote, Notification, Payment
from app.models.base import local_now
from app.services import fare_service, geo_service
from tests.factories import make_message, make_request, make_ride, make_user

PICKUP = (30.03823, 31.21136)   # Dokki Square
DROPOFF = (30.04439, 31.23575)  # Tahrir Square
DRIVER_START = (30.02671, 31.20564)
ROUTE = {"points": [list(PICKUP), list(DROPOFF)], "distance_m": 4100, "duration_s": 600}


@pytest.fixture
def world(app, monkeypatch):
    """A scheduled ride with an accepted passenger (chat, payment, notification, quote) and an instant ride with a
    pending request. Returns a dict of the people and ids."""
    monkeypatch.setattr(geo_service, "get_route", lambda *args: dict(ROUTE))
    driver, passenger, stranger = make_user(name="Dina"), make_user(name="Rana"), make_user(name="Sam")
    ride = make_ride(driver, origin="Dokki", destination="Downtown", origin_lat=PICKUP[0], origin_lng=PICKUP[1],
                     destination_lat=DROPOFF[0], destination_lng=DROPOFF[1], distance_m=4100, duration_s=600,
                     route_geometry="[[30.03823,31.21136],[30.04439,31.23575]]")
    accepted = make_request(ride, passenger, status="accepted")
    make_message(accepted, passenger, "See you at the gate")
    payment = Payment(request_id=accepted.id, payer_id=passenger.id, payee_id=driver.id, amount_piasters=2500,
                      method="cash", method_label="Cash", status="pending", reference="WN-TEST-0001")
    notification = Notification(user_id=passenger.id, type="request_accepted", text="Accepted", link=f"/rides/{ride.id}")
    db.session.add_all([payment, notification])
    instant = make_ride(make_user(name="Omar"), mode="instant", origin="Here", destination="Tahrir",
                        origin_lat=DRIVER_START[0], origin_lng=DRIVER_START[1], destination_lat=DROPOFF[0],
                        destination_lng=DROPOFF[1], departure_time=local_now())
    instant_request = make_request(instant, passenger, status="pending")
    instant_request.is_instant = True
    db.session.commit()
    quote = fare_service.create_quote(passenger, None, "Dokki Square", *PICKUP, "Tahrir Square", *DROPOFF,
                                     mode="instant")
    return dict(driver=driver, passenger=passenger, stranger=stranger, ride=ride.id, request=accepted.id,
                payment=payment.id, notification=notification.id, quote=quote.id, instant=instant.id,
                instant_request=instant_request.id, instant_driver=instant.driver, passenger_id=passenger.id)


def snapshot() -> dict:
    """Every row of every table, as plain tuples."""
    return {table.name: sorted(map(tuple, db.session.execute(table.select()).all()), key=repr)
            for table in db.metadata.sorted_tables}


# (method, url template, form/json body). The stranger is signed in but owns none of these.
PRIVATE_ROUTES = [
    ("GET", "/requests/{request}/chat", None),
    ("GET", "/requests/{request}/chat/messages", None),
    ("POST", "/requests/{request}/chat/messages", {"body": "hello"}),
    ("POST", "/requests/{request}/accept", None),
    ("POST", "/requests/{request}/reject", None),
    ("POST", "/requests/{request}/cancel", None),
    ("POST", "/requests/{request}/pay", {"method": "cash"}),
    ("GET", "/payments/{payment}", None),
    ("POST", "/payments/{payment}/confirm-cash", None),
    ("POST", "/notifications/{notification}/open", None),
    ("GET", "/api/quotes/{quote}", None),
    ("POST", "/rides/{ride}/cancel", None),
    ("POST", "/rides/{ride}/complete", None),
    ("POST", "/rides/{ride}/trip/en-route", None),
    ("POST", "/rides/{ride}/trip/arrived", None),
    ("POST", "/rides/{ride}/trip/start", {"pin": "1234"}),
    ("POST", "/rides/{ride}/trip/new-pin", None),
    ("GET", "/api/rides/{ride}/tracking", None),
    ("POST", "/api/rides/{ride}/location", {"lat": 30.0, "lng": 31.2}),
    ("GET", "/rides/{ride}/review", None),
    ("POST", "/rides/{ride}/review", {"rating": "1", "comment": "bad"}),
    ("GET", "/rides/{instant}", None),
    ("POST", "/rides/{instant}/quote", {"pickup_text": "Dokki", "pickup_lat": PICKUP[0], "pickup_lng": PICKUP[1],
                                        "dropoff_text": "Tahrir", "dropoff_lat": DROPOFF[0],
                                        "dropoff_lng": DROPOFF[1]}),
    ("POST", "/rides/{instant}/request", {"pickup_text": "Dokki", "dropoff_text": "Tahrir"}),
    ("GET", "/api/instant/requests/{instant_request}/status", None),
    ("POST", "/api/instant/requests/{instant_request}/accept", None),
    ("POST", "/api/instant/requests/{instant_request}/reject", None),
    ("POST", "/api/instant/requests/{instant_request}/cancel", None),
    ("GET", "/admin/reports", None),
    ("POST", "/admin/reports/1/resolve", {"status": "closed"}),
]


@pytest.mark.parametrize("method,template,body", PRIVATE_ROUTES, ids=[f"{m} {t}" for m, t, _ in PRIVATE_ROUTES])
def test_a_stranger_is_refused_and_nothing_changes(world, client_for, method, template, body):
    client = client_for(world["stranger"])
    url = template.format(**world)
    before = snapshot()
    if method == "GET":
        response = client.get(url)
    elif template.startswith("/api/"):
        response = client.post(url, json=body or {}, headers={"X-CSRFToken": client.csrf_token})
    else:
        response = client.post(url, data={**(body or {}), "csrf_token": client.csrf_token})
    db.session.expire_all()
    assert snapshot() == before, f"{method} {url} changed the database"
    if response.status_code == 302:
        # Refused with a flash and a redirect: never onto the private page itself.
        assert response.headers["Location"].split("?")[0].rstrip("/") != url.rstrip("/")
    else:
        assert response.status_code in (400, 403, 404, 409), f"{method} {url} answered {response.status_code}"
    text = response.get_data(as_text=True)
    assert "See you at the gate" not in text and "WN-TEST-0001" not in text
    assert str(DRIVER_START[0]) not in text


def test_an_instant_ride_page_is_hidden_from_visitors_and_strangers(world, client, client_for):
    for viewer in (client, client_for(world["stranger"])):
        response = viewer.get(f"/rides/{world['instant']}")
        assert response.status_code == 302 and "/rides" in response.headers["Location"]
        assert str(DRIVER_START[0]) not in response.get_data(as_text=True)


def test_an_instant_ride_page_opens_for_its_driver_its_passenger_and_admins(world, client_for):
    admin = make_user(is_admin=True)
    db.session.commit()
    for user in (world["instant_driver"], world["passenger"], admin):
        assert client_for(user).get(f"/rides/{world['instant']}").status_code == 200


def test_a_scheduled_ride_page_stays_public(world, client):
    assert client.get(f"/rides/{world['ride']}").status_code == 200


def _quote_body():
    return {"mode": "instant", "pickup_text": "Dokki", "pickup_lat": PICKUP[0], "pickup_lng": PICKUP[1],
            "dropoff_text": "Tahrir", "dropoff_lat": DROPOFF[0], "dropoff_lng": DROPOFF[1]}


def test_quotes_are_rate_limited_per_user(app, world, client_for):
    app.config["QUOTE_RATE_LIMIT_ENABLED"] = True
    limit, _ = app.config["QUOTE_LIMIT"]
    rider = client_for(world["passenger"])
    headers = {"X-CSRFToken": rider.csrf_token}
    codes = [rider.post("/api/quotes", json=_quote_body(), headers=headers).status_code for _ in range(limit + 1)]
    assert codes[:limit] == [201] * limit and codes[limit] == 429
    count = db.session.scalar(select(db.func.count(FareQuote.id)).where(FareQuote.user_id == world["passenger_id"]))
    assert count == limit + 1  # the fixture's quote plus the allowed ones; the refused call stored nothing
    # The ride page form is counted by the same limit and says why.
    response = rider.post(f"/rides/{world['ride']}/quote", data={"csrf_token": rider.csrf_token},
                          follow_redirects=True)
    assert "Too many price checks" in response.get_data(as_text=True)
    # Another user is not affected.
    other = client_for(world["stranger"])
    assert other.post("/api/quotes", json=_quote_body(), headers={"X-CSRFToken": other.csrf_token}).status_code == 201


def test_quote_limit_is_off_in_testing_by_default(app):
    assert app.config["QUOTE_RATE_LIMIT_ENABLED"] is False
