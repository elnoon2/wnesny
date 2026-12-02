"""Instant mode: the match and people cards on both sides, and the driver's car (accepted passenger only)."""

import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest, RideRequest
from app.models.base import local_now
from app.services import (ai_matching, instant_service, people_service, profile_service, request_service,
                          ride_service, safety_service)
from tests.factories import make_review, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = re.compile(r"\b(safe|safety|trust|trusted|trustworthy|trustworthiness|personality)\b", re.I)
EVIL = """<script>alert("x")</script> O'Neil"""
# Supported map points (app/ai/data/travel_points_v2.json): the driver is in Downtown heading to Nasr City.
START, END = (30.04439, 31.23575), (30.07327, 31.34587)
ROUTE = [list(START), [30.05314, 31.2544], [30.06355, 31.3219], list(END)]
PICKUP, DROPOFF = (30.05314, 31.2544), (30.06355, 31.3219)
FAR_DRIVER = (30.01917, 31.50374)


@pytest.fixture
def interests(app):
    items = {n: Interest(name=n) for n in ("Music", "Travel", "Football", "Cooking", "Reading")}
    db.session.add_all(items.values())
    db.session.flush()
    return items


def instant_ride(driver, fresh=True, route=True):
    seen = local_now() if fresh else local_now() - timedelta(minutes=10)
    return make_ride(driver, mode="instant", departure_time=local_now(), origin="Current location",
                     destination="Nasr City", origin_lat=START[0], origin_lng=START[1], destination_lat=END[0],
                     destination_lng=END[1], current_lat=START[0], current_lng=START[1], location_updated_at=seen,
                     route_geometry=json.dumps(ROUTE) if route else None)


def instant_request(ride, passenger, status="pending", seconds=30):
    req = RideRequest(ride=ride, passenger=passenger, status=status, is_instant=True,
                      offer_expires_at=local_now() + timedelta(seconds=seconds),
                      pickup_text="Gate 1", pickup_lat=PICKUP[0], pickup_lng=PICKUP[1],
                      dropoff_text="Mall", dropoff_lat=DROPOFF[0], dropoff_lng=DROPOFF[1])
    db.session.add(req)
    db.session.flush()
    return req


def pair(interests, **driver_fields):
    passenger = make_user(name="Pat Passenger", conversation_preference="quiet")
    driver = make_user(name="Dina Driver", conversation_preference="quiet", **driver_fields)
    passenger.interests = [interests["Music"], interests["Travel"], interests["Reading"]]
    driver.interests = [interests["Travel"], interests["Music"], interests["Football"]]
    ride = instant_ride(driver)
    db.session.flush()
    return passenger, driver, ride


# ---- Part A: scoring (the Naive Bayes model + hard constraints of app/services/ai_matching.py) ---------------------

def test_request_score_equals_the_ranking_score(app, interests):
    passenger, driver, ride = pair(interests)
    ranked = ai_matching.rank_instant(passenger, [ride], PICKUP, DROPOFF, local_now())
    existing = ai_matching.score_existing(instant_request(ride, passenger), local_now())
    assert ranked and existing["score"] == ranked[0]["score"] is not None
    assert existing["reasons"] == ranked[0]["reasons"]


def test_instant_driver_too_far_from_the_pickup_is_not_offered(app, interests):
    passenger, driver, ride = pair(interests)
    ride.current_lat, ride.current_lng = FAR_DRIVER  # New Cairo: well over 15 minutes from Downtown
    db.session.flush()
    assert ai_matching.rank_instant(passenger, [ride], PICKUP, DROPOFF, local_now()) == []


def test_pickup_outside_the_supported_area_has_no_score(app, interests):
    passenger, driver, ride = pair(interests)
    request = instant_request(ride, passenger)
    request.pickup_lat, request.pickup_lng = 30.5, 31.5  # far from every supported point
    db.session.flush()
    assert ai_matching.score_existing(request, local_now()) == {"score": None, "reasons": []}


def test_no_reason_ever_mentions_safety_trust_or_personality(app, interests):
    passenger, driver, ride = pair(interests)
    texts = list(ai_matching.rank_instant(passenger, [ride], PICKUP, DROPOFF, local_now())[0]["reasons"])
    texts += ai_matching.score_existing(instant_request(ride, make_user()), local_now())["reasons"]
    texts.append(ai_matching.NEEDS_POINTS_MESSAGE)
    assert texts and not [t for t in texts if FORBIDDEN.search(t)]


