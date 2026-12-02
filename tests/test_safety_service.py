import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Block, Notification, Report, RideRequest
from app.services import (
    chat_service,
    request_service,
    review_service,
    ride_service,
    safety_service,
)
from app.services.ai_matching import SearchQuery as MatchQuery
from tests.factories import make_completed_ride, make_message, make_request, make_review, make_ride, make_user


def status_of(request):
    db.session.expire_all()
    return db.session.get(RideRequest, request.id).status


# ---- Blocking ------------------------------------------------------------------------------------


def test_cannot_block_yourself(app):
    me = make_user()

    with pytest.raises(BusinessRuleError, match="can't block yourself"):
        safety_service.block_user(me, me.id)
    assert db.session.query(Block).count() == 0


def test_cannot_block_unknown_user(app):
    with pytest.raises(BusinessRuleError, match="User not found."):
        safety_service.block_user(make_user(), 98765)


def test_blocking_twice_is_rejected(app):
    me, other = make_user(), make_user(name="Omar")
    safety_service.block_user(me, other.id)

    with pytest.raises(BusinessRuleError, match="You have already blocked Omar."):
        safety_service.block_user(me, other.id)
    assert db.session.query(Block).count() == 1


def test_block_and_unblock(app):
    me, other = make_user(), make_user()
    safety_service.block_user(me, other.id)

    assert safety_service.is_blocked_between(me.id, other.id)
    assert safety_service.is_blocked_between(other.id, me.id)  # either direction
    assert [b.blocked_id for b in safety_service.list_blocked(me)] == [other.id]
    assert safety_service.list_blocked(other) == []

    safety_service.unblock_user(me, other.id)
    assert not safety_service.is_blocked_between(me.id, other.id)
    with pytest.raises(BusinessRuleError, match="not on your blocked list"):
        safety_service.unblock_user(me, other.id)


def test_blocked_user_cannot_unblock_on_behalf_of_blocker(app):
    me, other = make_user(), make_user()
    safety_service.block_user(me, other.id)

    with pytest.raises(BusinessRuleError, match="not on your blocked list"):
        safety_service.unblock_user(other, me.id)
    assert safety_service.is_blocked_between(me.id, other.id)


def test_blocking_closes_pending_requests_in_both_directions_without_notifications(app):
    me, other, third = make_user(), make_user(), make_user()
    other_asks_me = make_request(make_ride(me), other)                       # they asked for my ride
    i_ask_other = make_request(make_ride(other), me)                         # I asked for their ride
    unrelated = make_request(make_ride(me), third)                           # someone else: untouched
    db.session.commit()
    notifications_before = db.session.query(Notification).count()

    safety_service.block_user(me, other.id)

    assert status_of(other_asks_me) == "cancelled"
    assert status_of(i_ask_other) == "cancelled"
    assert status_of(unrelated) == "pending"
    assert db.session.query(Notification).count() == notifications_before


def test_accepted_request_stays_but_chat_becomes_inactive_with_history_readable(app):
    driver, passenger = make_user(), make_user()
    request = make_request(make_ride(driver), passenger, status="accepted")
    hello = make_message(request, passenger, "Hello!")
    db.session.commit()
    assert chat_service.is_chat_active(request)

    safety_service.block_user(passenger, driver.id)  # the passenger blocks the driver

    assert status_of(request) == "accepted"
    request = db.session.get(RideRequest, request.id)
    assert chat_service.is_chat_active(request) is False
    for user in (driver, passenger):
        assert chat_service.list_messages(request.id, user) == [hello]
        with pytest.raises(BusinessRuleError, match="This conversation is closed."):
            chat_service.send_message(request.id, user, "still there?")


@pytest.mark.parametrize("who_blocks", ["driver", "passenger"])
def test_blocked_user_cannot_request_in_either_direction_and_sees_generic_message(app, who_blocks):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.commit()
    blocker, blocked = (driver, passenger) if who_blocks == "driver" else (passenger, driver)
    safety_service.block_user(blocker, blocked.id)

    with pytest.raises(BusinessRuleError) as error:
        request_service.create_request(ride.id, passenger)

    assert error.value.message == "You can't send a request for this ride."
    assert "block" not in error.value.message.lower()
    assert db.session.query(RideRequest).count() == 0
    assert request_service.ride_request_summary(ride, passenger).can_request is False


def test_requests_work_again_after_unblock(app):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.commit()
    safety_service.block_user(driver, passenger.id)
    safety_service.unblock_user(driver, passenger.id)

    assert request_service.create_request(ride.id, passenger).status == "pending"


