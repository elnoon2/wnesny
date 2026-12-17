"""Security headers, the development secret key, password length and the session lifetime."""

from datetime import timedelta

import pytest
from flask import Flask

from app.exceptions import BusinessRuleError
from app.security import INSECURE_DEFAULT_KEY, content_security_policy, load_dev_secret_key
from app.services import auth_service
from tests.conftest import PASSWORD


def test_every_response_has_the_security_headers(client):
    response = client.get("/")
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=(self)" in response.headers["Permissions-Policy"]
    policy = response.headers["Content-Security-Policy"]
    for part in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "form-action 'self'"):
        assert part in policy


def test_error_pages_have_the_headers_too(client):
    response = client.get("/no-such-page")
    assert response.status_code == 404
    assert response.headers["X-Frame-Options"] == "DENY"


def test_csp_allows_only_the_pinned_cdn_and_the_tile_server(app):
    policy = content_security_policy(app)
    assert "script-src 'self' https://cdn.jsdelivr.net" in policy
    assert "unsafe-eval" not in policy and "script-src 'self' 'unsafe-inline'" not in policy
    assert "https://tile.openstreetmap.org" in policy


def test_signed_in_pages_are_not_cached(logged_in_client):
    assert logged_in_client.get("/dashboard").headers["Cache-Control"] == "no-store"


def test_public_pages_are_not_forced_to_no_store(client):
    assert client.get("/").headers.get("Cache-Control") != "no-store"


def test_hsts_only_over_a_secure_session_cookie(app):
    app.config["SESSION_COOKIE_SECURE"] = True
    assert "max-age=" in app.test_client().get("/").headers["Strict-Transport-Security"]


def test_no_hsts_in_plain_http_development(client):
    assert "Strict-Transport-Security" not in client.get("/").headers


def test_huge_passwords_are_refused_before_hashing(app):
    with pytest.raises(BusinessRuleError, match="at most"):
        auth_service.register_user("A B", "a@example.com", "x" * 5000, "depends", accepted_terms=True)
    with pytest.raises(BusinessRuleError):
        auth_service.authenticate("a@example.com", "x" * 5000)


def test_a_normal_long_password_still_works(app):
    auth_service.register_user("A B", "a@example.com", "p" * auth_service.MAX_PASSWORD_LENGTH, "depends",
                               accepted_terms=True, gender="male")


def test_dev_key_is_random_and_kept_in_the_instance_folder(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config.update(SECRET_KEY=INSECURE_DEFAULT_KEY, CONFIG_NAME="development")
    load_dev_secret_key(app)
    key = app.config["SECRET_KEY"]
    assert key != INSECURE_DEFAULT_KEY and len(key) >= 32
    assert (tmp_path / "secret_key").read_text(encoding="utf-8") == key
    again = Flask(__name__, instance_path=str(tmp_path))
    again.config.update(SECRET_KEY=INSECURE_DEFAULT_KEY, CONFIG_NAME="development")
    load_dev_secret_key(again)
    assert again.config["SECRET_KEY"] == key   # sign-ins survive a restart


def test_a_configured_secret_key_is_left_alone(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config.update(SECRET_KEY="my-own-secret-" * 4, CONFIG_NAME="development")
    load_dev_secret_key(app)
    assert app.config["SECRET_KEY"] == "my-own-secret-" * 4
    assert not (tmp_path / "secret_key").exists()


def test_session_lifetime_is_limited(app, client, csrf_post, user):
    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(days=14)
    csrf_post("/login", {"email": user.email, "password": PASSWORD})
    with client.session_transaction() as session:
        assert session.permanent is True
