"""Design system (Direction A): the three bug fixes, the visible safety note, components and assets."""

import re
from pathlib import Path

import pytest
from flask import render_template_string

from app.extensions import db
from app.models import Interest
from tests.factories import make_message, make_request, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
STATIC = ROOT / "app" / "static"
from tests.test_matching_routes import NOTE_HTML as NOTE, POINTS, RIDE_POINTS  # noqa: E402


def html(response) -> str:
    assert response.status_code == 200
    return response.get_data(as_text=True)


def body_of(page: str) -> str:
    """The page without <head> (so the <title> does not count)."""
    return page.split("</head>", 1)[1]


# --- Bug 1: chat bubble whitespace -------------------------------------------------------------

def test_chat_pre_wrap_is_on_the_text_element_only():
    # Batch 3: the chat styles moved to theme.css; the bubble is .wn-msg, the text element .wn-msg__text.
    css = (TEMPLATES.parent / "static" / "css" / "theme.css").read_text(encoding="utf-8")
    bubble = re.search(r"\.wn-msg\s*\{([^}]*)\}", css).group(1)
    text = re.search(r"\.wn-msg__text\s*\{([^}]*)\}", css).group(1)
    assert "pre-wrap" not in bubble
    assert "pre-wrap" in text


def test_chat_page_keeps_the_message_body_in_chat_text(app, client_for):
    driver, passenger = make_user(), make_user()
    req = make_request(make_ride(driver), passenger, status="accepted")
    make_message(req, passenger, body="line one\nline two")
    db.session.commit()
    page = html(client_for(driver).get(f"/requests/{req.id}/chat"))
    assert '<div class="wn-msg__text">line one\nline two</div>' in page  # batch 3 class name


# --- Bug 2: the accepted passenger sees their own status ----------------------------------------

def test_accepted_passenger_sees_their_seat_not_ride_is_full(app, client_for):
    driver, passenger, other = make_user(), make_user(), make_user()
    ride = make_ride(driver)
    make_request(ride, passenger, status="accepted")
    db.session.commit()

    mine = html(client_for(passenger).get(f"/rides/{ride.id}"))
    assert 'id="booked-notice"' in mine
    assert "You have a seat on this ride." in mine
    assert "This ride is full" not in mine

    theirs = html(client_for(other).get(f"/rides/{ride.id}"))
    assert "This ride is full" in theirs
    assert 'id="booked-notice"' not in theirs


# --- Bug 3: the name appears once on the public profile -----------------------------------------

def test_public_profile_shows_the_name_once(app, client_for):
    person = make_user(name="Laila Hassan")
    viewer = make_user()
    db.session.commit()
    page = body_of(html(client_for(viewer).get(f"/users/{person.id}")))
    # The name is shown once as text; the block button's confirm() dialog also names the person.
    assert page.count(">Laila Hassan<") == 1
    assert page.count("Laila Hassan") == 2 and 'data-confirm="Block Laila Hassan?' in page  # last batch: data-confirm


# --- The visible safety note ----------------------------------------------------------------------

@pytest.fixture
def music(app):
    interest = Interest(name="Music")
    db.session.add(interest)
    db.session.flush()
    return interest


def test_match_note_is_shown_once_on_the_list(app, client_for, music):
    me = make_user()
    me.interests = [music]
    for _ in range(3):
        driver = make_user()
        driver.interests = [music]
        make_ride(driver, **RIDE_POINTS)
    db.session.commit()
    page = html(client_for(me).get(f"/rides?{POINTS}"))
    assert page.count(NOTE) == 1
    assert 'id="match-note"' in page


def test_match_note_is_shown_on_the_ride_detail(app, client_for, music):
    me, driver = make_user(), make_user()
    me.interests = [music]
    driver.interests = [music]
    ride = make_ride(driver, **RIDE_POINTS)
    db.session.commit()
    page = html(client_for(me).get(f"/rides/{ride.id}?{POINTS}"))
    assert 'id="ride-match"' in page
    assert page.count(NOTE) == 1


# --- Components -----------------------------------------------------------------------------------

@pytest.mark.parametrize("status, label", [
    ("open", "Open"), ("full", "Full"), ("cancelled", "Cancelled"), ("completed", "Completed"),
    ("pending", "Pending"), ("accepted", "Accepted"), ("rejected", "Rejected"),
])
def test_status_badge_has_icon_and_text(app, status, label):
    with app.test_request_context():
        out = render_template_string(
            '{% from "components/badges.html" import status_badge %}{{ status_badge(s) }}', s=status)
    assert f"wn-status--{status}" in out
    assert "<svg" in out and 'aria-hidden="true"' in out
    assert out.strip().endswith(f"{label}</span>")


EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⬆⬇←-⇿★☆]")


def test_no_emoji_or_symbol_icons_in_templates_or_js():
    files = list(TEMPLATES.rglob("*.html")) + list((STATIC / "js").rglob("*.js"))
    found = []
    for path in files:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # Arrows inside text links ("← Back") are on unstyled pages listed for a later restyle.
            for ch in EMOJI.findall(line):
                if ch not in "←→":
                    found.append(f"{path.relative_to(ROOT)}:{n} {ch!r}")
    assert not found, found


def test_every_icon_used_exists_in_the_sprite():
    sprite = (STATIC / "icons" / "tabler-sprite.svg").read_text(encoding="utf-8")
    symbols = set(re.findall(r'<symbol[^>]*id="([^"]+)"', sprite))
    used = set()
    for path in TEMPLATES.rglob("*.html"):
        used |= set(re.findall(r"icon\(\s*'([a-z0-9-]+)'", path.read_text(encoding="utf-8")))
    badges = (TEMPLATES / "components" / "badges.html").read_text(encoding="utf-8")
    used |= set(re.findall(r"\('[A-Z][a-z]+', '([a-z0-9-]+)'\)", badges))
    used.add("car")  # the driver marker in map.js
    assert used and used <= symbols, used - symbols


def test_fonts_are_self_hosted_with_swap():
    css = (STATIC / "css" / "theme.css").read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\s*\{([^}]*)\}", css)
    assert len(faces) == 4
    for face in faces:
        assert "font-display: swap" in face
        name = re.search(r"fonts/([\w.-]+\.woff2)", face).group(1)
        assert (STATIC / "fonts" / name).is_file()
    assert (STATIC / "fonts" / "OFL-Overpass.txt").is_file()
    assert (STATIC / "fonts" / "OFL-AtkinsonHyperlegibleNext.txt").is_file()
    for path in list(TEMPLATES.rglob("*.html")) + list((STATIC / "css").rglob("*.css")):
        assert "fonts.googleapis.com" not in path.read_text(encoding="utf-8"), path


# --- Layout -----------------------------------------------------------------------------------------

def test_my_rides_nav_shows_pending_incoming_count(app, client_for):
    driver = make_user()
    ride = make_ride(driver)
    make_request(ride, make_user())
    make_request(ride, make_user())
    db.session.commit()
    page = html(client_for(driver).get("/"))
    assert 'aria-label="2 pending requests">2</span>' in page


def test_layout_has_skip_link_landmarks_and_reaches_every_section(app, client_for):
    page = html(client_for(make_user()).get("/"))
    assert '<a class="wn-skip" href="#content">' in page
    assert '<main id="content"' in page and "<footer" in page and "<nav" in page
    for path in ["/rides", "/rides/mine", "/chats", "/notifications", "/dashboard", "/history",
                 "/requests/incoming", "/requests/mine", "/profile", "/blocks", "/matching-demo",
                 "/terms", "/privacy", "/safety"]:
        assert f'href="{path}"' in page, path
    assert 'action="/logout"' in page


# --- Logo ---------------------------------------------------------------------------------------------

def test_header_shows_the_w_route_wordmark_named_wnesny(app, client):
    page = html(client.get("/"))
    assert '<span class="wn-wordmark" role="img" aria-label="Wnesny">' in page
    assert 'class="wn-mark"' in page and 'class="wn-mark__route"' in page
    assert '<span aria-hidden="true">nesny</span>' in page
    assert 'rel="icon" href="/static/brand/favicon.svg"' in page


def test_brand_files_exist_and_use_only_theme_colours():
    brand = STATIC / "brand"
    allowed = {"#0A6E69", "#102A43", "#FFFFFF", "#F4F7F6"}  # Teal, Ink, Surface, Paper
    for name in ("wnesny-logo.svg", "wnesny-mark.svg", "favicon.svg"):
        svg = (brand / name).read_text(encoding="utf-8")
        assert svg.lstrip().startswith("<svg")
        colours = set(re.findall(r"#[0-9A-Fa-f]{6}\b", svg))
        assert colours and colours <= allowed, (name, colours - allowed)
        assert "fonts.googleapis.com" not in svg and "<script" not in svg
    assert "data:font/woff2;base64," in (brand / "wnesny-logo.svg").read_text(encoding="utf-8")