def test_private_education_scores_exactly_like_no_education(app, interests):
    driver = make_user(education_visibility="public", institution="Cairo University", field_of_study="Pharmacy")
    ride = instant_ride(driver)
    private = make_user(education_visibility="private", institution="Cairo University", field_of_study="Pharmacy")
    nothing = make_user(education_visibility="public")
    public = make_user(education_visibility="public", institution="Cairo University", field_of_study="Pharmacy")
    for user in (private, nothing, public):
        user.conversation_preference = "quiet"
        user.interests = [interests["Music"]]
    db.session.flush()
    score = lambda u: ai_matching.rank_instant(u, [ride], PICKUP, DROPOFF, local_now())[0]["probability"]  # noqa: E731
    assert score(private) == score(nothing)
    assert score(public) != score(private)  # education counts only when both made it public


# ---- Part A: person cards ---------------------------------------------------------------------------------------

def test_person_card_shared_interests_sorted_and_counts(app, interests):
    passenger, driver, _ = pair(interests)
    card = people_service.person_card(passenger, driver)
    assert card["shared_interests"] == ["Music", "Travel"] and card["other_interests_count"] == 1
    assert card["name"] == "Dina Driver" and card["profile_url"] == f"/users/{driver.id}" and card["id"] == driver.id


def test_person_card_bio_is_stripped_and_truncated(app):
    long_bio = "   " + ("word " * 60) + "   "
    card = people_service.person_card(make_user(), make_user(bio=long_bio))
    assert len(card["bio"]) <= 160 and card["bio"].endswith("…") and not card["bio"].startswith(" ")
    assert people_service.person_card(make_user(), make_user(bio="  Short bio.  "))["bio"] == "Short bio."
    assert people_service.person_card(make_user(), make_user(bio="   "))["bio"] is None


@pytest.mark.parametrize("visibility, shown", [("public", True), ("matches", False), ("private", False)])
def test_person_card_education_only_when_allowed(app, visibility, shown):
    other = make_user(education_visibility=visibility, institution="Cairo University", education_level="bachelor")
    card = people_service.person_card(make_user(), other)
    if shown:
        assert card["education"] == {"level": "Bachelor's", "institution": "Cairo University", "field_of_study": None}
    else:
        assert card["education"] is None


def test_person_card_never_has_email_or_private_fields_and_rating_none_without_reviews(app):
    other = make_user(email="secret.person@example.com", vehicle_plate="ABC 123")
    card = people_service.person_card(make_user(), other)
    assert "secret.person@example.com" not in json.dumps(card)
    assert "email" not in card and "vehicle" not in card and "ABC 123" not in json.dumps(card)
    assert card["rating"] is None


def test_person_card_rating_when_reviewed(app):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, status="completed")
    db.session.add(RideRequest(ride=ride, passenger=passenger, status="accepted"))
    make_review(ride, passenger, driver, rating=4)
    db.session.flush()
    assert people_service.person_card(passenger, driver)["rating"] == {"average": 4.0, "count": 1}


# ---- Part A: wiring --------------------------------------------------------------------------------------------

def test_status_has_driver_and_match_only_while_waiting_or_accepted(app, interests):
    passenger, driver, ride = pair(interests)
    req = instant_request(ride, passenger)
    db.session.commit()
    waiting = instant_service.get_instant_status(req.id, passenger)
    assert waiting["state"] == "waiting" and waiting["driver"]["name"] == "Dina Driver"
    assert waiting["match"]["score"] is not None and "vehicle" not in waiting["driver"]
    req.status = "accepted"
    db.session.commit()
    accepted = instant_service.get_instant_status(req.id, passenger)
    assert accepted["state"] == "accepted" and "driver" in accepted and "match" in accepted
    ride.status = "cancelled"
    db.session.commit()
    cancelled = instant_service.get_instant_status(req.id, passenger)
    assert cancelled["state"] == "cancelled" and "driver" not in cancelled and "match" not in cancelled


def test_no_driver_state_has_no_card(app, interests):
    passenger, driver, ride = pair(interests)
    req = instant_request(ride, passenger, seconds=-5)          # expired, nobody else to try
    db.session.commit()
    status = instant_service.get_instant_status(req.id, passenger)
    assert status["state"] == "no_driver" and "driver" not in status and "match" not in status


def test_driver_offers_include_passenger_card_and_match(app, interests):
    passenger, driver, ride = pair(interests)
    instant_request(ride, passenger)
    db.session.commit()
    offer = instant_service.list_incoming_instant(driver)[0]
    assert offer["passenger"]["name"] == "Pat Passenger" and offer["passenger"]["shared_interests"] == ["Music", "Travel"]
    assert "vehicle" not in offer["passenger"]
    assert offer["match"]["score"] is not None


def test_a_third_user_never_gets_cards_or_match(app, interests, client_for):
    passenger, driver, ride = pair(interests)
    req = instant_request(ride, passenger, status="accepted")
    third = make_user()
    db.session.commit()
    c = client_for(third)
    assert c.get(f"/api/instant/requests/{req.id}/status").status_code == 404
    assert c.get("/api/instant/passenger/state").get_json() == {"request": None}
    assert c.get("/api/instant/driver/state").get_json() == {"ride": None, "accepted": None}
    assert c.get("/api/instant/incoming").get_json() == {"requests": []}


