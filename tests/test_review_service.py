import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, Review
from app.services import links, notification_service, review_service
from tests.factories import make_completed_ride, make_request, make_review, make_ride, make_user


@pytest.fixture
def completed(app):
    ride, driver, passenger = make_completed_ride(make_user(name="Driver Dina"), make_user(name="Passenger Pat"))
    db.session.commit()
    return ride, driver, passenger


def review_count() -> int:
    return db.session.query(Review).count()


# Ride status


@pytest.mark.parametrize("status", ["open", "cancelled"])
def test_no_review_on_open_or_cancelled_ride(app, status):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, status=status)
    make_request(ride, passenger, status="accepted")

    for reviewer in (driver, passenger):
        with pytest.raises(BusinessRuleError, match="only review a ride after it has been completed"):
            review_service.create_review(ride.id, reviewer, 5)
    assert review_count() == 0


def test_review_for_missing_ride(app):
    with pytest.raises(BusinessRuleError, match="Ride not found."):
        review_service.create_review(999, make_user(), 5)


# Who may review


def test_third_user_cannot_review(completed):
    ride, _, _ = completed

    with pytest.raises(BusinessRuleError, match="Only the driver and the accepted passenger"):
        review_service.create_review(ride.id, make_user(), 5)
    assert review_count() == 0


@pytest.mark.parametrize("status", ["rejected", "cancelled", "pending"])
def test_passenger_whose_request_was_not_accepted_cannot_review(completed, status):
    ride, _, _ = completed
    outsider = make_user()
    make_request(ride, outsider, status=status)

    with pytest.raises(BusinessRuleError, match="Only the driver and the accepted passenger"):
        review_service.create_review(ride.id, outsider, 4)
    assert review_count() == 0


def test_driver_without_accepted_passenger_cannot_review(app):
    driver = make_user()
    ride = make_ride(driver, status="completed")  # e.g. data imported in a broken state

    with pytest.raises(BusinessRuleError, match="Only the driver and the accepted passenger"):
        review_service.create_review(ride.id, driver, 4)


def test_user_cannot_review_themselves(completed, monkeypatch):
    """Normally impossible (you cannot request your own ride), so force the driver to be the reviewee."""
    ride, driver, _ = completed
    monkeypatch.setattr(review_service, "_participants", lambda ride: (driver, driver))

    with pytest.raises(BusinessRuleError, match="cannot review yourself"):
        review_service.create_review(ride.id, driver, 5)
    assert review_count() == 0


def test_database_also_blocks_self_review(completed):
    ride, driver, _ = completed
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        make_review(ride, driver, driver)
    db.session.rollback()


# Reviewee is decided by the service


def test_driver_reviews_passenger_and_passenger_reviews_driver(completed):
    ride, driver, passenger = completed

    by_driver = review_service.create_review(ride.id, driver, 4, "Punctual and friendly.")
    by_passenger = review_service.create_review(ride.id, passenger, 5)

    assert (by_driver.reviewer_id, by_driver.reviewee_id) == (driver.id, passenger.id)
    assert (by_passenger.reviewer_id, by_passenger.reviewee_id) == (passenger.id, driver.id)
    assert by_driver.comment == "Punctual and friendly."
    assert by_passenger.comment is None


def test_review_context_names_the_reviewee_for_each_role(completed):
    ride, driver, passenger = completed

    as_driver = review_service.get_review_context(ride.id, driver)
    as_passenger = review_service.get_review_context(ride.id, passenger)
    as_stranger = review_service.get_review_context(ride.id, make_user())
    anonymous = review_service.get_review_context(ride.id, None)

    assert (as_driver.role, as_driver.reviewee, as_driver.can_review) == ("driver", passenger, True)
    assert (as_passenger.role, as_passenger.reviewee, as_passenger.can_review) == ("passenger", driver, True)
    assert (as_stranger.role, as_stranger.reviewee, as_stranger.can_review) == (None, None, False)
    assert anonymous.can_review is False


# Rating and comment


@pytest.mark.parametrize("rating", [0, 6, 3.5, "abc", "3.5", "", None, True, "-1", "10"])
def test_invalid_rating_is_rejected(completed, rating):
    ride, _, passenger = completed

    with pytest.raises(BusinessRuleError, match="rating from 1 to 5"):
        review_service.create_review(ride.id, passenger, rating)
    assert review_count() == 0


@pytest.mark.parametrize("rating", [1, 2, 3, 4, 5, "1", " 5 "])
def test_ratings_1_to_5_are_accepted(app, rating):
    ride, _, passenger = make_completed_ride()

    review = review_service.create_review(ride.id, passenger, rating)

    assert review.rating == int(str(rating).strip())


