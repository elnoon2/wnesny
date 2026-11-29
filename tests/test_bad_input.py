"""Bad input: every POST form and API, sent by real demo users (a driver, a passenger, the instant driver, the admin)
with empty, wrong-type, out-of-range, huge and hostile values, answers with a normal refusal and never a server
error (5xx). Ids in the URL are filled with real rows (owned and not owned) and with ids that do not exist."""

from datetime import datetime

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import Notification, Payment, Report, Ride, RideRequest, User
from app.models.base import set_clock
from app.services import demo_seed

NOW = datetime(2026, 11, 22, 9, 0)
FIELDS = (
    "name", "email", "password", "bio", "conversation_preference", "gender", "same_gender_only", "accept_terms",
    "education_level", "institution", "field_of_study", "academic_year", "graduation_year", "education_visibility",
    "vehicle_model", "vehicle_color", "vehicle_plate", "interest_ids",
    "origin", "destination", "departure_time", "date", "time", "notes", "conversation_style", "preferred_field",
    "origin_lat", "origin_lng", "destination_lat", "destination_lng", "preferred_interest_ids",
    "pickup_text", "pickup_lat", "pickup_lng", "dropoff_text", "dropoff_lat", "dropoff_lng", "quote_id", "ride_id",
    "mode", "body", "rating", "comment", "method", "card_number", "expiry", "cvc", "card_name", "pin",
    "lat", "lng", "heading", "speed", "accuracy", "dest_text", "dest_lat", "dest_lng", "current_lat", "current_lng",
    "origin_text", "status", "admin_note", "reason", "details", "answer_1", "answer_2", "suggestion_ids", "next",
)
HUGE = "x" * 20000
VALUES = {
    "empty": "",
    "text": "abc",
    "negative": "-1",
    "not_a_number": "NaN",
    "overflow": "1e309",
    "huge": HUGE,
    "hostile": "‮<script>alert(1)</script>' OR 1=1 --\x00",
}
BAD_IDS = [0, 2147483648]


@pytest.fixture
def demo_world(app, monkeypatch):
    set_clock(lambda: NOW)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no network")))
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output
    yield
    set_clock(None)


def _sample(model, n=3) -> list[int]:
    return list(db.session.scalars(select(model.id).order_by(model.id).limit(n))) + BAD_IDS


def post_urls(app) -> list[str]:
    values = {"ride_id": _sample(Ride), "request_id": _sample(RideRequest), "payment_id": _sample(Payment),
              "user_id": _sample(User), "notification_id": _sample(Notification), "report_id": _sample(Report)}
    urls = []
    for rule in app.url_map.iter_rules():
        if "POST" not in rule.methods or rule.endpoint in ("auth.logout",):
            continue
        args = list(rule.arguments)
        if not args:
            urls.append(rule.rule)
            continue
        assert len(args) == 1 and args[0] in values, f"new URL argument to cover: {rule.rule}"
        urls += [rule.rule.replace(f"<int:{args[0]}>", str(v)) for v in values[args[0]]]
    return urls


@pytest.mark.parametrize("account", ["karim", "mariam", "omar", demo_seed.ADMIN_KEY])
def test_no_post_answers_with_a_server_error(app, client_for, demo_world, account):
    user = db.session.scalar(select(User).where(User.email == demo_seed.demo_email(account)))
    browser = client_for(user)
    failures = []
    for url in post_urls(app):
        for label, value in VALUES.items():
            data = {field: value for field in FIELDS}
            if url.startswith("/api/"):
                response = browser.post(url, json=data, headers={"X-CSRFToken": browser.csrf_token})
            else:
                response = browser.post(url, data={**data, "csrf_token": browser.csrf_token})
            if response.status_code >= 500:
                failures.append(f"{response.status_code} {url} [{label}]")
        # An empty body and a body that is not JSON at all.
        for response in (browser.post(url, data={"csrf_token": browser.csrf_token}),
                         browser.post(url, data="{not json", content_type="application/json",
                                      headers={"X-CSRFToken": browser.csrf_token})):
            if response.status_code >= 500:
                failures.append(f"{response.status_code} {url} [empty/broken body]")
        db.session.rollback()
    assert not failures, f"{account}: " + ", ".join(failures[:40])


def test_hostile_text_is_escaped_when_shown_back(app, client, csrf_post):
    response = csrf_post("/register", {"name": "<script>alert(1)</script>", "email": "bad", "password": "x",
                                       "conversation_preference": "quiet", "gender": "female"})
    page = response.get_data(as_text=True)
    assert response.status_code == 400
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