def test_blocked_users_never_see_each_other_as_candidates_or_offers(app, interests):
    passenger, driver, ride = pair(interests)
    instant_request(ride, passenger)
    db.session.commit()
    safety_service.block_user(driver, passenger.id)
    assert instant_service.list_incoming_instant(driver) == []          # the pending offer was closed
    assert ride not in instant_service.find_candidates(passenger, PICKUP, DROPOFF)


def test_state_endpoints_include_cards_for_the_accepted_request(app, interests, client_for):
    passenger, driver, ride = pair(interests, vehicle_model="Hyundai Elantra")
    instant_request(ride, passenger, status="accepted")
    db.session.commit()
    accepted = client_for(driver).get("/api/instant/driver/state").get_json()["accepted"]
    assert accepted["passenger"]["name"] == "Pat Passenger" and accepted["match"]["score"] is not None
    assert "vehicle" not in accepted["passenger"]
    status = client_for(passenger).get("/api/instant/passenger/state").get_json()["request"]["status"]
    assert status["driver"]["name"] == "Dina Driver" and status["match"]["reasons"]
    assert status["driver"]["vehicle"]["model"] == "Hyundai Elantra"


@pytest.mark.parametrize("url", ["/instant/drive", "/instant/ride"])
def test_match_note_is_visible_text_once_and_pages_have_no_inner_html(app, client_for, url):
    page = client_for(make_user()).get(url).get_data(as_text=True)
    assert page.count("It describes the trip estimate only, not the person.") == 1
    assert page.count('id="match-note"') == 1
    assert 'id="tpl-person"' in page and "innerHTML" not in page


def test_new_and_changed_frontend_files_never_assign_inner_html():
    for path in (ROOT / "app" / "static" / "js" / "instant_common.js", ROOT / "app" / "static" / "js" / "instant_driver.js",
                 ROOT / "app" / "static" / "js" / "instant_passenger.js", ROOT / "app" / "templates" / "components" / "person.html"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text), path.name
        assert "insertAdjacentHTML" not in text, path.name
    common = (ROOT / "app" / "static" / "js" / "instant_common.js").read_text(encoding="utf-8")
    assert "a.rel = \"noopener\"" in common and "textContent = card.bio" in common


def test_user_text_with_script_and_quotes_stays_data(app, client_for):
    evil = Interest(name=EVIL)
    db.session.add(evil)
    passenger = make_user(name=EVIL, bio=EVIL)
    driver = make_user(name=EVIL, bio=EVIL)
    passenger.interests, driver.interests = [evil], [evil]
    ride = instant_ride(driver)
    instant_request(ride, passenger)
    db.session.commit()
    offers = client_for(driver).get("/api/instant/incoming")
    assert offers.mimetype == "application/json"
    card = offers.get_json()["requests"][0]["passenger"]
    assert card["name"] == EVIL and card["bio"] == EVIL and card["shared_interests"] == [EVIL]
    for user, url in ((driver, "/instant/drive"), (passenger, "/instant/ride")):
        page = client_for(user).get(url).get_data(as_text=True)
        assert '<script>alert("x")' not in page and "&lt;script&gt;alert(" in page


# ---- Part B: vehicle ------------------------------------------------------------------------------------------

def form(**vehicle):
    return {"name": "Driver", "conversation_preference": "quiet", "education_visibility": "private", **vehicle}


def test_vehicle_fields_are_cleaned_saved_and_cleared(app):
    user = make_user()
    db.session.commit()
    profile_service.update_profile(user, form(vehicle_model="  Hyundai   Elantra ", vehicle_color=" Grey ",
                                              vehicle_plate="  س ق ر   123 "), [])
    assert (user.vehicle_model, user.vehicle_color, user.vehicle_plate) == ("Hyundai Elantra", "Grey", "س ق ر 123")
    profile_service.update_profile(user, form(vehicle_model="", vehicle_color="", vehicle_plate=""), [])
    assert (user.vehicle_model, user.vehicle_color, user.vehicle_plate) == (None, None, None)
    profile_service.update_profile(user, form(vehicle_plate="ABC-1234"), [])
    assert user.vehicle_plate == "ABC-1234"


