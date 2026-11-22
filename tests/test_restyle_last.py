"""Last restyle batch: review form, report form, blocked users, Terms/Privacy/Safety, Matching Results, and the
whole-app sweep (every template and every script)."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Block, Interest, Notification, Report, Review
from app.services import safety_service
from tests.factories import make_completed_ride, make_request, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
JS = ROOT / "app" / "static" / "js"
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐←-⇿★☆]")
DRAFT = "Draft: this text must be reviewed by a legal professional before real use."


def html(response, status=200) -> str:
    assert response.status_code == status
    return response.get_data(as_text=True)


class Inputs(HTMLParser):
    """Visible form controls inside <main>, and the ids that have a <label for>."""

    def __init__(self):
        super().__init__()
        self.controls, self.labelled, self.in_main = [], set(), False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "main":
            self.in_main = True
        if not self.in_main:
            return
        if tag == "label" and a.get("for"):
            self.labelled.add(a["for"])
        if tag in ("input", "select", "textarea") and a.get("type") not in ("hidden", "submit", "button"):
            self.controls.append(a)

    def handle_endtag(self, tag):
        if tag == "main":
            self.in_main = False


def assert_every_input_has_a_label(page: str):
    parser = Inputs()
    parser.feed(page)
    assert parser.controls, "no inputs found"
    for control in parser.controls:
        assert control.get("id") in parser.labelled, control


# ---- Review form ----------------------------------------------------------------------------------------

@pytest.fixture
def completed(app):
    ride, driver, passenger = make_completed_ride(make_user(name="Driver Dina"), make_user(name="Passenger Pat"),
                                                  origin="Review Origin")
    db.session.commit()
    return ride, driver, passenger


def test_review_form_has_five_labelled_star_radios_and_the_sentence(completed, client_for):
    ride, driver, passenger = completed
    page = html(client_for(passenger).get(f"/rides/{ride.id}/review"))

    radios = re.findall(r'<input type="radio" class="wn-stars__input" name="rating" id="rating-(\d)" value="(\d)"', page)
    assert [v for _, v in radios] == ["1", "2", "3", "4", "5"]
    for value, word in ((1, "Poor"), (2, "Fair"), (3, "Good"), (4, "Very good"), (5, "Excellent")):
        assert re.search(rf'<label class="wn-stars__label" for="rating-{value}">.*?{value}<span class="visually-hidden"> stars?,</span> {word}</span>',
                         page, re.S)
    assert 'data-required-group="Choose a rating from 1 to 5 stars."' in page  # linked to the group by forms.js
    assert ("Your rating and comment appear on their public profile with your name. You can't edit them afterwards."
            in page.replace("\n      ", " ").replace("&#39;", "'"))
    assert ">Submit rating</button>" in page and "Driver Dina" in page and "Your driver on this ride." in page
    assert "Review Origin" in page and "wn-route" in page
    assert 'data-count-from="450"' in page and 'maxlength="500"' in page and 'id="comment-count"' in page
    assert_every_input_has_a_label(page)


def test_review_reviewee_is_never_read_from_the_form(completed, client_for):
    ride, driver, passenger = completed
    c = client_for(passenger)
    response = c.post(f"/rides/{ride.id}/review", data={"csrf_token": c.csrf_token, "rating": "5",
                                                        "reviewee_id": str(passenger.id)})
    assert response.status_code == 302
    review = db.session.query(Review).one()
    assert review.reviewee_id == driver.id


def test_review_rules_and_messages_are_unchanged(completed, client_for):
    ride, driver, passenger = completed
    c = client_for(passenger)
    response = c.post(f"/rides/{ride.id}/review", data={"csrf_token": c.csrf_token, "rating": ""})
    page = html(response, 400)
    assert "Please choose a rating from 1 to 5 stars." in page  # the service message, in the form summary
    assert 'class="wn-form-summary"' in page
    stranger_page = client_for(make_user()).get(f"/rides/{ride.id}/review")
    assert stranger_page.status_code == 302  # not a participant
    open_ride = make_ride(driver)
    make_request(open_ride, passenger, status="accepted")
    db.session.commit()
    assert c.get(f"/rides/{open_ride.id}/review").status_code == 302  # not completed


# ---- Report form ----------------------------------------------------------------------------------------

def test_report_reasons_are_radios_and_the_person_is_not_told(app, client_for):
    me, other = make_user(), make_user(name="Reported Rana")
    make_request(make_ride(other, origin="Shared Origin"), me)
    db.session.commit()
    c = client_for(me)
    page = html(c.get(f"/users/{other.id}/report"))

    reasons = re.findall(r'<input type="radio" class="wn-radio__input" name="reason" id="reason-([a-z_]+)"', page)
    assert reasons == ["harassment", "unsafe_driving", "no_show", "inappropriate_messages", "fake_profile", "other"]
    for label in ("Harassment", "Unsafe driving", "Did not show up", "Inappropriate messages", "Fake profile", "Other"):
        assert f">{label}</label>" in page
    assert "Reports are reviewed by people. The person you report is not told." in page
    assert ">Send report</button>" in page and "Shared Origin" in page and 'name="ride_id"' in page
    assert 'data-count-from="450"' in page and 'id="details-count"' in page
    assert_every_input_has_a_label(page)

    before = db.session.query(Notification).filter_by(user_id=other.id).count()
    response = c.post(f"/users/{other.id}/report", data={"csrf_token": c.csrf_token, "reason": "harassment", "ride_id": ""})
    assert response.status_code == 302
    assert db.session.query(Report).filter_by(reporter_id=me.id, reported_id=other.id).count() == 1
    assert db.session.query(Notification).filter_by(user_id=other.id).count() == before  # never told


def test_report_without_a_reason_keeps_the_service_message(app, client_for):
    me, other = make_user(), make_user()
    make_request(make_ride(other), me)
    db.session.commit()
    c = client_for(me)
    page = html(c.post(f"/users/{other.id}/report", data={"csrf_token": c.csrf_token, "reason": ""}), 400)
    assert "Please choose a reason for the report." in page


# ---- Blocked users --------------------------------------------------------------------------------------

def test_blocked_users_empty_state_and_unblock(app, client_for):
    me, other = make_user(), make_user(name='Bad "Bob" <b>')
    db.session.commit()
    c = client_for(me)
    page = html(c.get("/blocks"))
    assert "You haven&#39;t blocked anyone." in page and 'class="wn-empty"' in page

    safety_service.block_user(me, other.id)
    page = html(c.get("/blocks"))
    assert f'action="/users/{other.id}/unblock"' in page and ">Unblock</button>" in page
    assert "Bad &#34;Bob&#34; &lt;b&gt;" in page and "<b>" not in page.split("<main", 1)[1].split("</main>")[0]
    response = c.post(f"/users/{other.id}/unblock", data={"csrf_token": c.csrf_token}, follow_redirects=True)
    assert "You haven&#39;t blocked anyone." in html(response)
    assert db.session.query(Block).count() == 0


def test_block_confirmation_is_an_escaped_attribute(app, client_for):
    me, other = make_user(), make_user(name='O\'Neil "<script>"')
    db.session.commit()
    page = html(client_for(me).get(f"/users/{other.id}"))
    assert 'data-confirm="Block O&#39;Neil &#34;&lt;script&gt;&#34;? You will stop seeing' in page
    assert "onsubmit" not in page and '<script>"' not in page


# ---- Terms, Privacy, Safety -----------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/terms", "/privacy", "/safety"])
def test_static_pages_show_the_draft_notice_first(client, url):
    page = html(client.get(url))
    main = page.split('<main', 1)[1]
    assert DRAFT in main and 'id="draft-notice"' in main and "alert-warning" in main
    assert main.index("<h1") < main.index(DRAFT) < main.index("<h2")
    assert 'class="wn-prose"' in main and "card" not in main.split("</main>")[0]


def test_privacy_mentions_car_details_live_position_and_permission(client):
    page = html(client.get("/privacy"))
    assert "car details" in page.lower() and "model, colour and plate number" in page
    assert "only to the passenger whose request on that ride is accepted" in page
    assert "live position" in page and "only while the ride is active" in page
    assert "pickup and drop-off points" in page and "asks for your permission" in page
    assert "We do not track your live location." not in page  # no longer true with Ride now
    assert 'class="wn-toc"' in page  # long enough for a contents list


def test_safety_page_keeps_its_content_in_short_sections(client):
    page = html(client.get("/safety"))
    for text in ("public place", "someone you trust", "Trust your instincts", "emergency services", "Block", "Report"):
        assert text in page
    assert page.count("<h2>") >= 5


# ---- Matching Results -----------------------------------------------------------------------------------

def summary(chart_keys=()):
    metric = lambda m: {"mean": m, "ci_low": m - 0.05, "ci_high": m + 0.05, "n": 10}  # noqa: E731
    methods = {name: {"label": label, "metrics": {k: metric(base) for k in ("ndcg@5", "mrr", "precision@3")}}
               for name, label, base in (("engine", "Wnesny engine", 0.81), ("baseline", "Baseline", 0.72),
                                         ("random", "Random", 0.43))}
    return {"methods": methods, "tests": [{"significant": True, "interpretation": "Engine beats baseline."}],
            "dataset": {"users": 80, "rides": 60, "scenarios": 40, "scenarios_evaluated": 40}, "seed": 4242,
            "weights_default": {"interests": 0.45}, "charts": {k: f"{k}.png" for k in chart_keys}}


def test_matching_page_note_summary_table_and_chart_alt_text(app, client_for, tmp_path):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary(["method_comparison", "missing_data"])), encoding="utf-8")
    app.config["EVALUATION_SUMMARY_PATH"] = str(path)
    static = tmp_path / "static"
    (static / "evaluation").mkdir(parents=True)
    for name in ("method_comparison.png", "missing_data.png"):
        (static / "evaluation" / name).write_bytes(b"\x89PNG")
    original = app.static_folder
    app.static_folder = str(static)
    try:
        page = html(client_for(make_user()).get("/matching-demo"))
    finally:
        app.static_folder = original

    assert ("Results come from synthetic data. They support the design but do not replace testing with real users. "
            "The match score is a recommendation score, not a safety or trust rating.") in page
    assert "On NDCG@5, the engine scored 0.810 (95% confidence interval 0.760\n      to 0.860)" in page \
        or "On NDCG@5, the engine scored 0.810 (95% confidence interval 0.760" in page
    assert "<caption>Mean of each metric with its 95% bootstrap confidence interval in brackets.</caption>" in page
    assert page.index('id="summary"') < page.index('id="key-numbers"') < page.index('id="charts"') < page.index('id="weights"')
    alts = re.findall(r'<img src="[^"]+" alt="([^"]*)"', page)
    assert len(alts) == 2 and all(len(a) > 40 for a in alts)
    assert "Bar chart of NDCG@5, MRR and precision@3" in alts[0]
    assert "with seed 4242 on 80 users, 60 rides, 40 scenarios" in " ".join(page.split())


def test_matching_page_friendly_message_and_try_form_labels(app, client_for, tmp_path):
    app.config["EVALUATION_SUMMARY_PATH"] = str(tmp_path / "missing.json")
    db.session.add_all(Interest(name=n) for n in ("Music", "Travel"))
    db.session.commit()
    page = html(client_for(make_user()).get("/matching-demo"))
    assert "No results to show yet" in page and "evaluation.run_evaluation" in page
    assert ">Score this pair</button>" in page
    assert_every_input_has_a_label(page)


def test_matching_page_still_needs_login(client):
    assert client.get("/matching-demo").status_code == 302


# ---- The whole app ----------------------------------------------------------------------------------------

def test_no_emoji_arrows_middle_dots_or_sign_up_in_any_template():
    for path in TEMPLATES.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not EMOJI.search(text), path.name
        assert not re.search(r"sign[ -]?up", text, re.I), path.name
        body = re.sub(r"{% block title %}.*?{% endblock %}", "", text)
        assert "·" not in body, path.name


def test_every_icon_used_in_any_template_exists_in_the_sprite():
    sprite = (ROOT / "app" / "static" / "icons" / "tabler-sprite.svg").read_text(encoding="utf-8")
    symbols = set(re.findall(r'<symbol[^>]*id="([^"]+)"', sprite))
    for path in TEMPLATES.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        used = set(re.findall(r"""(?:icon\(|glyph=)\s*['"]([a-z0-9-]+)['"]""", text))
        used |= set(re.findall(r"""\(\s*'([a-z0-9-]+)',\s*'[A-Z][A-Za-z ]+'\)""", text))   # TYPE_ICON
        used |= set(re.findall(r"""\('[A-Z][A-Za-z ]+',\s*'([a-z0-9-]+)'\)""", text))      # STATUS
        assert used <= symbols, (path.name, used - symbols)


def test_no_template_uses_the_old_bootstrap_look():
    old = re.compile(r'class="[^"]*(?<![\w-])(card|card-body|card-header|shadow-sm|shadow|list-group-item-action|badge|'
                     r'text-bg-[a-z]+|bg-primary|bg-body-tertiary|text-white-50|table-primary|rounded-pill|'
                     r'text-body-tertiary|display-6)(?![\w-])')
    for path in TEMPLATES.rglob("*.html"):
        assert not old.search(path.read_text(encoding="utf-8")), path.name


def test_no_template_has_inline_onsubmit_confirm():
    for path in TEMPLATES.rglob("*.html"):
        assert "onsubmit" not in path.read_text(encoding="utf-8"), path.name


def test_no_javascript_file_assigns_inner_html():
    for path in JS.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text), path.name
        assert "insertAdjacentHTML" not in text and "document.write" not in text, path.name