def test_comment_over_500_characters_is_rejected(completed):
    ride, _, passenger = completed

    with pytest.raises(BusinessRuleError, match="at most 500 characters"):
        review_service.create_review(ride.id, passenger, 5, "x" * 501)
    assert review_count() == 0


def test_comment_is_stripped_and_500_characters_is_allowed(completed):
    ride, driver, passenger = completed

    assert review_service.create_review(ride.id, passenger, 5, "  " + "x" * 500 + "  ").comment == "x" * 500
    assert review_service.create_review(ride.id, driver, 5, "   ").comment is None


# Duplicates


def test_duplicate_review_is_rejected(completed):
    ride, _, passenger = completed
    review_service.create_review(ride.id, passenger, 5)

    with pytest.raises(BusinessRuleError, match="You have already reviewed this ride."):
        review_service.create_review(ride.id, passenger, 1)
    assert review_count() == 1
    assert db.session.scalar(select(Review.rating)) == 5


def test_unique_constraint_hit_directly_becomes_business_rule_error_and_rolls_back(completed, monkeypatch):
    """Skip the service's own duplicate check so only the database's unique constraint can stop it."""
    ride, driver, passenger = completed
    make_review(ride, passenger, driver, rating=5)  # e.g. a simultaneous submit that won the race
    db.session.commit()
    monkeypatch.setattr(review_service, "_existing_review", lambda ride, reviewer: None)

    with pytest.raises(BusinessRuleError, match="You have already reviewed this ride."):
        review_service.create_review(ride.id, passenger, 1, "second try")

    monkeypatch.undo()
    assert review_count() == 1
    assert db.session.scalar(select(Review.rating)) == 5
    assert db.session.query(Notification).count() == 0  # the notification was rolled back too


def test_failed_review_saves_nothing(completed, monkeypatch):
    ride, _, passenger = completed

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(notification_service, "create_notification", broken)
    with pytest.raises(RuntimeError):
        review_service.create_review(ride.id, passenger, 5)
    monkeypatch.undo()

    assert review_count() == 0


# Notification


def test_reviewee_gets_notification_with_profile_link(completed):
    ride, driver, passenger = completed

    review_service.create_review(ride.id, passenger, 5)

    [n] = db.session.scalars(select(Notification).where(Notification.user_id == driver.id)).all()
    assert n.type == "review_received"
    assert n.link == links.user(driver.id)
    assert "Passenger Pat" in n.text
    assert db.session.query(Notification).filter_by(user_id=passenger.id).count() == 0


# Summary and lists


def test_rating_summary_average_and_count(app):
    driver = make_user()
    for rating in (5, 4, 4):
        ride, _, passenger = make_completed_ride(driver=driver)
        make_review(ride, passenger, driver, rating=rating)

    summary = review_service.get_rating_summary(driver)

    assert summary.count == 3
    assert summary.average == 4.3  # 13 / 3 = 4.333…


def test_rating_summary_rounds_half_up(app):
    driver = make_user()
    for rating in (4, 5, 4, 4):  # 4.25
        ride, _, passenger = make_completed_ride(driver=driver)
        make_review(ride, passenger, driver, rating=rating)

    assert review_service.get_rating_summary(driver).average == 4.3


def test_rating_summary_without_reviews_has_no_average(app):
    summary = review_service.get_rating_summary(make_user())

    assert summary.average is None
    assert summary.count == 0


def test_rating_summary_counts_only_reviews_received(completed):
    ride, driver, passenger = completed
    review_service.create_review(ride.id, driver, 2)  # driver -> passenger

    assert review_service.get_rating_summary(driver).count == 0
    assert review_service.get_rating_summary(passenger).average == 2.0


def test_list_reviews_received_newest_first(app):
    driver = make_user()
    ride1, _, p1 = make_completed_ride(driver=driver)
    ride2, _, p2 = make_completed_ride(driver=driver)
    older = make_review(ride1, p1, driver, rating=3)
    newer = make_review(ride2, p2, driver, rating=5)
    from datetime import timedelta
    older.created_at = newer.created_at - timedelta(days=1)
    db.session.commit()

    assert review_service.list_reviews_received(driver) == [newer, older]


def test_list_pending_reviews(app):
    me = make_user()
    as_driver, _, _ = make_completed_ride(driver=me)
    as_passenger, other_driver, _ = make_completed_ride(passenger=me)
    reviewed, _, _ = make_completed_ride(driver=me)
    make_review(reviewed, me, reviewed.requests[0].passenger)
    make_ride(me, status="open")
    rejected_ride = make_ride(make_user(), status="completed")
    make_request(rejected_ride, me, status="rejected")
    make_completed_ride()  # unrelated
    db.session.commit()

    assert set(review_service.list_pending_reviews(me)) == {as_driver, as_passenger}
