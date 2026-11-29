"""The optional same-gender preference: gender at registration and on the profile, the one pairing rule, and that
it is applied in scheduled search, sending a request, and Ride now matching. Gender itself is never shown to others."""

import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import User
from app.models.base import set_clock
from app.services import fare_service, gender_service, geo_service, instant_service, request_service, ride_service
from tests.factories import make_ride, make_user

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2030, 3, 1, 8, 0, 0)
DRIVER_AT = (30.02671, 31.20564)
TAHRIR = (30.04439, 31.23575)
DOKKI = (30.03823, 31.21136)


def person(gender=None, same=False, **kw):
    return make_user(gender=gender, same_gender_only=same, **kw)


# ---- The rule --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("driver,passenger,allowed", [
    (("female", False), ("male", False), True),     # nobody asked for it
    (("female", True), ("female", False), True),
    (("female", True), ("male", False), False),     # the driver's preference
    (("male", False), ("female", True), False),     # the passenger's preference
    (("female", False), ("female", True), True),
    (("male", True), ("male", True), True),
    ((None, False), ("female", True), False),       # unknown gender never matches someone who asked for it
    (("female", True), (None, False), False),
    ((None, False), (None, False), True),
])
def test_pair_rule(app, driver, passenger, allowed):
    d, p = person(*driver), person(*passenger)
    assert gender_service.pair_allowed(d, p) is allowed


def test_the_sql_filter_agrees_with_the_rule_for_every_combination(app):
    options = [(g, s) for g in ("female", "male", None) for s in (False, True) if not (g is None and s)]
    drivers = [(person(g, s), (g, s)) for g, s in options]
    rides = {make_ride(d).id: d for d, _ in drivers}
    db.session.commit()
    for g, s in options:
        passenger = person(g, s)
        found = {r.driver_id for r in ride_service.search_rides(exclude_driver=passenger)}
        expected = {d.id for d in rides.values() if gender_service.pair_allowed(d, passenger)}
        assert found == expected, (g, s)


# ---- Registration and profile ------------------------------------------------------------------------------------

def _register(csrf_post, **extra):
    data = {"name": "Nada", "email": "nada@example.com", "password": "correct-horse-1",
            "conversation_preference": "quiet", "accept_terms": "yes", **extra}
    return csrf_post("/register", {k: v for k, v in data.items() if v is not None})


@pytest.mark.parametrize("gender", [None, "", "other", "FEMALE ' OR 1=1"])
def test_registration_requires_a_valid_gender(app, client, csrf_post, gender):
    response = _register(csrf_post, gender=gender)
    assert response.status_code == 400
    assert gender_service.GENDER_REQUIRED_MESSAGE in response.get_data(as_text=True)
    assert db.session.scalar(select(User).where(User.email == "nada@example.com")) is None


def test_registration_stores_the_gender_with_the_preference_off(app, client, csrf_post):
    assert _register(csrf_post, gender="Female").status_code == 302
    user = db.session.scalar(select(User).where(User.email == "nada@example.com"))
    assert user.gender == "female" and user.same_gender_only is False


def test_the_registration_page_asks_for_gender_and_says_it_is_private(client):
    page = client.get("/register").get_data(as_text=True)
    assert 'name="gender" id="gender-female"' in page and 'id="gender-male"' in page
    assert "Never shown to other riders" in page


def _profile_form(user, **extra):
    return {"name": user.name, "conversation_preference": "quiet", "education_visibility": "private", **extra}


def test_profile_turns_the_preference_on_and_off(app, client_for, user):
    c = client_for(user)
    assert c.post("/profile", data={**_profile_form(user, same_gender_only="yes"),
                                    "csrf_token": c.csrf_token}).status_code == 302
    db.session.refresh(user)
    assert user.same_gender_only is True and user.gender == "female"
    assert "checked" in c.get("/profile").get_data(as_text=True).split('id="same_gender_only"')[1][:200]
    c.post("/profile", data={**_profile_form(user), "csrf_token": c.csrf_token})
    db.session.refresh(user)
    assert user.same_gender_only is False and user.gender == "female"   # a blank gender field keeps the saved one


def test_the_preference_needs_a_gender(app, client_for):
    old = person(None, False)
    db.session.commit()
    c = client_for(old)
    page = c.get("/profile").get_data(as_text=True)
    assert "Add your gender below" in page
    response = c.post("/profile", data={**_profile_form(old, same_gender_only="yes"), "csrf_token": c.csrf_token})
    assert response.status_code == 400 and gender_service.NEEDS_GENDER_MESSAGE in response.get_data(as_text=True)
    db.session.refresh(old)
    assert old.same_gender_only is False
    c.post("/profile", data={**_profile_form(old, gender="male", same_gender_only="yes"), "csrf_token": c.csrf_token})
    db.session.refresh(old)
    assert (old.gender, old.same_gender_only) == ("male", True)


def test_profile_rejects_an_invalid_gender(app, client_for, user):
    c = client_for(user)
    response = c.post("/profile", data={**_profile_form(user, gender="robot"), "csrf_token": c.csrf_token})
    assert response.status_code == 400
    db.session.refresh(user)
    assert user.gender == "female"


def test_gender_is_never_shown_to_other_people(app, client_for):
    driver = person("female", True, name="Hoda")
    ride = make_ride(driver)
    viewer = person("female", False)
    db.session.commit()
    c = client_for(viewer)
    for url in (f"/users/{driver.id}", f"/rides/{ride.id}", "/rides"):
        text = c.get(url).get_data(as_text=True)
        assert "Female" not in text and "female" not in text, url


# ---- Scheduled rides: search and requests -----------------------------------------------------------------------

