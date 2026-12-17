import re

import pytest

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest
from app.services import profile_service
from app.services.interest_service import DEFAULT_INTERESTS, seed_interests


@pytest.fixture
def interests(app):
    seed_interests()
    return db.session.query(Interest).order_by(Interest.id).all()


def profile_form(**overrides):
    data = {
        "name": "Sara Ali",
        "bio": "Engineering student who loves podcasts.",
        "conversation_preference": "quiet",
        "education_level": "bachelor",
        "institution": "Badya University",
        "field_of_study": "Computer Science",
        "academic_year": "3",
        "graduation_year": "2028",
        "education_visibility": "matches",
    }
    data.update(overrides)
    return data


# Access


def test_profile_redirects_to_login_when_logged_out(client):
    response = client.get("/profile")

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?next=")


def test_profile_page_renders_with_interest_checkboxes(logged_in_client, interests):
    html = logged_in_client.get("/profile").get_data(as_text=True)

    assert 'name="interest_ids"' in html
    assert interests[0].name in html


# update_profile (service)


def test_update_profile_saves_education_fields_and_interests(app, user, interests):
    chosen = [interests[0].id, interests[3].id]

    profile_service.update_profile(user, profile_form(), [str(i) for i in chosen])

    db.session.expire_all()
    assert user.bio == "Engineering student who loves podcasts."
    assert user.conversation_preference == "quiet"
    assert user.education_level == "bachelor"
    assert user.institution == "Badya University"
    assert user.field_of_study == "Computer Science"
    assert user.academic_year == 3
    assert user.graduation_year == 2028
    assert user.education_visibility == "matches"
    assert sorted(i.id for i in user.interests) == sorted(chosen)


def test_update_profile_replaces_interests(app, user, interests):
    profile_service.update_profile(user, profile_form(), [interests[0].id, interests[1].id])
    profile_service.update_profile(user, profile_form(), [interests[2].id])

    assert [i.id for i in user.interests] == [interests[2].id]


def test_update_profile_allows_clearing_education_and_interests(app, user, interests):
    profile_service.update_profile(user, profile_form(), [interests[0].id])
    profile_service.update_profile(
        user,
        profile_form(education_level="", institution="", field_of_study="", academic_year="", graduation_year="", bio=""),
        [],
    )

    assert user.education_level is None
    assert user.institution is None
    assert user.academic_year is None
    assert user.graduation_year is None
    assert user.bio is None
    assert user.interests == []


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": "  "}, "Name is required"),
        ({"conversation_preference": "loud"}, "valid conversation preference"),
        ({"education_visibility": "everyone"}, "visibility option"),
        ({"education_level": "wizard"}, "valid education level"),
        ({"academic_year": "0"}, "Academic year"),
        ({"academic_year": "three"}, "Academic year"),
        ({"graduation_year": "1800"}, "Expected graduation year"),
        ({"bio": "x" * 501}, "Bio must be at most"),
    ],
)
def test_update_profile_rejects_invalid_values_and_changes_nothing(app, user, interests, overrides, message):
    with pytest.raises(BusinessRuleError, match=message):
        profile_service.update_profile(user, profile_form(**overrides), [interests[0].id])

    db.session.expire_all()
    assert user.name == "Sara Ali"
    assert user.conversation_preference == "talkative"
    assert user.education_level is None
    assert user.interests == []


@pytest.mark.parametrize("bad_ids", [["999999"], ["abc"]])
def test_update_profile_rejects_unknown_interest(app, user, interests, bad_ids):
    with pytest.raises(BusinessRuleError, match="selected interests is invalid"):
        profile_service.update_profile(user, profile_form(), [interests[0].id, *bad_ids])

    db.session.expire_all()
    assert user.interests == []


# Route


def test_profile_post_saves_and_redirects(logged_in_client, csrf_post, user, interests):
    data = profile_form()
    data["interest_ids"] = [str(interests[0].id), str(interests[5].id)]

    response = csrf_post("/profile", data)

    assert response.status_code == 302
    assert response.headers["Location"] == "/rides"   # saving sends the person to Find a ride
    db.session.expire_all()
    assert user.institution == "Badya University"
    assert {i.id for i in user.interests} == {interests[0].id, interests[5].id}
    assert "Your profile has been saved." in logged_in_client.get("/profile").get_data(as_text=True)


def test_profile_post_with_invalid_data_flashes_error_and_keeps_input(logged_in_client, csrf_post, user, interests):
    data = profile_form(academic_year="99", institution="Kept Institution")
    data["interest_ids"] = [str(interests[2].id)]

    response = csrf_post("/profile", data)

    html = response.get_data(as_text=True)
    assert response.status_code == 400
    assert "Academic year" in html
    assert 'value="Kept Institution"' in html
    assert re.search(rf'<input[^>]*value="{interests[2].id}"[^>]*\bchecked\b', html)
    assert not re.search(rf'<input[^>]*value="{interests[0].id}"[^>]*\bchecked\b', html)
    db.session.expire_all()
    assert user.institution is None


def test_profile_post_without_csrf_token_is_rejected(logged_in_client, user, interests):
    response = logged_in_client.post("/profile", data=profile_form(institution="Should Not Save"))

    assert response.status_code == 400
    db.session.expire_all()
    assert user.institution is None


# seed-interests


def test_seed_interests_is_idempotent(app):
    assert seed_interests() == len(DEFAULT_INTERESTS)
    assert seed_interests() == 0
    assert db.session.query(Interest).count() == len(DEFAULT_INTERESTS)


def test_seed_interests_cli_command_can_run_twice(app):
    runner = app.test_cli_runner()

    first = runner.invoke(args=["seed-interests"])
    second = runner.invoke(args=["seed-interests"])

    assert first.exit_code == 0 and f"Added {len(DEFAULT_INTERESTS)}" in first.output
    assert second.exit_code == 0 and "Added 0" in second.output
    assert db.session.query(Interest).count() == len(DEFAULT_INTERESTS)
