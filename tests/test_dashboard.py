from datetime import timedelta

from app.extensions import db
from app.models.base import local_now
from app.services import history_service, notification_service
from tests.factories import start_trip, make_completed_ride, make_message, make_request, make_review, make_ride, make_user


def test_dashboard_counts_and_lists(app):
    me = make_user()
    now = local_now()

    # Upcoming: my open future ride, and a ride where I am the accepted passenger.
    my_ride = make_ride(me, departure_time=now + timedelta(days=2))
    make_request(my_ride, make_user())  # pending incoming 1
    make_request(my_ride, make_user())  # pending incoming 2
    make_request(my_ride, make_user(), status="rejected")
    their_ride = make_ride(make_user(), departure_time=now + timedelta(days=1))
    accepted = make_request(their_ride, me, status="accepted")
    make_message(accepted, me, "See you!")
    # Not upcoming: past, cancelled, or where I am only pending.
    make_ride(me, departure_time=now - timedelta(hours=1))
    make_ride(me, status="cancelled", departure_time=now + timedelta(days=3))
    make_request(make_ride(make_user(), departure_time=now + timedelta(days=1)), me)  # my pending 1
    # One completed ride waiting for my review, one already reviewed.
    waiting, _, _ = make_completed_ride(driver=me)
    done, _, p = make_completed_ride(driver=me)
    make_review(done, me, p)
    # Reviews I received: 4 and 5.
    for rating in (4, 5):
        ride, _, passenger = make_completed_ride(driver=me)
        make_review(ride, passenger, me, rating=rating)
    db.session.commit()
    notification_service.create_notification(me.id, "test", "one")
    notification_service.create_notification(me.id, "test", "two")
    db.session.commit()

    data = history_service.get_dashboard(me)

    assert [e.ride for e in data["upcoming_rides"]] == [their_ride, my_ride]  # soonest first
    assert [e.role for e in data["upcoming_rides"]] == ["passenger", "driver"]
    assert data["pending_incoming_requests_count"] == 2
    assert data["my_pending_requests_count"] == 1
    assert data["unread_notifications_count"] == 2
    assert [c.request for c in data["active_chats"]] == [accepted]
    assert set(data["pending_reviews"]) >= {waiting} and done not in data["pending_reviews"]
    assert data["rating"].average == 4.5 and data["rating"].count == 2


def test_dashboard_excludes_closed_chats(app):
    me = make_user()
    ride = make_ride(make_user(), status="cancelled")
    req = make_request(ride, me, status="accepted")
    make_message(req, me, "before cancel")
    db.session.commit()

    assert history_service.get_dashboard(me)["active_chats"] == []


def test_empty_dashboard(app):
    data = history_service.get_dashboard(make_user())

    assert data["upcoming_rides"] == [] and data["active_chats"] == [] and data["pending_reviews"] == []
    assert data["pending_incoming_requests_count"] == data["my_pending_requests_count"] == 0
    assert data["rating"].average is None


def test_dashboard_page_shows_counts_and_links(app, client_for):
    me = make_user(name="Dash Dana")
    my_ride = make_ride(me, origin="Upcoming Origin", departure_time=local_now() + timedelta(days=1))
    make_request(my_ride, make_user())
    waiting, _, _ = make_completed_ride(driver=me, origin="Waiting Origin")
    db.session.commit()

    html = client_for(me).get("/dashboard").get_data(as_text=True)

    assert "Hi, Dash Dana" in html
    assert "Upcoming Origin" in html
    assert "Waiting Origin" in html and f'href="/rides/{waiting.id}/review"' in html
    assert "1 request is waiting for your answer." in html  # a "Needs your attention" row (batch 2)
    assert 'href="/requests/incoming"' in html
    assert "No reviews yet" in html


def test_empty_dashboard_page(app, client_for):
    html = client_for(make_user()).get("/dashboard").get_data(as_text=True)

    # Batch 2: one calm empty state with two actions instead of three empty sections.
    assert "Nothing needs you right now." in html
    assert 'href="/rides"' in html and 'href="/rides/new"' in html
    assert "Needs your attention" not in html and "Active chats" not in html


def test_navbar_has_dashboard_and_history_links(app, client_for):
    html = client_for(make_user()).get("/").get_data(as_text=True)

    assert 'href="/dashboard"' in html and 'href="/history"' in html


def test_login_without_next_goes_to_dashboard(client, csrf_post, user):
    response = csrf_post("/login", {"email": user.email, "password": "correct-horse-1"})

    assert response.headers["Location"] == "/dashboard"


def test_completed_ride_notification_invites_rating(app):
    from app.models import Notification
    from app.services import ride_service

    driver, passenger = make_user(name="Driver Dina"), make_user()
    ride = make_ride(driver)
    make_request(ride, passenger, status="accepted")
    db.session.commit()

    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(ride.id, driver)

    n = db.session.query(Notification).filter_by(user_id=passenger.id, type="ride_completed").one()
    assert "Rate your driver, Driver Dina" in n.text
