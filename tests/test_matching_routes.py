import re
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Interest
from app.models.base import local_now
from tests.factories import make_ride, make_user

NOTE = "Recommendation score based on shared interests, route and preferences. It is not a safety or trust rating."


def html(response) -> str:
    return response.get_data(as_text=True)


@pytest.fixture
def music(app):
    interest = Interest(name="Music")
    db.session.add(interest)
    db.session.flush()
    return interest


def test_visitor_sees_rides_without_scores(client, music):
    driver = make_user(conversation_preference="quiet")
    driver.interests = [music]
    make_ride(driver, origin="Visible Origin")
    db.session.commit()

    page = html(client.get("/rides"))

    assert "Visible Origin" in page
    assert "Match " not in page and NOTE not in page
    assert "leaflet" not in page.lower()


def test_logged_in_user_sees_score_reasons_and_note(app, client_for, music):
    me = make_user(conversation_preference="quiet")
    me.interests = [music]
    driver = make_user(conversation_preference="quiet")
    driver.interests = [music]
    make_ride(driver)
    db.session.commit()

    page = html(client_for(me).get("/rides"))

    assert "Match 100%" in page
    assert "Shares Music" in page  # the card words shared interests this way; the full reason is on the ride page
    assert "You both prefer quiet rides." in page
    assert NOTE in page
    assert "best matches first" in page


def test_ride_without_any_score_shows_no_badge(app, client_for):
    """With only education weighted, a driver without public education gets no score and no badge."""
    app.config["MATCH_WEIGHTS"] = {"education": 1.0}
    me = make_user(education_visibility="public", institution="Badya")
    make_ride(make_user(), origin="Unscored Origin")
    db.session.commit()

    page = html(client_for(me).get("/rides"))

    assert "Unscored Origin" in page
    assert "Match " not in page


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
    assert "No rides match your search." in html(response)


def test_search_with_valid_map_points_and_time_works(app, client_for):
    when = (local_now() + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)
    make_ride(make_user(), origin="Route Ride", departure_time=when,
              route_geometry="[[30.0,31.0],[30.0,31.1]]")
    db.session.commit()

    page = html(client_for(make_user()).get(
        f"/rides?date={when:%Y-%m-%d}&time=09:30&pickup_lat=30.001&pickup_lng=31.02&dropoff_lat=30&dropoff_lng=31.08"
    ))

    assert "Route Ride" in page
    assert "It departs 30 minutes from your preferred time." in page or "on this route" in page
    assert 'id="search-points"' in page and "collapse show" in page  # points given: section stays open


def test_search_form_has_time_field_and_collapsed_map_section(app, client_for):
    page = html(client_for(make_user()).get("/rides"))

    assert 'type="time"' in page and 'name="time"' in page
    assert 'class="collapse " id="search-points"' in page
    assert page.count("data-picker") == 2
    assert "Choose a public meeting point, not your home address." in page


def test_hint_shown_when_user_has_no_interests(app, client_for, music):
    without = make_user()
    with_interests = make_user()
    with_interests.interests = [music]
    db.session.commit()

    assert "Add your interests in your profile to get better recommendations." in html(client_for(without).get("/rides"))
    assert 'href="/profile"' in html(client_for(without).get("/rides"))
    assert 'id="interests-hint"' not in html(client_for(with_interests).get("/rides"))


def test_script_in_user_name_and_interest_is_escaped(app, client_for):
    evil = Interest(name="<script>alert('i')</script>")
    db.session.add(evil)
    me = make_user(conversation_preference="quiet")
    me.interests = [evil]
    driver = make_user(name="<script>alert('n')</script>", conversation_preference="quiet")
    driver.interests = [evil]
    ride = make_ride(driver)
    db.session.commit()
    c = client_for(me)

    for page in (html(c.get("/rides")), html(c.get(f"/rides/{ride.id}"))):
        assert "<script>alert(" not in page
        assert "&lt;script&gt;alert(&#39;i&#39;)&lt;/script&gt;" in page  # the shared interest in the reason
        assert "&lt;script&gt;alert(&#39;n&#39;)&lt;/script&gt;" in page  # the driver's name


def test_detail_page_shows_score_for_logged_in_non_driver_only(app, client, client_for, music):
    me = make_user(conversation_preference="quiet")
    me.interests = [music]
    driver = make_user(conversation_preference="quiet")
    driver.interests = [music]
    ride = make_ride(driver)
    db.session.commit()

    assert 'id="ride-match"' in html(client_for(me).get(f"/rides/{ride.id}"))
    assert "Match 100%" in html(client_for(me).get(f"/rides/{ride.id}"))
    assert 'id="ride-match"' not in html(client_for(driver).get(f"/rides/{ride.id}"))
    assert 'id="ride-match"' not in html(client.get(f"/rides/{ride.id}"))


def test_pages_never_call_the_score_a_safety_or_trust_score(app, client_for, music):
    me = make_user(conversation_preference="quiet")
    me.interests = [music]
    driver = make_user(conversation_preference="quiet")
    driver.interests = [music]
    ride = make_ride(driver)
    db.session.commit()
    c = client_for(me)

    for page in (html(c.get("/rides")), html(c.get(f"/rides/{ride.id}"))):
        # The site footer links to the public "Safety tips" page on every page; that is not about the score.
        without_note = re.sub(r"<footer.*?</footer>", "", page.replace(NOTE, ""), flags=re.S)
        assert not re.search(r"\b(safe|safety|trust|trustworthy)\b", without_note, re.I)