def test_a_women_only_ride_is_hidden_from_men_and_refused_on_request(app):
    driver = person("female", True)
    ride = make_ride(driver)
    man, woman = person("male"), person("female")
    db.session.commit()
    assert ride not in ride_service.search_rides(exclude_driver=man)
    assert ride in ride_service.search_rides(exclude_driver=woman)
    with pytest.raises(BusinessRuleError, match="only with passengers of the same gender"):
        request_service.create_request(ride.id, man)
    assert request_service.create_request(ride.id, woman).status == "pending"


def test_a_passenger_with_the_preference_only_sees_drivers_of_her_gender(app):
    her_ride, his_ride = make_ride(person("female")), make_ride(person("male"))
    rider = person("female", True)
    db.session.commit()
    found = ride_service.search_rides(exclude_driver=rider)
    assert her_ride in found and his_ride not in found
    with pytest.raises(BusinessRuleError, match="You chose to ride with people of your gender only"):
        request_service.create_request(his_ride.id, rider)


def test_the_ride_page_route_refuses_the_request_with_the_reason(app, client_for):
    ride = make_ride(person("female", True))
    man = person("male")
    db.session.commit()
    c = client_for(man)
    response = c.post(f"/rides/{ride.id}/request", data={"pickup_text": "Gate", "dropoff_text": "Mall",
                                                         "csrf_token": c.csrf_token}, follow_redirects=True)
    assert "only with passengers of the same gender" in response.get_data(as_text=True)
    assert ride.requests == []


def test_nothing_changes_for_people_without_the_preference(app):
    rides = [make_ride(person(g)) for g in ("female", "male", None)]
    for rider in (person("female"), person("male"), person(None)):
        db.session.commit()
        assert set(rides) <= set(ride_service.search_rides(exclude_driver=rider))


# ---- Ride now ---------------------------------------------------------------------------------------------------

@pytest.fixture
def clock(app, monkeypatch):
    now = {"t": START}
    set_clock(lambda: now["t"])
    monkeypatch.setattr(geo_service, "get_route", lambda a, b, c, d: {
        "points": [[a, b], [c, d]], "distance_m": 4000, "duration_s": 600})
    yield now
    set_clock(None)


def ride_now(rider):
    quote = fare_service.create_quote(rider, None, "Dokki", *DOKKI, "Tahrir", *TAHRIR, mode="instant")
    return instant_service.request_now(rider, "Dokki", *DOKKI, "Tahrir", *TAHRIR, quote_id=quote.id)


def online(driver):
    return instant_service.go_online(driver, "Tahrir", *TAHRIR, *DRIVER_AT)


def test_ride_now_skips_a_driver_who_rides_only_with_women(app, clock):
    her, him = person("female", True), person("male")
    online(her), online(him)
    rider = person("male")
    db.session.commit()
    request = ride_now(rider)
    assert request.ride.driver_id == him.id


def test_ride_now_with_the_preference_offers_only_women_drivers(app, clock):
    him, her = person("male"), person("female")
    online(him), online(her)
    rider = person("female", True)
    db.session.commit()
    assert {r.driver_id for r in instant_service.find_candidates(rider, DOKKI, TAHRIR)} == {her.id}
    assert ride_now(rider).ride.driver_id == her.id


def test_ride_now_explains_when_the_preference_leaves_nobody(app, clock):
    online(person("male"))
    rider = person("female", True)
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="No driver of your gender is online near you"):
        ride_now(rider)


def test_ride_now_explains_when_the_drivers_preference_leaves_nobody(app, clock):
    online(person("female", True))
    rider = person("male")
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="ride only with passengers of the same gender"):
        ride_now(rider)


def test_ride_now_and_drive_now_pages_remind_about_the_preference(app, client_for):
    on, off = person("female", True), person("female")
    db.session.commit()
    for url in ("/instant/ride", "/instant/drive", "/rides/new"):
        assert "Change this on your profile" in client_for(on).get(url).get_data(as_text=True), url
        assert "Change this on your profile" not in client_for(off).get(url).get_data(as_text=True), url


# ---- Migration ----------------------------------------------------------------------------------------------------

def test_gender_migration_keeps_existing_accounts_and_downgrades(tmp_path):
    db_file = (tmp_path / "gender.db").as_posix()
    script = (
        "import sqlalchemy as sa\n"
        "from flask_migrate import upgrade, downgrade\n"
        "from app import create_app\n"
        "from app.extensions import db\n"
        "app = create_app('development')\n"
        "with app.app_context():\n"
        "    upgrade(revision='051cd427cdee')\n"
        "    db.session.execute(sa.text(\"INSERT INTO users (name, email, password_hash, conversation_preference, "
        "education_visibility, is_admin, created_at) VALUES ('Old', 'old@example.com', 'x', 'quiet', 'private', 0, "
        "'2026-01-01')\")); db.session.commit()\n"
        "    upgrade()\n"
        "    print(db.session.execute(sa.text(\"SELECT name, gender, same_gender_only FROM users\")).all())\n"
        "    try:\n"
        "        db.session.execute(sa.text(\"UPDATE users SET gender = 'robot'\")); db.session.commit(); print('no check')\n"
        "    except sa.exc.IntegrityError:\n"
        "        db.session.rollback(); print('check ok')\n"
        "    downgrade(revision='051cd427cdee')\n"
        "    cols = [c['name'] for c in sa.inspect(db.engine).get_columns('users')]\n"
        "    print('gender' in cols, db.session.execute(sa.text('SELECT count(*) FROM users')).scalar())\n"
    )
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"}
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    lines = result.stdout.strip().splitlines()[-3:]
    assert lines == ["[('Old', None, 0)]", "check ok", "False 1"]
