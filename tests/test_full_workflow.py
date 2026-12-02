"""The whole workflow through the HTTP routes, as two people would click it:
register -> answer the Arabic questions -> confirm interests -> find a compatible ride -> get a quote -> book ->
driver accepts -> on the way, arrived -> start with the passenger's PIN -> complete -> both review -> demo payment.
Report handling by an admin is tested separately (test_admin_reports.py). Routing is mocked: no network."""

import re
from datetime import timedelta

from sqlalchemy import select

from app.extensions import db
from app.models import FareQuote, Payment, Review, Ride, RideRequest, User
from app.models.base import local_now
from app.services import auth_service, geo_service, ride_service
from app.services.interest_service import seed_interests


def test_full_workflow(app, client, csrf_post, client_for, monkeypatch):
    monkeypatch.setattr(geo_service, "get_route", lambda *a: {
        "points": [[30.0202, 31.0033], [30.03, 31.1], [30.0382, 31.2114]], "distance_m": 21_000, "duration_s": 1500})
    seed_interests()
    driver = auth_service.register_user("Karim", "karim@example.com", "correct-horse-1", "quiet", accepted_terms=True, gender="female")
    ride = ride_service.create_ride(driver, "Arkan Plaza", "Tahrir Square", local_now() + timedelta(days=1),
                                    origin_lat=30.0202, origin_lng=31.0033, dest_lat=30.0444, dest_lng=31.2357,
                                    conversation_style="quiet")

    # 1. The passenger registers and lands on the optional questionnaire.
    response = csrf_post("/register", {"name": "Hana", "email": "hana@example.com", "password": "correct-horse-1",
                                       "conversation_preference": "depends", "accept_terms": "yes", "gender": "female"})
    assert response.headers["Location"] == "/welcome/interests"
    passenger = db.session.scalar(select(User).where(User.email == "hana@example.com"))
    p = client_for(passenger)

    # 2. Answers in Egyptian Arabic, then confirm the suggestions.
    p.post("/welcome/interests", data={"csrf_token": p.csrf_token, "long_talk_text": "بحب المزيكا والكورة",
                                       "ride_chat_choice": "quiet"})
    review_page = p.get("/profile/interests/suggestions").get_data(as_text=True)
    ids = re.findall(r'name="decision_(\d+)"', review_page)
    assert ids
    p.post("/profile/interests/suggestions", data={"csrf_token": p.csrf_token, **{f"decision_{i}": "accept" for i in set(ids)}})
    db.session.expire_all()
    passenger = db.session.get(User, passenger.id)
    driver = db.session.get(User, driver.id)
    assert {"Music", "Sports"} <= {i.name for i in passenger.interests}
    driver.interests = [i for i in passenger.interests if i.name == "Music"]
    db.session.commit()

    # 3. Find a compatible ride: with both map points the model ranks it and shows a match percentage.
    page = p.get("/rides").get_data(as_text=True)
    assert 'id="needs-points-note"' in page                                   # no points yet: no percentage
    page = p.get("/rides?pickup_lat=30.0202&pickup_lng=31.0033&dropoff_lat=30.0382&dropoff_lng=31.2114")         .get_data(as_text=True)
    assert "Arkan Plaza" in page and "Shares Music" in page and re.search(r"Match \d+%", page)

    # 4. Get a quote (server-side, from the route) and book with it.
    points = {"pickup_text": "Arkan Plaza", "pickup_lat": "30.0202", "pickup_lng": "31.0033",
              "dropoff_text": "Dokki Square", "dropoff_lat": "30.0382", "dropoff_lng": "31.2114"}
    p.post(f"/rides/{ride.id}/quote", data={"csrf_token": p.csrf_token, **points})
    quote = db.session.scalar(select(FareQuote))
    assert "Request to join for" in p.get(f"/rides/{ride.id}").get_data(as_text=True)
    p.post(f"/rides/{ride.id}/request", data={"csrf_token": p.csrf_token, "quote_id": quote.id, **points})
    request = db.session.scalar(select(RideRequest))
    assert request.confirmed_amount_piasters == quote.total_piasters

    # 5. The driver accepts and runs the trip; the PIN comes from the passenger's own page.
    d = client_for(driver)
    d.post(f"/requests/{request.id}/accept", data={"csrf_token": d.csrf_token})
    d.post(f"/rides/{ride.id}/trip/en-route", data={"csrf_token": d.csrf_token})
    d.post(f"/rides/{ride.id}/trip/arrived", data={"csrf_token": d.csrf_token})
    pin = re.search(r'class="wn-pin__code"[^>]*>(\d{4})<', p.get(f"/rides/{ride.id}").get_data(as_text=True)).group(1)
    d.post(f"/rides/{ride.id}/trip/start", data={"csrf_token": d.csrf_token, "pin": pin})
    p.post(f"/requests/{request.id}/pay", data={"csrf_token": p.csrf_token, "method": "demo_wallet"})
    d.post(f"/rides/{ride.id}/complete", data={"csrf_token": d.csrf_token})
    db.session.expire_all()
    assert db.session.get(Ride, ride.id).status == "completed"
    payment = db.session.scalar(select(Payment))
    assert payment.status == "paid" and payment.amount_piasters == quote.total_piasters

    # 6. Both leave a review.
    p.post(f"/rides/{ride.id}/review", data={"csrf_token": p.csrf_token, "rating": "5", "comment": "Great ride"})
    d.post(f"/rides/{ride.id}/review", data={"csrf_token": d.csrf_token, "rating": "4"})
    assert {(r.reviewer_id, r.rating) for r in db.session.scalars(select(Review))} == {(passenger.id, 5), (driver.id, 4)}
