"""Demo data commands: flask seed-demo, refresh-demo, clear-demo (scratch in-memory database, fixed clock, no network)."""

from datetime import datetime, timedelta

import pytest

from app import create_app
from app.config import ProductionConfig
from app.extensions import db
from app.models import Block, Message, Notification, Review, Ride, RideRequest, User
from app.models.base import local_now, set_clock
from app.services import auth_service, chat_service, demo_seed, instant_service, ai_matching, ride_service
from tests.factories import make_completed_ride, make_message, make_request, make_review, make_ride, make_user

NOW = datetime(2026, 11, 22, 9, 0)


@pytest.fixture
def clock():
    current = {"now": NOW}
    set_clock(lambda: current["now"])
    yield current
    set_clock(None)


@pytest.fixture
def no_network(monkeypatch):
    """Any attempt to reach the network fails the test."""
    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise AssertionError("the demo commands must never use the network")

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    return calls


@pytest.fixture
def seeded(app, clock, no_network):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output
    return result


def demo(key) -> User:
    return db.session.query(User).filter_by(email=demo_seed.demo_email(key)).one()


def table_counts() -> dict:
    return {model.__name__: db.session.query(model).count()
            for model in (User, Ride, RideRequest, Message, Review, Notification, Block)}


# ---- seed-demo ----------------------------------------------------------------------------------------------

def test_seed_creates_every_kind_of_demo_data(seeded):
    counts = demo_seed.demo_counts()
    assert counts == {"users": 13, "scheduled_open": 14, "completed": 2, "cancelled": 1, "instant_open": 2,  # 12 riders + the demo admin
                      "pending": 5, "accepted": 3, "rejected": 1, "messages": 6, "reviews": 4,
                      "unread_notifications": counts["unread_notifications"],
                      "payments_paid": 1, "payments_pending": 1}  # simulated payments (added with the payment layer)
    assert counts["unread_notifications"] > 0
    for key in ("mariam", "karim"):
        assert db.session.query(Notification).filter_by(user_id=demo(key).id, is_read=False).count() >= 2
    out = seeded.output
    assert "mariam@demo.wnesny.test" in out and "Main passenger" in out and "Main driver" in out
    assert "Instant driver" in out and f"Password: {demo_seed.DEMO_PASSWORD}" in out
    assert "Pickup:   Abdel Moneim Riad Square" in out and "Try this:" in out and "5. " in out


def test_seed_is_idempotent(app, seeded):
    first, totals = demo_seed.demo_counts(), table_counts()
    again = app.test_cli_runner().invoke(args=["seed-demo"])
    assert again.exit_code == 0, again.output
    assert demo_seed.demo_counts() == first and table_counts() == totals


def test_profiles_are_varied(seeded):
    users = db.session.query(User).filter(User.email.like("%@demo.wnesny.test")).all()
    assert len(users) == 13 and all(demo_seed.is_demo_email(u.email) for u in users)
    assert {u.conversation_preference for u in users} == {"talkative", "quiet", "depends"}
    assert {u.education_visibility for u in users} >= {"public", "matches", "private"}
    assert any(not u.institution for u in users)              # some with no education at all
    assert demo(key="hana").interests == []                     # the complete-your-profile hint
    assert all(u.terms_accepted_at for u in users) and all(u.bio for u in users)
    drivers = {r.driver_id for r in db.session.query(Ride)}
    assert all(u.vehicle_model and u.vehicle_plate for u in users if u.id in drivers)
    mariam, karim, youssef = demo("mariam"), demo("karim"), demo("youssef")
    names = lambda u: {i.name for i in u.interests}  # noqa: E731
    assert len(names(mariam) & names(karim)) >= 4 and not names(mariam) & names(youssef)


def test_rides_are_in_the_future_with_offline_routes(seeded, no_network):
    rides = db.session.query(Ride).filter_by(mode="scheduled", status="open").all()
    assert len(rides) == 14
    for ride in rides:
        assert NOW < ride.departure_time <= NOW + timedelta(days=8)
        assert ride.origin_lat is not None and ride.destination_lat is not None
        assert ride.route_geometry and ride.distance_m > 0 and ride.duration_s > 0
    assert no_network == []


