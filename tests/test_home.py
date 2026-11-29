"""Home page: a first-time visitor is told what Wnesny is and does above the search; signed-in users keep the short
version. Both always have the search, Ride now / Drive now, and the rides leaving soon."""

import re

from app.extensions import db
from tests.factories import make_ride, make_user

WHAT = "Carpooling in Cairo and Giza"
POINTS = ("Matched by route and interests", "See the exact price before you book",
          "Option to ride with your own gender only")


def text(response):
    assert response.status_code == 200
    return response.get_data(as_text=True)


def test_a_visitor_is_told_what_the_site_is_and_does(client):
    page = text(client.get("/"))
    assert WHAT in page
    assert "Share your daily ride with people who get along with you." in page
    assert "Drivers offer the empty seat in their car." in page and "shares the cost" in page
    for point in POINTS:
        assert point in page


def test_the_explanation_comes_before_the_search_and_has_one_h1(client):
    page = text(client.get("/"))
    assert page.index(WHAT) < page.index('aria-label="Find a ride"') < page.index("Rides leaving soon")
    assert len(re.findall(r"<h1\b", page)) == 1


def test_the_points_are_a_real_list_with_decorative_icons(client):
    page = text(client.get("/"))
    block = page.split('class="wn-hero__points')[1].split("</ul>")[0]
    assert block.count("<li>") == 3
    assert 'aria-label="Why Wnesny"' in page
    assert block.count('aria-hidden="true"') == 3  # the check icons are not read out


def test_a_signed_in_user_keeps_the_short_home(app, client_for):
    user = make_user()
    db.session.commit()
    page = text(client_for(user).get("/"))
    assert "Share the road with someone you get along with." in page
    assert WHAT not in page
    for point in POINTS:
        assert point not in page


def test_both_versions_keep_search_instant_buttons_and_rides(app, client, client_for):
    ride = make_ride(make_user(name="Karim"), origin="Dokki", destination="Smart Village")
    viewer = make_user()
    db.session.commit()
    for page in (text(client.get("/")), text(client_for(viewer).get("/"))):
        assert 'action="/rides"' in page and 'name="origin"' in page and 'name="destination"' in page
        assert 'href="/instant/ride"' in page and 'href="/instant/drive"' in page
        assert f'href="/rides/{ride.id}"' in page and "with Karim" in page


def test_the_hero_styles_use_design_tokens_only():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "app/static/css/theme.css").read_text(encoding="utf-8")
    hero = "\n".join(line for line in css.splitlines() if line.startswith((".wn-hero__", "                   ")))
    assert ".wn-hero__kicker" in hero and ".wn-hero__points" in hero
    assert not re.search(r"#[0-9A-Fa-f]{3,6}\b", hero)
