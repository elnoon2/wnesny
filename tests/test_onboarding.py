"""The optional Egyptian Arabic questionnaire, interest suggestions and their review."""

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import InterestSuggestion, User
from app.services import interest_ai, onboarding_service, ride_service
from app.services.ai_matching import SearchQuery as MatchQuery
from tests.factories import make_ride, make_user

ANSWERS = {
    "free_day_choice": "outdoors",
    "long_talk_text": "ممكن اتكلم ساعات عن الكورة وماتشات الأهلي",
    "last_activity_text": "مبحبش الطبخ خالص بس جربت التصوير بالموبايل",
    "video_choice": "tech",
    "ride_chat_choice": "quiet",
}


# ---- The suggestion model (pure) ----------------------------------------------------------------------------


def test_normalisation_handles_arabic_letter_forms():
    assert interest_ai.normalize("الكُرَة أحمد إسلام ى") == "الكره احمد اسلام ي"


def test_negation_is_respected_and_snippets_quote_the_answer():
    found = {s.category: s for s in interest_ai.LocalSuggester().suggest(
        [{"question_key": "x", "text": "مبحبش الطبخ خالص بس بحب الرسم"}], 0.55)}
    assert "cooking" not in found and "arts" in found
    assert "الرسم" in found["arts"].snippet
    baseline = {s.category for s in interest_ai.KeywordBaseline().suggest(
        [{"question_key": "x", "text": "مبحبش الطبخ خالص"}], 0.55)}
    assert "cooking" in baseline  # the simple baseline has no negation handling


def test_the_model_abstains_on_weak_evidence():
    assert interest_ai.LocalSuggester().suggest([{"question_key": "x", "text": "مش عارف والله"}], 0.55) == []


def test_franco_and_english_answers_work():
    cats = {s.category for s in interest_ai.LocalSuggester().suggest(
        [{"question_key": "x", "text": "I love coding in python and playing fifa"}], 0.55)}
    assert {"technology", "gaming"} <= cats


def test_missing_optional_model_falls_back_to_local():
    model = interest_ai.get_suggester("embedding", "no-such-model-that-is-not-installed")
    assert isinstance(model, interest_ai.LocalSuggester)


# ---- The flow -------------------------------------------------------------------------------------------------


def test_registration_offers_the_questionnaire_in_english(app, client, csrf_post):
    response = csrf_post("/register", {"name": "Omar", "email": "o@example.com", "password": "correct-horse-1",
                                       "conversation_preference": "depends", "accept_terms": "yes", "gender": "female"})
    assert response.headers["Location"] == "/welcome/interests"
    page = client.get("/welcome/interests").get_data(as_text=True)
    # The whole app is English (left to right); answers may still be typed in Arabic.
    assert 'dir="rtl"' not in page and "If you had a whole free day, how would you spend it?" in page
    assert page.count("<fieldset") >= 5


def test_existing_accounts_find_it_from_the_profile(app, client_for):
    page = client_for(make_user()).get("/profile").get_data(as_text=True)
    assert 'href="/welcome/interests"' in page


def test_submitting_suggests_and_sets_the_explicit_chat_choice(app):
    user = make_user(conversation_preference="talkative")
    created = onboarding_service.submit_answers(user, ANSWERS)
    names = {s.interest_name for s in created}
    assert {"Sports", "Technology", "Photography"} <= names and "Cooking" not in names
    assert user.conversation_preference == "quiet" and user.onboarding_status == "completed"
    assert user.interests == []  # nothing is added before the user confirms
    assert all(s.snippet for s in created)


def test_only_confirmed_interests_are_used_for_matching(app):
    user = make_user()
    driver = make_user()
    created = onboarding_service.submit_answers(user, ANSWERS)
    sports = next(s for s in created if s.interest_name == "Sports")
    tech = next(s for s in created if s.interest_name == "Technology")
    onboarding_service.review_suggestions(user, {sports.id: "accept"})
    driver.interests = list(user.interests)
    make_ride(driver)
    db.session.commit()
    [result] = ride_service.find_matching_rides(user, MatchQuery())
    assert result["shared_interests"] == ["Sports"]
    assert db.session.get(InterestSuggestion, tech.id).status == "suggested"  # undecided: not used


def test_accept_edit_remove_and_custom(app):
    user = make_user()
    created = {s.interest_name: s for s in onboarding_service.submit_answers(user, ANSWERS)}
    added = onboarding_service.review_suggestions(
        user, {created["Sports"].id: "accept", created["Technology"].id: "accept", created["Photography"].id: "remove"},
        edits={created["Technology"].id: "Robotics"}, custom_names=["Chess", " "])
    assert sorted(i.name for i in added) == ["Chess", "Robotics", "Sports"]
    assert {i.name for i in user.interests} == {"Chess", "Robotics", "Sports"}
    assert db.session.get(InterestSuggestion, created["Photography"].id).status == "removed"
    # Removed ones are not suggested again.
    again = onboarding_service.submit_answers(user, ANSWERS)
    assert "Photography" not in {s.interest_name for s in again}


def test_validation_and_skip(app):
    user = make_user()
    with pytest.raises(BusinessRuleError, match="at least one"):
        onboarding_service.submit_answers(user, {})
    with pytest.raises(BusinessRuleError, match="options"):
        onboarding_service.submit_answers(user, {"video_choice": "rockets"})
    with pytest.raises(BusinessRuleError, match="letters"):
        onboarding_service.review_suggestions(user, {}, custom_names=["1234"])
    onboarding_service.skip(user)
    assert user.onboarding_status == "skipped"


def test_field_of_study_confirmation(app):
    user = make_user()
    onboarding_service.confirm_field(user, "Computer Science", "matches")
    assert (user.field_of_study, user.education_visibility) == ("Computer Science", "matches")
    with pytest.raises(BusinessRuleError):
        onboarding_service.confirm_field(user, "X", "everyone")


def test_pages_end_to_end(app, client_for):
    user = make_user()
    db.session.commit()
    c = client_for(user)
    assert c.post("/welcome/interests", data={**ANSWERS, "csrf_token": c.csrf_token}).headers["Location"] \
        == "/profile/interests/suggestions"
    page = c.get("/profile/interests/suggestions").get_data(as_text=True)
    # Each suggestion quotes the user's own answer (a choice label or a few words of free text).
    assert "Suggested interests" in page and "Sports" in page and 'class="wn-snippet' in page and "التصوير" in page
    ids = db.session.scalars(select(InterestSuggestion.id).where(InterestSuggestion.user_id == user.id)).all()
    form = {f"decision_{i}": "accept" for i in ids} | {"csrf_token": c.csrf_token, "custom_interests": "Chess",
                                                       "confirm_field": "1", "field_of_study": "Law",
                                                       "education_visibility": "public"}
    assert c.post("/profile/interests/suggestions", data=form).status_code == 302
    db.session.expire_all()
    stored = db.session.get(User, user.id)
    assert "Chess" in {i.name for i in stored.interests} and stored.field_of_study == "Law"
