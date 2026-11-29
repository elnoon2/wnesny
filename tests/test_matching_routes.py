"""Find a ride and the ride page with the AI matching (Naive Bayes + hard constraints, app/services/ai_matching.py)."""

import re
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Interest
from app.models.base import local_now
from app.services import ai_matching
from tests.factories import make_ride, make_user

NOTE = ("Match = the model's expected chance of a good trip (rated 4 or 5), from shared interests, the route, the time "
        "and preferences. It describes the trip estimate only, not the person.")
# Supported map points: the ride goes Mohandessin -> Downtown; the passenger rides Dokki -> Tahrir, on the way.
RIDE_POINTS = {"origin_lat": 30.05326, "origin_lng": 31.20186, "destination_lat": 30.0618, "destination_lng": 31.246}
PICKUP, DROPOFF = (30.03823, 31.21136), (30.04439, 31.23575)
NOTE_HTML = NOTE.replace("'", "&#39;")
POINTS = f"pickup_lat={PICKUP[0]}&pickup_lng={PICKUP[1]}&dropoff_lat={DROPOFF[0]}&dropoff_lng={DROPOFF[1]}"


def html(response) -> str:
    return response.get_data(as_text=True)


@pytest.fixture
def music(app):
    interest = Interest(name="Music")
    db.session.add(interest)
    db.session.flush()
    return interest


def mapped_ride(driver, **overrides):
    return make_ride(driver, **{**RIDE_POINTS, **overrides})


def test_visitor_sees_rides_without_scores(client, music):
    make_ride(make_user(), origin="Visible Origin")
    db.session.commit()

    page = html(client.get("/rides"))

    assert "Visible Origin" in page
    assert "Match " not in page and NOTE_HTML not in page


def test_search_with_points_ranks_and_shows_percentage_and_note(app, client_for, music):
    me = make_user(conversation_preference="quiet")
    me.interests = [music]
    driver = make_user(conversation_preference="quiet")
    driver.interests = [music]
    mapped_ride(driver, origin="Mapped Origin")
    db.session.commit()

    page = html(client_for(me).get(f"/rides?{POINTS}"))

    assert "Mapped Origin" in page and re.search(r"Match \d+%", page)
    assert NOTE_HTML in page and "best matches first" in page
    assert 'id="needs-points-note"' not in page


def test_search_without_points_lists_rides_unranked_with_a_message(app, client_for, music):
    mapped_ride(make_user(), origin="Plain Origin")
    db.session.commit()

    page = html(client_for(make_user()).get("/rides"))

    assert "Plain Origin" in page
    assert 'id="needs-points-note"' in page and ai_matching.NEEDS_POINTS_MESSAGE in page
    assert not re.search(r"Match \d+%", page) and "best matches first" not in page


def test_search_hides_rides_that_break_a_rule(app, client_for):
    # Same ride, opposite direction: Downtown -> Mohandessin cannot take the passenger Dokki -> Tahrir.
    mapped_ride(make_user(), origin="Wrong Way", origin_lat=RIDE_POINTS["destination_lat"],
                origin_lng=RIDE_POINTS["destination_lng"], destination_lat=RIDE_POINTS["origin_lat"],
                destination_lng=RIDE_POINTS["origin_lng"])
    mapped_ride(make_user(), origin="Right Way")
    make_ride(make_user(), origin="No Points")               # a ride without map points cannot be checked
    db.session.commit()

    page = html(client_for(make_user()).get(f"/rides?{POINTS}"))

    assert "Right Way" in page and "Wrong Way" not in page and "No Points" not in page


def test_search_with_time_keeps_only_rides_within_15_minutes(app, client_for):
    when = (local_now() + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)
    mapped_ride(make_user(), origin="On Time", departure_time=when)
    mapped_ride(make_user(), origin="Too Late", departure_time=when + timedelta(hours=2))
    db.session.commit()

    page = html(client_for(make_user()).get(f"/rides?date={when:%Y-%m-%d}&time=09:05&{POINTS}"))

    assert "On Time" in page and "Too Late" not in page
    assert 'id="search-points"' in page and "collapse show" in page  # points given: section stays open


