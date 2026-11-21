from datetime import timedelta

import pytest
from sqlalchemy import event

from app.extensions import db
from app.models import Interest
from app.models.base import local_now
from app.services import matching_service, ride_service
from app.services.matching_service import MatchQuery
from tests.factories import make_request, make_ride, make_user

ROUTE_JSON = "[[30.0,31.0],[30.0,31.05],[30.0,31.1]]"


@pytest.fixture
def interests(app):
    names = ["Music", "Travel", "Reading", "Gaming", "Cooking"]
    objects = {name: Interest(name=name) for name in names}
    db.session.add_all(objects.values())
    db.session.flush()
    return objects


def user_with(interests, names, **kwargs):
    user = make_user(**kwargs)
    user.interests = [interests[n] for n in names]
    db.session.flush()
    return user


def soon(hours=24):
    return local_now() + timedelta(hours=hours)


def found(passenger, query=None):
    return [r["ride"] for r in ride_service.find_matching_rides(passenger, query or MatchQuery())]


# ---- Hard filters ---------------------------------------------------------------------------------


def test_own_full_cancelled_completed_and_past_rides_never_appear(app):
    me = make_user()
    good = make_ride(make_user())
    make_ride(me)                                                           # own ride
    full = make_ride(make_user())
    make_request(full, make_user(), status="accepted")                      # full
    make_ride(make_user(), status="cancelled")
    make_ride(make_user(), status="completed")
    make_ride(make_user(), departure_time=local_now() - timedelta(minutes=5))  # past
    db.session.commit()

    assert found(me) == [good]


def test_full_rides_still_appear_for_visitors_search_as_before(app):
    full = make_ride(make_user())
    make_request(full, make_user(), status="accepted")
    db.session.commit()

    assert ride_service.search_rides() == [full]  # visitors' plain search is unchanged


def test_wrong_direction_rides_never_appear(app):
    me = make_user()
    eastbound = make_ride(make_user(), route_geometry=ROUTE_JSON)
    westbound = make_ride(make_user(), route_geometry="[[30.0,31.1],[30.0,31.05],[30.0,31.0]]")
    no_route = make_ride(make_user())
    db.session.commit()

    rides = found(me, MatchQuery(pickup=(30.0, 31.02), dropoff=(30.0, 31.08)))

    assert eastbound in rides and no_route in rides
    assert westbound not in rides


def test_rides_outside_the_time_window_never_appear_when_a_time_is_given(app):
    me = make_user()
    wanted = (local_now() + timedelta(days=2)).replace(hour=12, minute=0, second=0)
    inside = make_ride(make_user(), departure_time=wanted + timedelta(minutes=90))
    edge = make_ride(make_user(), departure_time=wanted - timedelta(minutes=120))
    outside = make_ride(make_user(), departure_time=wanted + timedelta(minutes=121))
    db.session.commit()

    rides = found(me, MatchQuery(wanted_time=wanted, day=wanted.date()))

    assert inside in rides and edge in rides
    assert outside not in rides
    # Without a time, the day filter applies and all three (same day) are shown.
    assert set(found(me, MatchQuery(day=wanted.date()))) >= {inside, outside}


def test_time_window_comes_from_config(app):
    me = make_user()
    wanted = (local_now() + timedelta(days=2)).replace(hour=12, minute=0, second=0)
    ride = make_ride(make_user(), departure_time=wanted + timedelta(minutes=90))
    db.session.commit()
    app.config["MATCH_TIME_WINDOW_MIN"] = 60

    assert found(me, MatchQuery(wanted_time=wanted)) == []


# ---- Ranking order --------------------------------------------------------------------------------


