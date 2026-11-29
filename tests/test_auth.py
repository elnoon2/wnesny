import pytest
from sqlalchemy import select
from werkzeug.security import check_password_hash

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import User
from app.routes.auth import is_safe_next_url
from app.services import auth_service
from tests.conftest import PASSWORD


def logged_in_user_id(client):
    with client.session_transaction() as session:
        return session.get("_user_id")


# register_user (service)


def test_register_creates_user_with_hashed_password_and_normalized_email(app):
    user = auth_service.register_user("  Omar  ", "  Omar@Example.COM ", "s3cret-pass", "quiet", accepted_terms=True, gender="female")

    assert user.id is not None
    assert user.name == "Omar"
    assert user.email == "omar@example.com"
    assert user.conversation_preference == "quiet"
    assert user.password_hash != "s3cret-pass"
    assert check_password_hash(user.password_hash, "s3cret-pass")


def test_register_rejects_duplicate_email_even_with_different_case(app, user):
    with pytest.raises(BusinessRuleError, match="already exists"):
        auth_service.register_user("Other", "  SARA@example.com", PASSWORD, "quiet", accepted_terms=True, gender="female")

    assert db.session.query(User).count() == 1


def test_register_rejects_short_password(app):
    with pytest.raises(BusinessRuleError, match="8"):
        auth_service.register_user("Omar", "omar@example.com", "1234567", "quiet", accepted_terms=True, gender="female")


def test_register_accepts_password_of_exactly_minimum_length(app):
    assert auth_service.register_user("Omar", "omar@example.com", "12345678", "quiet", accepted_terms=True, gender="female").id


@pytest.mark.parametrize("preference", ["", "loud", "Talkative", None])
def test_register_rejects_invalid_conversation_preference(app, preference):
    with pytest.raises(BusinessRuleError, match="valid conversation preference"):
        auth_service.register_user("Omar", "omar@example.com", PASSWORD, preference, accepted_terms=True, gender="female")


@pytest.mark.parametrize("email", ["", "not-an-email", "a@b", "two@@example.com", "sp ace@example.com"])
def test_register_rejects_invalid_email(app, email):
    with pytest.raises(BusinessRuleError, match="valid email address"):
        auth_service.register_user("Omar", email, PASSWORD, "quiet", accepted_terms=True, gender="female")


def test_register_rejects_blank_name(app):
    with pytest.raises(BusinessRuleError, match="Name is required"):
        auth_service.register_user("   ", "omar@example.com", PASSWORD, "quiet", accepted_terms=True, gender="female")


# authenticate (service)


def test_authenticate_with_correct_password_returns_user(app, user):
    assert auth_service.authenticate(" SARA@example.com ", PASSWORD) == user


@pytest.mark.parametrize(
    ("email", "password"),
    [("sara@example.com", "wrong-password"), ("nobody@example.com", PASSWORD), ("sara@example.com", "")],
)
def test_authenticate_fails_with_same_message_for_wrong_password_or_unknown_email(app, user, email, password):
    with pytest.raises(BusinessRuleError, match="Incorrect email or password"):
        auth_service.authenticate(email, password)


# Routes


def test_register_page_renders(client):
    response = client.get("/register")

    assert response.status_code == 200
    assert 'name="csrf_token"' in response.get_data(as_text=True)


def test_register_route_creates_user_logs_in_and_goes_to_profile(client, csrf_post):
    response = csrf_post("/register", {
        "name": "Omar", "email": "omar@example.com", "password": PASSWORD, "conversation_preference": "depends", "accept_terms": "yes", "gender": "male",
    })

    assert response.status_code == 302
    # The optional interest questionnaire comes first (it can be skipped), then the profile.
    assert response.headers["Location"] == "/welcome/interests"
    user = db.session.scalar(select(User).where(User.email == "omar@example.com"))
    assert logged_in_user_id(client) == str(user.id)


def test_register_route_flashes_error_and_keeps_input_on_duplicate_email(client, csrf_post, user):
    response = csrf_post("/register", {
        "name": "Other", "email": "sara@example.com", "password": PASSWORD, "conversation_preference": "quiet", "accept_terms": "yes", "gender": "male",
    })

    html = response.get_data(as_text=True)
    assert response.status_code == 400
    assert "An account with this email already exists." in html
    assert "alert-danger" in html
    assert 'value="Other"' in html
    assert PASSWORD not in html
    assert logged_in_user_id(client) is None


def test_login_route_with_correct_password_logs_in_and_redirects_to_dashboard(client, csrf_post, user):
    response = csrf_post("/login", {"email": "sara@example.com", "password": PASSWORD})

    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
    assert logged_in_user_id(client) == str(user.id)
    assert "Sara Ali" in client.get("/").get_data(as_text=True)


def test_login_route_with_wrong_password_fails(client, csrf_post, user):
    response = csrf_post("/login", {"email": "sara@example.com", "password": "wrong-password"})

    assert response.status_code == 401
    assert "Incorrect email or password." in response.get_data(as_text=True)
    assert logged_in_user_id(client) is None


def test_login_follows_safe_next_url(client, csrf_post, user):
    response = csrf_post("/login", {"email": user.email, "password": PASSWORD, "next": "/profile"})

    assert response.headers["Location"] == "/profile"


@pytest.mark.parametrize("next_url", ["https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)"])
def test_login_ignores_unsafe_next_url(client, csrf_post, user, next_url):
    response = csrf_post("/login", {"email": user.email, "password": PASSWORD, "next": next_url})

    assert response.headers["Location"] == "/dashboard"


@pytest.mark.parametrize(
    ("url", "safe"),
    [("/profile", True), ("/profile?tab=1", True), (None, False), ("", False), ("profile", False),
     ("//evil.example", False), ("/\\evil.example", False), ("https://evil.example/x", False)],
)
def test_is_safe_next_url(url, safe):
    assert is_safe_next_url(url) is safe


def test_logout_logs_out(logged_in_client, csrf_post):
    response = csrf_post("/logout")

    assert response.status_code == 302
    assert logged_in_user_id(logged_in_client) is None
    assert logged_in_client.get("/profile").status_code == 302


def test_logout_requires_post(logged_in_client):
    assert logged_in_client.get("/logout").status_code == 405


def test_navbar_shows_login_and_register_when_logged_out(client):
    html = client.get("/").get_data(as_text=True)

    assert "Log in" in html
    assert "Create an account" in html and "Sign up" not in html
    assert "Log out" not in html


def test_navbar_shows_name_profile_and_logout_when_logged_in(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)

    assert "Sara Ali" in html
    assert "Profile" in html
    assert "Log out" in html
    assert "Create an account" not in html


# CSRF


@pytest.mark.parametrize("token", [None, "", "forged-token"])
def test_post_without_valid_csrf_token_is_rejected(client, user, token):
    client.get("/login")  # the session now has a real token
    data = {"email": user.email, "password": PASSWORD}
    if token is not None:
        data["csrf_token"] = token

    response = client.post("/login", data=data)

    assert response.status_code == 400
    assert "This form has expired or is invalid" in response.get_data(as_text=True)
    assert logged_in_user_id(client) is None


def test_post_with_csrf_header_is_accepted(client, user):
    from tests.conftest import get_csrf_token

    token = get_csrf_token(client)
    response = client.post("/login", data={"email": user.email, "password": PASSWORD}, headers={"X-CSRFToken": token})

    assert response.status_code == 302


def test_csrf_rejection_applies_to_logout_too(logged_in_client, user):
    response = logged_in_client.post("/logout")

    assert response.status_code == 400
    assert logged_in_user_id(logged_in_client) == str(user.id)