def test_password_is_hashed_and_never_stored_in_plain_text(seeded):
    karim = demo("karim")
    assert karim.password_hash != demo_seed.DEMO_PASSWORD and karim.password_hash.startswith(("scrypt:", "pbkdf2:"))
    assert auth_service.authenticate("karim@demo.wnesny.test", demo_seed.DEMO_PASSWORD).id == karim.id
    dump = "\n".join(db.session.connection().connection.driver_connection.iterdump())
    assert demo_seed.DEMO_PASSWORD not in dump


def test_custom_password_option(app, clock, no_network):
    result = app.test_cli_runner().invoke(args=["seed-demo", "--password", "another-demo-pass"])
    assert result.exit_code == 0 and "Password: another-demo-pass" in result.output
    assert auth_service.authenticate("mariam@demo.wnesny.test", "another-demo-pass")


# ---- What the demo shows ------------------------------------------------------------------------------------

def test_find_a_ride_ranks_with_reasons_and_hides_the_opposite_direction(seeded):
    mariam = demo("mariam")
    zayed, downtown = demo_seed.PLACES["sheikh_zayed"], demo_seed.PLACES["downtown"]
    query = ai_matching.SearchQuery(pickup=(zayed[1], zayed[2]), dropoff=(downtown[1], downtown[2]))
    results = ride_service.find_matching_rides(mariam, query)
    assert results and all(r["score"] is not None and r["reasons"] for r in results)
    best = results[0]
    assert best["ride"].origin == zayed[0] and best["ride"].destination == downtown[0]
    opposite = db.session.query(Ride).filter_by(origin=downtown[0], destination=zayed[0]).one()
    assert opposite.id not in {r["ride"].id for r in results}
    plain = ride_service.find_matching_rides(mariam, ai_matching.SearchQuery())
    assert opposite.id in {r["ride"].id for r in plain}  # visible without a pickup and drop-off


def test_instant_drivers_are_found_until_stale_and_refresh_brings_them_back(app, seeded, clock):
    mariam = demo("mariam")
    pickup, dropoff = demo_seed.TRY_PICKUP[1:], demo_seed.TRY_DROPOFF[1:]
    names = lambda: {r.driver.name for r in instant_service.find_candidates(mariam, pickup, dropoff)}  # noqa: E731
    assert names() == {"Omar Fathy", "Nour Salah"}

    clock["now"] = NOW + timedelta(seconds=app.config["INSTANT_LOCATION_FRESH_S"] + 1)
    assert names() == set()

    positions = {r.id: (r.current_lat, r.current_lng) for r in db.session.query(Ride).filter_by(mode="instant")}
    result = app.test_cli_runner().invoke(args=["refresh-demo"])
    assert result.exit_code == 0, result.output
    assert "Pickup:" in result.output
    assert names() == {"Omar Fathy", "Nour Salah"}
    assert {r.id: (r.current_lat, r.current_lng) for r in db.session.query(Ride).filter_by(mode="instant")} == positions


def test_refresh_reopens_a_driver_who_went_offline(app, seeded):
    instant_service.go_offline(demo("omar"))
    assert instant_service.open_instant_ride(demo("omar")) is None
    assert app.test_cli_runner().invoke(args=["refresh-demo"]).exit_code == 0
    assert instant_service.open_instant_ride(demo("omar")) is not None


def test_accepted_chat_is_active_with_messages(seeded):
    request = (db.session.query(RideRequest).join(Ride, RideRequest.ride_id == Ride.id)
               .filter(RideRequest.passenger_id == demo("mariam").id, RideRequest.status == "accepted",
                       Ride.status == "open").one())
    assert chat_service.is_chat_active(request)
    assert len(chat_service.list_messages(request.id, demo("karim"))) == 4


def test_private_points_and_request_states(seeded):
    with_points = db.session.query(RideRequest).filter(RideRequest.pickup_lat.is_not(None),
                                                       RideRequest.is_instant.is_(False)).all()
    assert len(with_points) == 1 and with_points[0].dropoff_lat is not None
    assert db.session.query(RideRequest).filter_by(status="rejected").count() == 1
    assert db.session.query(RideRequest).filter_by(status="cancelled").count() == 1  # closed with the cancelled ride