def test_higher_score_first_unscored_last_ties_by_departure_time(app, interests):
    me = user_with(interests, ["Music", "Travel"], conversation_preference="quiet")
    best = make_ride(user_with(interests, ["Music", "Travel"], conversation_preference="quiet"), departure_time=soon(30))
    tie_early = make_ride(user_with(interests, ["Music"], conversation_preference="quiet"), departure_time=soon(10))
    tie_late = make_ride(user_with(interests, ["Music"], conversation_preference="quiet"), departure_time=soon(20))
    weak = make_ride(user_with(interests, ["Gaming"], conversation_preference="talkative"), departure_time=soon(5))
    db.session.commit()

    results = ride_service.find_matching_rides(me, MatchQuery())

    assert [r["ride"] for r in results] == [best, tie_early, tie_late, weak]
    assert results[0]["score"] == 100
    assert results[1]["score"] == results[2]["score"] > results[3]["score"]


def test_rides_without_score_come_last(app):
    """Only education counts here, so drivers without public education get no score at all."""
    me = make_user(education_visibility="public", institution="Badya", field_of_study="CS")
    unscored_early = make_ride(make_user(), departure_time=soon(1))
    scored_late = make_ride(make_user(education_visibility="public", institution="Cairo", field_of_study="Law"),
                            departure_time=soon(48))
    db.session.commit()
    cfg = matching_service.MatchConfig(weights={"education": 1.0})

    results = matching_service.rank_rides(me, [unscored_early, scored_late], MatchQuery(), cfg)

    assert [r["ride"] for r in results] == [scored_late, unscored_early]
    assert results[0]["score"] == 0 and results[1]["score"] is None


def test_weights_come_from_config(app, interests):
    me = user_with(interests, ["Music"], conversation_preference="quiet")
    ride = make_ride(user_with(interests, ["Music"], conversation_preference="talkative"))
    db.session.commit()

    default_score = ride_service.find_matching_rides(me, MatchQuery())[0]["score"]
    app.config["MATCH_WEIGHTS"] = {"interests": 0.1, "route": 0.25, "education": 0.2, "conversation": 0.9}
    tuned_score = ride_service.find_matching_rides(me, MatchQuery())[0]["score"]

    assert default_score == round(100 * (0.45 * 1.0 + 0.10 * 0.2) / 0.55)  # 85
    assert tuned_score == round(100 * (0.1 * 1.0 + 0.9 * 0.2) / 1.0)       # 28
    assert tuned_score != default_score


def test_spatial_ranking_prefers_route_passing_closer(app):
    me = make_user(conversation_preference=None)
    close = make_ride(make_user(conversation_preference=None), route_geometry=ROUTE_JSON)
    far = make_ride(make_user(conversation_preference=None), route_geometry="[[30.02,31.0],[30.02,31.1]]")
    db.session.commit()

    results = ride_service.find_matching_rides(me, MatchQuery(pickup=(30.0, 31.02), dropoff=(30.0, 31.08)))

    assert [r["ride"] for r in results] == [close, far]
    assert results[0]["score"] > results[1]["score"]


# ---- Query count ----------------------------------------------------------------------------------


def _count_queries(fn) -> int:
    statements = []

    def before(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(db.engine, "before_cursor_execute", before)
    try:
        fn()
    finally:
        event.remove(db.engine, "before_cursor_execute", before)
    return len(statements)


def _make_rides(interests, count):
    for i in range(count):
        driver = user_with(interests, ["Music", "Travel"] if i % 2 else ["Gaming"],
                           conversation_preference="quiet", education_visibility="public",
                           institution="Badya", field_of_study="CS")
        make_ride(driver, departure_time=soon(i + 1), route_geometry=ROUTE_JSON if i % 3 == 0 else None)


def test_ranking_does_not_run_a_query_per_ride(app, interests):
    me = user_with(interests, ["Music"], conversation_preference="quiet", education_visibility="public",
                   institution="Badya", field_of_study="CS")
    _make_rides(interests, 5)
    db.session.commit()
    db.session.expire_all()
    few = _count_queries(lambda: ride_service.find_matching_rides(me, MatchQuery()))

    _make_rides(interests, 25)  # 30 rides in total
    db.session.commit()
    db.session.expire_all()
    results = []
    many = _count_queries(lambda: results.extend(ride_service.find_matching_rides(me, MatchQuery())))

    assert len(results) == 30
    assert many == few
    assert many <= 6
