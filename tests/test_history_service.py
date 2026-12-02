from datetime import timedelta

from app.extensions import db
from app.models.base import local_now
from app.services import history_service
from tests.factories import make_completed_ride, make_request, make_review, make_ride, make_user


def test_history_includes_completed_and_cancelled_rides_for_both_roles(app):
    me = make_user()
    now = local_now()
    driven_done, _, my_passenger = make_completed_ride(driver=me, departure_time=now - timedelta(days=4))
    ridden_done, their_driver, _ = make_completed_ride(passenger=me, departure_time=now - timedelta(days=3))
    driven_cancelled = make_ride(me, status="cancelled", departure_time=now - timedelta(days=2))
    ridden_cancelled = make_ride(make_user(), status="cancelled", departure_time=now - timedelta(days=1))
    make_request(ridden_cancelled, me, status="accepted")
    db.session.commit()

    entries = history_service.list_ride_history(me)

    assert [e.ride for e in entries] == [ridden_cancelled, driven_cancelled, ridden_done, driven_done]  # newest first
    by_ride = {e.ride: e for e in entries}
    assert (by_ride[driven_done].role, by_ride[driven_done].other_person) == ("driver", my_passenger)
    assert (by_ride[ridden_done].role, by_ride[ridden_done].other_person) == ("passenger", their_driver)
    assert by_ride[driven_cancelled].other_person is None
    assert by_ride[ridden_cancelled].status == "cancelled"


def test_history_excludes_unrelated_cancelled_rides(app):
    me = make_user()
    pending_on_cancelled = make_ride(make_user(), status="cancelled")
    make_request(pending_on_cancelled, me, status="cancelled")  # was pending when the ride got cancelled
    rejected_on_cancelled = make_ride(make_user(), status="cancelled")
    make_request(rejected_on_cancelled, me, status="rejected")
    rejected_on_completed = make_ride(make_user(), status="completed")
    make_request(rejected_on_completed, me, status="rejected")
    make_ride(make_user(), status="cancelled")  # nothing to do with me
    db.session.commit()

    assert history_service.list_ride_history(me) == []


def test_history_excludes_open_rides(app):
    me = make_user()
    make_ride(me)
    make_request(make_ride(make_user()), me, status="accepted")
    db.session.commit()

    assert history_service.list_ride_history(me) == []


def test_history_marks_reviewed_rides(app):
    me = make_user()
    reviewed, _, passenger = make_completed_ride(driver=me)
    make_review(reviewed, me, passenger)
    not_reviewed, _, _ = make_completed_ride(driver=me)
    db.session.commit()

    entries = {e.ride: e for e in history_service.list_ride_history(me)}

    assert entries[reviewed].reviewed is True
    assert entries[not_reviewed].reviewed is False


def test_history_page_lists_entries(app, client_for):
    me = make_user()
    ride, _, passenger = make_completed_ride(driver=me, origin="History Origin")
    db.session.commit()

    html = client_for(me).get("/history").get_data(as_text=True)

    assert "History Origin" in html
    assert "Rate your passenger" in html
    assert f'href="/users/{passenger.id}"' in html


def test_history_page_empty_state(app, client_for):
    assert "No past rides yet." in client_for(make_user()).get("/history").get_data(as_text=True)