@pytest.mark.parametrize("fields, message", [
    ({"vehicle_plate": "AB@123"}, "Plate number can only contain letters, numbers, spaces and hyphens."),
    ({"vehicle_plate": "<script>"}, "Plate number can only contain letters, numbers, spaces and hyphens."),
    ({"vehicle_plate": "A" * 21}, "Plate number can be at most 20 characters."),
    ({"vehicle_model": "M" * 61}, "Car model can be at most 60 characters."),
    ({"vehicle_color": "C" * 31}, "Car color can be at most 30 characters."),
])
def test_invalid_vehicle_values_are_rejected(app, fields, message):
    user = make_user(vehicle_plate="KEEP 1")
    db.session.commit()
    with pytest.raises(BusinessRuleError, match=re.escape(message)):
        profile_service.update_profile(user, form(**fields), [])
    db.session.expire_all()
    assert user.vehicle_plate == "KEEP 1"


def test_profile_page_has_the_car_section(app, client_for):
    page = client_for(make_user()).get("/profile").get_data(as_text=True)
    assert "Passengers see this only after you accept their request." in page
    for name in ("vehicle_model", "vehicle_color", "vehicle_plate"):
        assert f'name="{name}"' in page


def car_driver():
    return make_user(name="Car Owner", vehicle_model="Kia Cerato", vehicle_color="White", vehicle_plate="XYZ 987")


def test_vehicle_only_for_the_accepted_passenger_of_an_active_ride(app):
    driver, passenger, other = car_driver(), make_user(), make_user()
    ride = instant_ride(driver)
    req = instant_request(ride, passenger, status="accepted")
    db.session.commit()
    assert people_service.vehicle_visible(req, passenger) is True
    assert people_service.vehicle_visible(req, other) is False
    assert people_service.vehicle_visible(req, driver) is False
    req.status = "cancelled"
    assert people_service.vehicle_visible(req, passenger) is False
    req.status, ride.status = "accepted", "cancelled"
    assert people_service.vehicle_visible(req, passenger) is False
    ride.status = "completed"
    assert people_service.vehicle_visible(req, passenger) is True


def test_vehicle_hidden_in_waiting_offer_and_shown_once_accepted(app):
    driver, passenger = car_driver(), make_user()
    ride = instant_ride(driver)
    req = instant_request(ride, passenger)
    db.session.commit()
    assert "XYZ 987" not in json.dumps(instant_service.get_instant_status(req.id, passenger))
    req.status = "accepted"
    db.session.commit()
    status = instant_service.get_instant_status(req.id, passenger)
    assert status["driver"]["vehicle"] == {"model": "Kia Cerato", "color": "White", "plate": "XYZ 987"}


def test_vehicle_hidden_after_a_block(app):
    driver, passenger = car_driver(), make_user()
    ride = instant_ride(driver)
    req = instant_request(ride, passenger, status="accepted")
    db.session.commit()
    safety_service.block_user(driver, passenger.id)
    assert people_service.vehicle_visible(req, passenger) is False


def test_vehicle_never_on_public_profile_search_or_to_another_passenger(app, client_for):
    driver, passenger, other = car_driver(), make_user(), make_user()
    ride = make_ride(driver, origin="Dokki", destination="Smart Village")
    db.session.add(RideRequest(ride=ride, passenger=passenger, status="accepted"))
    db.session.commit()
    mine = client_for(passenger).get(f"/rides/{ride.id}").get_data(as_text=True)
    assert "Your driver's car" in mine and "XYZ 987" in mine and "Kia Cerato" in mine
    for page in (client_for(other).get(f"/rides/{ride.id}"), client_for(other).get(f"/users/{driver.id}"),
                 client_for(passenger).get(f"/users/{driver.id}"), client_for(other).get("/rides"),
                 client_for(driver).get(f"/rides/{ride.id}")):
        assert "XYZ 987" not in page.get_data(as_text=True)


def test_ride_page_says_car_details_not_added(app, client_for):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.add(RideRequest(ride=ride, passenger=passenger, status="accepted"))
    db.session.commit()
    page = client_for(passenger).get(f"/rides/{ride.id}").get_data(as_text=True)
    assert "Car details not added" in page


def test_vehicle_migration_upgrades_and_downgrades(tmp_path):
    db_file = (tmp_path / "migration.db").as_posix()
    script = (
        "import sqlalchemy as sa\n"
        "from flask_migrate import upgrade, downgrade\n"
        "from app import create_app\n"
        "from app.extensions import db\n"
        "app = create_app('development')\n"
        "with app.app_context():\n"
        "    cols = lambda: sorted(c['name'] for c in sa.inspect(db.engine).get_columns('users') if c['name'].startswith('vehicle'))\n"
        "    upgrade(); a = cols()\n"
        "    downgrade(revision='9caea3bd5d38'); b = cols()\n"  # before the vehicle migration (payments came later)
        "    upgrade(); c = cols()\n"
        "    print(a, b, c)\n"
    )
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"}
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    expected = "['vehicle_color', 'vehicle_model', 'vehicle_plate']"
    assert result.stdout.strip().splitlines()[-1] == f"{expected} [] {expected}"
