"""Restyle batch 1: register, log in, edit profile, public profile, offer a ride, error pages."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from flask import render_template

from app.extensions import db
from app.models import Interest
from tests.conftest import PASSWORD
from tests.factories import make_request, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
CHANGED = ["auth/register.html", "auth/login.html", "profile/edit.html", "users/profile.html", "rides/new.html",
           "errors/error.html", "components/forms.html", "components/choices.html", "components/notice.html",
           "_people.html"]
NEW_JS = [ROOT / "app" / "static" / "js" / "forms.js", ROOT / "app" / "static" / "js" / "ride_preview.js"]


class Controls(HTMLParser):
    """Collects form controls, labels (for=...), buttons and forms from a page."""

    def __init__(self):
        super().__init__()
        self.controls, self.label_for, self.buttons, self.forms = [], set(), [], []
        self._form = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._form = {"method": (a.get("method") or "get").lower(), "csrf": False}
            self.forms.append(self._form)
        if tag in ("input", "select", "textarea"):
            self.controls.append((tag, a))
            if self._form is not None and a.get("name") == "csrf_token":
                self._form["csrf"] = True
        if tag == "label" and a.get("for"):
            self.label_for.add(a["for"])
        if tag == "button":
            self.buttons.append(a)

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None


def parse(page: str) -> Controls:
    parser = Controls()
    parser.feed(page)
    return parser


def html(response, status=200) -> str:
    assert response.status_code == status
    return response.get_data(as_text=True)


@pytest.fixture
def interests(app):
    items = [Interest(name=n) for n in ("Music", "Travel", "Football", "Cooking")]
    db.session.add_all(items)
    db.session.commit()
    return items


def pages_for(app, client, client_for, interests):
    me, other = make_user(name="Mona Saber"), make_user(name="Omar Fathy")
    db.session.commit()
    c = client_for(me)
    return {
        "/register": html(client.get("/register")),
        "/login": html(client.get("/login")),
        "/profile": html(c.get("/profile")),
        f"/users/{other.id}": html(c.get(f"/users/{other.id}")),
        "/rides/new": html(c.get("/rides/new")),
    }


# ---- Labels, autocomplete, password toggles ---------------------------------------------------------------

def test_every_input_on_these_pages_has_a_label(app, client, client_for, interests):
    for url, page in pages_for(app, client, client_for, interests).items():
        parsed = parse(page.split("<main", 1)[1])        # the page itself, not the header's search or menus
        for tag, a in parsed.controls:
            if a.get("type") in ("hidden", "submit", "button") or a.get("name") == "csrf_token":
                continue
            labelled = (a.get("id") and a["id"] in parsed.label_for) or a.get("aria-label")
            assert labelled, (url, tag, a)


def test_register_and_login_use_the_right_types_and_autocomplete(app, client):
    register = {a.get("name"): a for _, a in parse(html(client.get("/register"))).controls}
    assert register["name"]["autocomplete"] == "name"
    assert register["email"]["type"] == "email" and register["email"]["autocomplete"] == "email"
    assert register["password"]["type"] == "password" and register["password"]["autocomplete"] == "new-password"
    login = {a.get("name"): a for _, a in parse(html(client.get("/login"))).controls}
    assert login["email"]["type"] == "email" and login["email"]["autocomplete"] == "email"
    assert login["password"]["autocomplete"] == "current-password"


@pytest.mark.parametrize("url", ["/register", "/login"])
def test_password_toggle_is_a_type_button_with_aria(app, client, url):
    page = html(client.get(url))
    toggles = [b for b in parse(page).buttons if "data-password-toggle" in b]
    assert len(toggles) == 1
    assert toggles[0]["type"] == "button" and toggles[0]["aria-controls"] == "password"
    assert toggles[0]["aria-pressed"] == "false"
    assert "js/forms.js" in page


def test_register_keeps_input_but_never_the_password_and_shows_the_summary(app, client, csrf_post, user):
    response = csrf_post("/register", {"name": "Other", "email": "sara@example.com", "password": "secret-pass-99",
                                       "conversation_preference": "quiet", "accept_terms": "yes", "gender": "male"})
    page = html(response, 400)
    assert 'value="Other"' in page and 'value="sara@example.com"' in page
    assert "secret-pass-99" not in page
    summary = page.split('id="form-summary"', 1)[1].split("</form>", 1)[0]
    assert "An account with this email already exists." in summary
    assert re.search(r'id="pref-quiet"[^>]*\bchecked\b', page)
    assert page.count("An account with this email already exists.") == 1      # not shown twice


def test_register_keeps_terms_checkbox_links_and_chat_explanation(app, client):
    page = html(client.get("/register"))
    assert "I am 18 or older and I agree to the" in page and 'href="/terms"' in page and 'href="/privacy"' in page
    assert "This helps us suggest rides with the right amount of chat." in page
    assert "Already have an account?" in page and 'href="/login"' in page


def test_login_error_does_not_reveal_whether_the_email_exists(app, client, csrf_post, user):
    wrong_email = html(csrf_post("/login", {"email": "nobody@example.com", "password": PASSWORD}), 401)
    wrong_password = html(csrf_post("/login", {"email": user.email, "password": "not-the-password"}), 401)
    for page in (wrong_email, wrong_password):
        assert "Incorrect email or password." in page
        assert "not-the-password" not in page
    assert 'value="nobody@example.com"' in wrong_email


def test_login_keeps_the_next_field(app, client):
    assert 'name="next" value="/rides/new"' in html(client.get("/login?next=/rides/new"))


# ---- Edit profile ----------------------------------------------------------------------------------------------

def test_interest_chips_and_choices_are_real_inputs(app, logged_in_client, interests):
    page = html(logged_in_client.get("/profile"))
    controls = parse(page).controls
    chips = [a for _, a in controls if a.get("name") == "interest_ids"]
    assert len(chips) == len(interests) and all(a["type"] == "checkbox" for a in chips)
    chat = [a for _, a in controls if a.get("name") == "conversation_preference"]
    assert {a["value"] for a in chat} == {"talkative", "quiet", "depends"} and all(a["type"] == "radio" for a in chat)
    visibility = [a for _, a in controls if a.get("name") == "education_visibility"]
    assert {a["value"] for a in visibility} == {"public", "matches", "private"}
    assert all(a["type"] == "radio" for a in visibility)
    assert "0 selected" in page
    assert "Interests help us suggest rides with people you will get along with." in page


def test_profile_sections_and_visibility_explanations(app, logged_in_client, interests):
    page = html(logged_in_client.get("/profile"))
    for heading in ("About you", "Interests", "Conversation", "Education"):
        assert f">{heading}" in page, heading
    assert "Anyone who views your profile or your rides can see it." in page
    assert "Only people you have shared an accepted ride with can see it." in page
    assert "Nobody else can see it." in page
    assert "Every education field is optional." in page
    assert "Save profile" in page and "wn-savebar" in page


def test_completeness_hint_only_when_interests_are_missing(app, logged_in_client, csrf_post, interests):
    assert "Add your interests to get better recommendations." in html(logged_in_client.get("/profile"))
    csrf_post("/profile", {"name": "Sara Ali", "conversation_preference": "quiet", "education_visibility": "private",
                           "interest_ids": [str(interests[0].id)]})
    page = html(logged_in_client.get("/profile"))
    assert "get better recommendations" not in page
    assert "1 selected" in page


# ---- Public profile ------------------------------------------------------------------------------------------------

def edu_user(visibility):
    return make_user(name="Edu Person", email=f"edu-{visibility}@example.com", education_visibility=visibility,
                     institution="Cairo University", field_of_study="Pharmacy")


@pytest.mark.parametrize("visibility, visible", [("public", True), ("matches", False), ("private", False)])
def test_public_profile_education_follows_the_visibility_rule(app, client_for, visibility, visible):
    person, viewer = edu_user(visibility), make_user()
    db.session.commit()
    page = html(client_for(viewer).get(f"/users/{person.id}"))
    assert ("Cairo University" in page) is visible
    assert ('id="profile-education"' in page) is visible
    assert person.email not in page and viewer.email not in page


def test_matches_education_is_shown_after_a_shared_accepted_ride(app, client_for):
    person, viewer = edu_user("matches"), make_user()
    make_request(make_ride(person), viewer, status="accepted")
    db.session.commit()
    assert "Cairo University" in html(client_for(viewer).get(f"/users/{person.id}"))


def test_public_profile_name_once_rating_and_shared_interests_first(app, client_for, interests):
    music, travel, football = interests[0], interests[1], interests[2]
    person, viewer = make_user(name="Hana Mostafa"), make_user()
    person.interests = [football, music, travel]
    viewer.interests = [travel]
    db.session.commit()
    page = html(client_for(viewer).get(f"/users/{person.id}")).split("</head>", 1)[1]
    assert page.count(">Hana Mostafa<") == 1
    assert "No reviews yet" in page and "0.0" not in page
    assert "You share 1 interest." in page
    tags = page.split('class="wn-tags"', 1)[1].split("</ul>", 1)[0]
    assert tags.index("Travel") < tags.index("Football") < tags.index("Music")
    assert "wn-tag--shared" in tags and "Shared interest: " in tags


def test_report_and_block_live_in_the_more_menu_with_the_same_rules(app, client_for):
    me, partner, stranger = make_user(), make_user(), make_user()
    make_request(make_ride(partner), me)
    db.session.commit()
    c = client_for(me)
    partner_page = html(c.get(f"/users/{partner.id}"))
    menu = partner_page.split('id="profile-actions"', 1)[1].split("</ul>", 1)[0]
    assert f'/users/{partner.id}/report"' in menu and f'/users/{partner.id}/block"' in menu
    assert 'data-confirm="Block ' in menu and 'name="csrf_token"' in menu  # last batch: data-confirm
    stranger_menu = html(c.get(f"/users/{stranger.id}")).split('id="profile-actions"', 1)[1].split("</ul>", 1)[0]
    assert "/report" not in stranger_menu and f'/users/{stranger.id}/block"' in stranger_menu
    own = html(c.get(f"/users/{me.id}"))
    assert 'id="profile-actions"' not in own and 'href="/blocks"' in own and "Edit profile" in own


# ---- Offer a ride ---------------------------------------------------------------------------------------------------

def test_offer_ride_keeps_fields_pickers_and_adds_the_preview(app, logged_in_client):
    page = html(logged_in_client.get("/rides/new"))
    names = {a.get("name") for _, a in parse(page).controls}
    assert {"origin", "destination", "departure_time", "notes", "origin_lat", "origin_lng",
            "destination_lat", "destination_lng"} <= names
    assert 'type="datetime-local"' in page and "Publish ride" in page
    assert page.count("<details") == 2 and "<details class=\"mt-2\" open" not in page  # pickers collapsed
    assert "Choose a public meeting point, not your home address." in page
    assert 'id="route-preview"' in page and 'id="tpl-route-preview"' in page and "js/ride_preview.js" in page
    assert page.index('name="origin"') < page.index('name="destination"') < page.index('name="departure_time"') \
        < page.index('name="notes"') < page.index("Publish ride")


# ---- Error pages ------------------------------------------------------------------------------------------------------

def test_404_and_405_render_the_shared_error_page(app, client, logged_in_client):
    page = html(client.get("/no-such-page"), 404)
    assert "Page not found" in page and 'href="/"' in page and "Go to home" in page
    assert "The requested URL was not found" not in page
    assert "This action isn&#39;t available here" in html(logged_in_client.get("/logout"), 405)


def test_400_csrf_error_keeps_its_own_sentence(app, client):
    page = html(client.post("/login", data={"email": "a@b.co", "password": "x"}), 400)
    assert "This form has expired or is invalid." in page and "Go to home" in page


def test_429_and_403_error_pages(app):
    with app.test_request_context("/login"):
        page = render_template("errors/error.html", code=429, description="Too many failed login attempts. Wait.")
        assert "Too many attempts" in page and "Too many failed login attempts" in page and "Go to home" in page
        generic = render_template("errors/error.html", code=429,
                                  description="This user has exceeded an allotted request count. Try again later.")
        assert "Wait a few minutes, then try again later." in generic
    with app.test_request_context("/somewhere"):
        page = render_template("errors/error.html", code=403, description="")
        assert "Log in" in page and "/login?next=" in page


# ---- Safety and hygiene ----------------------------------------------------------------------------------------------

def test_every_post_form_on_these_pages_has_a_csrf_token(app, client, client_for, interests):
    for url, page in pages_for(app, client, client_for, interests).items():
        for form in parse(page).forms:
            if form["method"] == "post":
                assert form["csrf"], url


def test_user_text_is_escaped_on_the_public_profile(app, client_for):
    person = make_user(name='<script>alert("n")</script>', bio="<b>bio</b>")
    db.session.commit()
    page = html(client_for(make_user()).get(f"/users/{person.id}"))
    assert '<script>alert("n")</script>' not in page and "<b>bio</b>" not in page
    assert "&lt;b&gt;bio&lt;/b&gt;" in page


def test_changed_templates_have_no_emoji_and_only_sprite_icons():
    sprite = (ROOT / "app" / "static" / "icons" / "tabler-sprite.svg").read_text(encoding="utf-8")
    symbols = set(re.findall(r'<symbol[^>]*id="([^"]+)"', sprite))
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐←-⇿]")
    for name in CHANGED:
        text = (TEMPLATES / name).read_text(encoding="utf-8")
        assert not emoji.search(text), name
        used = set(re.findall(r"icon\(\s*'([a-z0-9-]+)'", text))
        assert used <= symbols, (name, used - symbols)
    assert {"dots", "star", "check", "flag", "ban"} <= symbols


def test_new_javascript_never_uses_inner_html():
    for path in NEW_JS:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text), path.name
        assert "insertAdjacentHTML" not in text and "document.write" not in text, path.name
