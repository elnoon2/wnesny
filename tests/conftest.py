import secrets

import pytest
from flask import g, request_started

from app import create_app
from app.csrf import SESSION_KEY
from app.extensions import db
from app.services import auth_service

PASSWORD = "correct-horse-1"


def _forget_cached_login_user(sender, **extra):
    # The fixture keeps one app context open for the whole test, so `g` survives between requests.
    # Flask-Login caches the user in g._login_user; clear it so every request loads its own user
    # from its own session cookie, exactly like production (one app context per request).
    g.pop("_login_user", None)


@pytest.fixture
def app():
    app = create_app("testing")
    request_started.connect(_forget_cached_login_user, app)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def get_csrf_token(client) -> str:
    """Put a CSRF token in the test client's session (as a page render would) and return it."""
    with client.session_transaction() as session:
        return session.setdefault(SESSION_KEY, secrets.token_urlsafe(32))


@pytest.fixture
def csrf_post(client):
    """client.post() that includes a valid CSRF token, like a real form submission."""

    def post(url, data=None, **kwargs):
        data = dict(data or {})
        data["csrf_token"] = get_csrf_token(client)
        return client.post(url, data=data, **kwargs)

    return post


@pytest.fixture
def user(app):
    return auth_service.register_user("Sara Ali", "sara@example.com", PASSWORD, "talkative", accepted_terms=True, gender="female")


@pytest.fixture
def logged_in_client(client, csrf_post, user):
    response = csrf_post("/login", {"email": user.email, "password": PASSWORD})
    assert response.status_code == 302
    return client


@pytest.fixture
def client_for(app):
    """client_for(user) -> a separate test client logged in as that user, with a CSRF token in its session.

    The token is available as client.csrf_token, for forms ("csrf_token") or the X-CSRFToken header.
    """

    def make(user):
        test_client = app.test_client()
        with test_client.session_transaction() as session:
            session["_user_id"] = str(user.id)
            session["_fresh"] = True
            test_client.csrf_token = session.setdefault(SESSION_KEY, secrets.token_urlsafe(32))
        return test_client

    return make


@pytest.fixture(autouse=True)
def no_network_and_fresh_geo_cache(monkeypatch):
    """Tests must never hit the internet: any real network call fails loudly.

    Tests that exercise the HTTP layer replace geo_service.urlopen themselves. The rate limiter's sleep is
    made a no-op so the suite never actually waits; rate-limit tests patch it to record calls.
    """
    from app.services import geo_service

    def refuse(*args, **kwargs):
        raise RuntimeError("Tests must not use the network: mock geo_service.urlopen or the geo function.")

    monkeypatch.setattr(geo_service, "urlopen", refuse)
    monkeypatch.setattr(geo_service, "_sleep", lambda seconds: None)
    geo_service.clear_cache()
    yield
    geo_service.clear_cache()


class FakeHTTPResponse:
    def __init__(self, payload):
        self._body = payload if isinstance(payload, bytes) else __import__("json").dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_urlopen(monkeypatch):
    """fake_urlopen(responder) -> list of captured urllib Requests.

    responder(url) returns the JSON payload (or bytes), or raises to simulate a network error.
    """
    from app.services import geo_service

    def install(responder):
        calls = []

        def urlopen(request, timeout=None):
            calls.append({"request": request, "timeout": timeout})
            return FakeHTTPResponse(responder(request.full_url))

        monkeypatch.setattr(geo_service, "urlopen", urlopen)
        return calls

    return install
