"""Page sweep: with the full demo data loaded, every GET page and API answers without a server error, for a
visitor and for every demo account (riders, drivers, the instant driver, the admin). Each URL id is filled with
every existing row, so pages are opened by their owners AND by people who must be refused.

A refusal (302, 400, 403, 404, 429) is fine here; test_authorization.py checks who may see what."""

from datetime import datetime

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import FareQuote, Payment, Ride, RideRequest, User
from app.models.base import set_clock
from app.services import demo_seed

NOW = datetime(2026, 11, 22, 9, 0)
SKIP_ENDPOINTS = {"static"}
# Fixed query strings for pages that read them (search filters, demo inputs, empty or bad values).
EXTRA_URLS = [
    "/rides?origin=Dokki&destination=Smart+Village",
    "/rides?pickup_lat=30.0382&pickup_lng=31.2114&dropoff_lat=30.0444&dropoff_lng=31.2357&preferred_time=08:00",
    "/rides?pickup_lat=abc&pickup_lng=&preferred_time=99:99&date=not-a-date",
    "/zones/shortest-path?from=1&to=5",
    "/zones/shortest-path?from=abc&to=-1",
    "/api/geocode", "/api/reverse", "/api/reverse?lat=abc&lng=1",
    "/login?next=//evil.example", "/rides/999999", "/users/999999", "/payments/999999",
]


@pytest.fixture
def demo_world(app, monkeypatch):
    set_clock(lambda: NOW)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no network")))
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output
    yield
    set_clock(None)


def _ids(model) -> list[int]:
    return list(db.session.scalars(select(model.id)))


def all_get_urls(app) -> list[str]:
    values = {"ride_id": _ids(Ride), "request_id": _ids(RideRequest), "payment_id": _ids(Payment),
              "user_id": _ids(User), "quote_id": _ids(FareQuote) or [1]}
    urls = []
    for rule in app.url_map.iter_rules():
        if rule.endpoint in SKIP_ENDPOINTS or "GET" not in rule.methods:
            continue
        args = list(rule.arguments)
        if not args:
            urls.append(rule.rule)
            continue
        assert len(args) == 1 and args[0] in values, f"new URL argument to cover: {rule.rule}"
        name = args[0]
        urls += [rule.rule.replace(f"<int:{name}>", str(v)) for v in values[name]]
    return urls + EXTRA_URLS


def _accounts() -> list[str | None]:
    return [None] + [key for key, *_ in demo_seed.PEOPLE] + [demo_seed.ADMIN_KEY]


@pytest.mark.parametrize("account", _accounts(), ids=lambda a: a or "visitor")
def test_every_page_answers_without_a_server_error(app, client, client_for, demo_world, account):
    if account is None:
        browser = client
    else:
        user = db.session.scalar(select(User).where(User.email == demo_seed.demo_email(account)))
        browser = client_for(user)
    failures = []
    for url in all_get_urls(app):
        response = browser.get(url)
        if response.status_code >= 500 or response.status_code not in (200, 302, 400, 403, 404, 405, 429):
            failures.append(f"{response.status_code} {url}")
    assert not failures, f"{account or 'visitor'}: " + ", ".join(failures)


def test_the_sweep_covers_every_get_route(app, demo_world):
    covered = {u.split("?")[0] for u in all_get_urls(app)}
    assert len(covered) > 60