def test_completed_rides_have_reviews_in_both_directions_and_past_dates(seeded):
    completed = db.session.query(Ride).filter_by(status="completed").all()
    assert len(completed) == 2
    for ride in completed:
        assert ride.departure_time < NOW
        reviews = db.session.query(Review).filter_by(ride_id=ride.id).all()
        assert {(r.reviewer_id, r.reviewee_id) for r in reviews} == {
            (ride.driver_id, ride_service.accepted_request(ride).passenger_id),
            (ride_service.accepted_request(ride).passenger_id, ride.driver_id)}
        assert len({r.rating for r in reviews}) == 2 and all(r.comment for r in reviews)
    assert db.session.query(Ride).filter_by(status="cancelled").count() == 1


# ---- Safety -------------------------------------------------------------------------------------------------

def real_world():
    """Non-demo data of every kind: it must survive seed-demo and clear-demo unchanged."""
    real, other = make_user(name="Real Rider", email="real@example.com"), make_user(email="other@example.org")
    ride = make_ride(real, origin="Real Origin")
    request = make_request(ride, other, status="accepted")
    make_message(request, other, "A real message")
    done, _, passenger = make_completed_ride(driver=real)
    make_review(done, passenger, real, rating=3, comment="Real review")
    db.session.add(Notification(user_id=real.id, type="test", text="Real notification"))
    db.session.add(Block(blocker_id=other.id, blocked_id=passenger.id))
    db.session.commit()
    return real


def snapshot() -> dict:
    return {
        "users": sorted((u.email, u.name, u.password_hash) for u in db.session.query(User)),
        "rides": sorted((r.id, r.origin, r.status, r.departure_time) for r in db.session.query(Ride)),
        "requests": sorted((r.id, r.status) for r in db.session.query(RideRequest)),
        "messages": sorted((m.id, m.body) for m in db.session.query(Message)),
        "reviews": sorted((r.id, r.rating, r.comment) for r in db.session.query(Review)),
        "notifications": sorted((n.id, n.text, n.is_read) for n in db.session.query(Notification)),
        "blocks": sorted((b.blocker_id, b.blocked_id) for b in db.session.query(Block)),
    }


def test_seed_and_clear_never_touch_real_data(app, clock, no_network):
    real_world()
    before = snapshot()
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed-demo"]).exit_code == 0
    assert runner.invoke(args=["seed-demo"]).exit_code == 0
    after_seed = snapshot()
    for key, rows in before.items():
        assert set(rows) <= set(after_seed[key]), key  # every real row is still there, unchanged
    cleared = runner.invoke(args=["clear-demo"])
    assert cleared.exit_code == 0 and "Removed: 13 users" in cleared.output
    assert snapshot() == before
    assert not db.session.query(User).filter(User.email.like("%@demo.wnesny.test")).count()


def test_clear_and_refresh_without_demo_data(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["clear-demo"])
    assert result.exit_code == 0 and "There was no demo data to remove." in result.output
    result = runner.invoke(args=["refresh-demo"])
    assert result.exit_code != 0 and "There is no demo data. Run `flask seed-demo` first." in result.output


@pytest.mark.parametrize("command", [["seed-demo"], ["refresh-demo"], ["clear-demo"]])
def test_commands_refuse_to_run_under_production(monkeypatch, command):
    monkeypatch.setattr(ProductionConfig, "SECRET_KEY", "production-test-secret")
    monkeypatch.setattr(ProductionConfig, "SQLALCHEMY_DATABASE_URI", "sqlite:///:memory:")
    production = create_app("production")
    result = production.test_cli_runner().invoke(args=command)
    assert result.exit_code != 0
    assert "Refusing to run: demo data commands never run under the Production config." in result.output


def test_demo_module_restores_the_real_routing_function(seeded):
    from app.services import geo_service
    assert geo_service.get_route is not demo_seed.offline_route