def test_both_users_rides_disappear_from_each_others_search_and_ranking(app):
    me, other, stranger = make_user(), make_user(), make_user()
    my_ride, other_ride, stranger_ride = make_ride(me), make_ride(other), make_ride(stranger)
    db.session.commit()
    safety_service.block_user(other, me.id)  # they blocked me

    for viewer, hidden in ((me, other_ride), (other, my_ride)):
        assert hidden not in ride_service.search_rides(exclude_driver=viewer)
        assert hidden not in [r["ride"] for r in ride_service.find_matching_rides(viewer, MatchQuery())]
        assert stranger_ride in ride_service.search_rides(exclude_driver=viewer)
    # Visitors who are not logged in still see every ride.
    assert {my_ride, other_ride, stranger_ride} <= set(ride_service.search_rides())


def test_block_never_notifies_anyone(app):
    me, other = make_user(), make_user()
    make_request(make_ride(me), other, status="accepted")
    db.session.commit()

    safety_service.block_user(me, other.id)

    assert db.session.scalars(select(Notification).where(Notification.user_id == other.id)).all() == []


# ---- Reporting -----------------------------------------------------------------------------------


@pytest.fixture
def interacted(app):
    """Two users who shared a ride request (any status)."""
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    ride = make_ride(driver)
    make_request(ride, passenger, status="rejected")
    db.session.commit()
    return driver, passenger, ride


@pytest.mark.parametrize("reason", ["harassment", "unsafe_driving", "no_show", "inappropriate_messages",
                                    "fake_profile", "other"])
def test_every_valid_reason_works(interacted, reason):
    driver, passenger, ride = interacted

    report = safety_service.report_user(passenger, driver.id, reason, "  Details here.  ", ride_id=ride.id)

    assert (report.reason, report.details, report.status, report.ride_id) == (reason, "Details here.", "open", ride.id)


@pytest.mark.parametrize("reason", ["", "spam", "HARASSMENT", None])
def test_invalid_reason_is_rejected(interacted, reason):
    driver, passenger, _ = interacted

    with pytest.raises(BusinessRuleError, match="choose a reason"):
        safety_service.report_user(passenger, driver.id, reason)
    assert db.session.query(Report).count() == 0


def test_over_long_details_are_rejected_and_500_allowed(interacted):
    driver, passenger, _ = interacted

    with pytest.raises(BusinessRuleError, match="at most 500"):
        safety_service.report_user(passenger, driver.id, "other", "x" * 501)
    assert safety_service.report_user(passenger, driver.id, "other", "x" * 500).details == "x" * 500


def test_cannot_report_yourself(app):
    me = make_user()

    with pytest.raises(BusinessRuleError, match="can't report yourself"):
        safety_service.report_user(me, me.id, "other")


def test_report_without_interaction_is_rejected(app):
    with pytest.raises(BusinessRuleError, match="only report someone you have shared a ride request with"):
        safety_service.report_user(make_user(), make_user().id, "harassment")
    assert db.session.query(Report).count() == 0


def test_both_sides_of_an_interaction_can_report(interacted):
    driver, passenger, _ = interacted

    safety_service.report_user(driver, passenger.id, "no_show")
    safety_service.report_user(passenger, driver.id, "harassment")

    assert db.session.query(Report).count() == 2


def test_duplicate_open_report_is_rejected_but_allowed_after_review(interacted):
    driver, passenger, _ = interacted
    first = safety_service.report_user(passenger, driver.id, "harassment")

    with pytest.raises(BusinessRuleError, match="already reported"):
        safety_service.report_user(passenger, driver.id, "other")

    first.status = "reviewed"
    db.session.commit()
    assert safety_service.report_user(passenger, driver.id, "other").status == "open"


def test_report_ride_must_be_a_shared_ride(interacted):
    driver, passenger, _ = interacted
    other_ride = make_ride(make_user())
    db.session.commit()

    with pytest.raises(BusinessRuleError, match="choose one of the rides you shared"):
        safety_service.report_user(passenger, driver.id, "other", ride_id=other_ride.id)


def test_report_never_changes_ratings(app):
    ride, driver, passenger = make_completed_ride()
    make_review(ride, passenger, driver, rating=5)
    db.session.commit()
    before = review_service.get_rating_summary(driver)

    safety_service.report_user(passenger, driver.id, "unsafe_driving", "Too fast.")

    assert review_service.get_rating_summary(driver) == before


def test_reported_user_is_not_notified_and_nothing_is_hidden(interacted):
    driver, passenger, ride = interacted

    safety_service.report_user(passenger, driver.id, "harassment")

    assert db.session.query(Notification).filter_by(user_id=driver.id).count() == 0
    assert ride in ride_service.search_rides(exclude_driver=passenger)  # no hiding, no ban
    assert not safety_service.is_blocked_between(driver.id, passenger.id)


def test_can_report_matches_report_user_rules(interacted):
    driver, passenger, _ = interacted
    stranger = make_user()

    assert safety_service.can_report(passenger, driver)
    assert not safety_service.can_report(passenger, passenger)
    assert not safety_service.can_report(stranger, driver)
    safety_service.report_user(passenger, driver.id, "other")
    assert not safety_service.can_report(passenger, driver)