@pytest.mark.parametrize("params", [
    "pickup_lat=999&pickup_lng=31",
    "pickup_lat=30",
    "dropoff_lat=abc&dropoff_lng=31",
    "time=25:99",
    "date=31/12/2030",
])
def test_invalid_search_parameters_give_friendly_message(app, client_for, params):
    response = client_for(make_user()).get(f"/rides?{params}")

    assert response.status_code == 200
    assert 'class="alert alert-danger' in html(response)


def test_search_form_has_time_field_and_collapsed_map_section(app, client_for):
    page = html(client_for(make_user()).get("/rides"))

    assert 'type="time"' in page and 'name="time"' in page
    assert 'class="collapse " id="search-points"' in page
    assert page.count("data-picker") == 2


def test_card_links_carry_the_search_points_to_the_ride_page(app, client_for):
    ride = mapped_ride(make_user())
    db.session.commit()

    page = html(client_for(make_user()).get(f"/rides?{POINTS}"))

    assert re.search(rf'href="/rides/{ride.id}\?[^"]*pickup_lat={PICKUP[0]}', page)


def test_detail_page_with_points_shows_the_match(app, client, client_for, music):
    me = make_user(conversation_preference="quiet")
    me.interests = [music]
    driver = make_user(conversation_preference="quiet")
    ride = mapped_ride(driver)
    db.session.commit()

    mine = html(client_for(me).get(f"/rides/{ride.id}?{POINTS}"))
    assert 'id="ride-match"' in mine and re.search(r"Match \d+%", mine)
    assert 'id="ride-match"' not in html(client_for(driver).get(f"/rides/{ride.id}?{POINTS}"))
    assert 'id="ride-match"' not in html(client.get(f"/rides/{ride.id}?{POINTS}"))


def test_detail_page_explains_why_there_is_no_match(app, client_for):
    ride = mapped_ride(make_user())
    db.session.commit()

    far = html(client_for(make_user()).get(f"/rides/{ride.id}?pickup_lat=30.5&pickup_lng=31.5"
                                            f"&dropoff_lat={DROPOFF[0]}&dropoff_lng={DROPOFF[1]}"))

    assert 'id="match-problem"' in far and "supported point" in far


def test_script_in_user_name_and_interest_is_escaped(app, client_for):
    evil = Interest(name="<script>alert('i')</script>")
    db.session.add(evil)
    me = make_user(conversation_preference="quiet")
    me.interests = [evil]
    driver = make_user(name="<script>alert('n')</script>", conversation_preference="quiet")
    driver.interests = [evil]
    ride = mapped_ride(driver)
    db.session.commit()
    c = client_for(me)

    for page in (html(c.get(f"/rides?{POINTS}")), html(c.get(f"/rides/{ride.id}?{POINTS}"))):
        assert "<script>alert(" not in page
        assert "&lt;script&gt;alert(&#39;n&#39;)&lt;/script&gt;" in page  # the driver's name


def test_pages_never_call_the_match_a_safety_or_trust_score(app, client_for, music):
    me = make_user(conversation_preference="quiet")
    me.interests = [music]
    driver = make_user(conversation_preference="quiet")
    driver.interests = [music]
    ride = mapped_ride(driver)
    db.session.commit()
    c = client_for(me)

    for page in (html(c.get(f"/rides?{POINTS}")), html(c.get(f"/rides/{ride.id}?{POINTS}"))):
        # The site footer links to the public "Safety tips" page on every page; that is not about the match.
        without_footer = re.sub(r"<footer.*?</footer>", "", page, flags=re.S)
        assert not re.search(r"\b(safe|safety|trust|trustworthy)\b", without_footer, re.I)
