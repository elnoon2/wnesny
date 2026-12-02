"""Paths the rest of the suite did not reach (found with a line-coverage run): the multi-stop and table routing calls,
the map cache limit, the onboarding review edge cases, JSON answers of the payment routes, the evaluation file
loaders and a few safety and onboarding limits."""

import json
from datetime import datetime

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Payment, User
from app.models.base import set_clock
from app.services import demo_seed, evaluation_view, geo_service, onboarding_service, safety_service
from tests.factories import make_user

A, B, C = (30.03823, 31.21136), (30.04439, 31.23575), (30.0618, 31.246)


# ---- geo_service.get_route_via (driver detour) -------------------------------------------------------------------

def via_answer(legs=((1200.4, 180.2), (2300.6, 300.4)), code="Ok"):
    return {"code": code, "routes": [{"distance": sum(d for d, _ in legs), "duration": sum(t for _, t in legs),
                                      "legs": [{"distance": d, "duration": t} for d, t in legs]}]}


def test_route_via_returns_totals_and_one_leg_per_hop(app, fake_urlopen):
    calls = fake_urlopen(lambda url: via_answer())
    result = geo_service.get_route_via([A, B, C])
    assert result == {"distance_m": 3501, "duration_s": 481,
                      "legs": [{"distance_m": 1200, "duration_s": 180}, {"distance_m": 2301, "duration_s": 300}]}
    url = calls[0]["request"].full_url
    assert "/route/v1/driving/31.21136,30.03823;31.23575,30.04439;31.246,30.0618" in url
    assert geo_service.get_route_via([A, B, C]) == result and len(calls) == 1  # cached


@pytest.mark.parametrize("answer", [
    via_answer(code="NoRoute"),
    via_answer(legs=((1200, 180),)),                      # one leg for three stops
    {"code": "Ok", "routes": []},
    {"code": "Ok", "routes": [{"distance": "NaN", "duration": 1, "legs": []}]},
    ["not", "an", "object"],
])
def test_route_via_turns_a_bad_answer_into_the_unavailable_message(app, fake_urlopen, answer):
    fake_urlopen(lambda url: answer)
    with pytest.raises(BusinessRuleError, match="unavailable|not available|try again"):
        geo_service.get_route_via([A, B, C])


@pytest.mark.parametrize("points,message", [
    ([A], "between 2 and 10 stops"),
    ([A] * 11, "between 2 and 10 stops"),
    ([A, (None, 31.2)], "both"),
    ([A, (95, 31.2)], "latitude"),
])
def test_route_via_validates_the_stops_before_any_request(app, fake_urlopen, points, message):
    calls = fake_urlopen(lambda url: via_answer())
    with pytest.raises(BusinessRuleError, match=message):
        geo_service.get_route_via(points)
    assert calls == []


# ---- geo_service.get_route_table (datasets and zone graph) -------------------------------------------------------

def table_answer(n, code="Ok", hole=False):
    distances = [[0 if i == j else 1000.4 * (i + j) for j in range(n)] for i in range(n)]
    durations = [[0 if i == j else 100.6 * (i + j) for j in range(n)] for i in range(n)]
    if hole:
        distances[0][1] = durations[0][1] = None
    return {"code": code, "distances": distances, "durations": durations}


def test_route_table_returns_every_pair_and_keeps_missing_pairs_as_none(app, fake_urlopen):
    calls = fake_urlopen(lambda url: table_answer(3, hole=True))
    result = geo_service.get_route_table([A, B, C])
    assert result["distance_m"][0][1] is None and result["duration_s"][0][1] is None
    assert result["distance_m"][1][2] == 3001 and result["duration_s"][2][1] == 302
    assert "annotations=distance%2Cduration" in calls[0]["request"].full_url
    geo_service.get_route_table([A, B, C])
    assert len(calls) == 1  # cached


@pytest.mark.parametrize("answer", [table_answer(3, code="InvalidQuery"), table_answer(2), {"code": "Ok"},
                                    {"code": "Ok", "distances": [[0, "x", 1]] * 3, "durations": [[0, 1, 1]] * 3}])
def test_route_table_rejects_a_wrong_answer(app, fake_urlopen, answer):
    fake_urlopen(lambda url: answer)
    with pytest.raises(BusinessRuleError):
        geo_service.get_route_table([A, B, C])


def test_route_table_validates_point_count_and_values(app, fake_urlopen):
    calls = fake_urlopen(lambda url: table_answer(2))
    with pytest.raises(BusinessRuleError, match="between 2 and"):
        geo_service.get_route_table([A])
    with pytest.raises(BusinessRuleError, match="between 2 and"):
        geo_service.get_route_table([A] * (geo_service.TABLE_MAX_POINTS + 1))
    with pytest.raises(BusinessRuleError, match="both"):
        geo_service.get_route_table([A, (30.0, None)])
    assert calls == []


def test_the_map_cache_never_grows_past_its_limit(app, monkeypatch):
    monkeypatch.setattr(geo_service, "CACHE_MAX_ENTRIES", 3)
    for i in range(5):
        geo_service._cache_set(("k", i), i)
    assert len(geo_service._cache) == 3
    assert geo_service._cache_get(("k", 0)) is None and geo_service._cache_get(("k", 4)) == 4


# ---- Onboarding (questionnaire and suggestions) -----------------------------------------------------------------

def test_answers_with_no_clear_interest_say_so_and_go_to_the_review(app, client_for):
    user = make_user()
    db.session.commit()
    c = client_for(user)
    response = c.post("/welcome/interests", data={"long_talk_text": "zzzz qqqq", "csrf_token": c.csrf_token},
                      follow_redirects=True)
    assert "We didn't find clear interests in your answers" in response.get_data(as_text=True)


def test_a_too_long_answer_is_refused_and_kept_in_the_form(app, client_for):
    user = make_user()
    db.session.commit()
    c = client_for(user)
    long = "football " * 40
    response = c.post("/welcome/interests", data={"long_talk_text": long, "csrf_token": c.csrf_token})
    assert response.status_code == 400
    assert f"at most {onboarding_service.TEXT_MAX_LENGTH} characters" in response.get_data(as_text=True)


def test_the_review_ignores_malformed_field_names(app, client_for):
    user = make_user()
    db.session.commit()
    c = client_for(user)
    response = c.post("/profile/interests/suggestions", data={
        "decision_abc": "keep", "edit_x": "Chess", "decision_": "remove", "csrf_token": c.csrf_token})
    assert response.status_code == 302 and response.headers["Location"] == "/profile"


@pytest.mark.parametrize("form,message", [
    ({"decision_999999": "keep"}, "no longer available"),
    ({"custom_interests": ",".join(f"Hobby {i}" for i in range(onboarding_service.CUSTOM_MAX + 1))}, "at most"),
    ({"custom_interests": "x" * (onboarding_service.CUSTOM_NAME_MAX + 1)}, "at most"),
    ({"confirm_field": "yes", "field_of_study": "x" * 151, "education_visibility": "private"}, "150 characters"),
])
def test_the_review_shows_a_clear_error_and_changes_nothing(app, client_for, form, message):
    user = make_user()
    db.session.commit()
    c = client_for(user)
    response = c.post("/profile/interests/suggestions", data={**form, "csrf_token": c.csrf_token},
                      follow_redirects=True)
    assert message in response.get_data(as_text=True)
    db.session.refresh(user)
    assert user.interests == [] and user.field_of_study is None


def test_a_suggestion_needs_keep_or_remove(app):
    from app.models import Interest, InterestSuggestion
    user = make_user()
    interest = Interest(name="Chess")
    db.session.add(interest)
    db.session.flush()
    suggestion = InterestSuggestion(user_id=user.id, category="games", interest_name="Chess", confidence=0.9,
                                    model="test")
    db.session.add(suggestion)
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="Choose Keep or Remove"):
        onboarding_service.review_suggestions(user, {suggestion.id: "maybe"})


# ---- Payments: JSON answers -------------------------------------------------------------------------------------

@pytest.fixture
def demo(app, monkeypatch):
    set_clock(lambda: datetime(2026, 11, 22, 9, 0))
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no network")))
    assert app.test_cli_runner().invoke(args=["seed-demo"]).exit_code == 0
    yield lambda key: db.session.scalar(select(User).where(User.email == demo_seed.demo_email(key)))
    set_clock(None)


def test_confirming_cash_answers_in_json_and_a_second_confirm_changes_nothing(app, client_for, demo):
    from app.models import Notification
    cash = db.session.scalar(select(Payment).where(Payment.method == "cash", Payment.status == "pending"))
    c = client_for(db.session.get(User, cash.payee_id))
    headers = {"Accept": "application/json"}
    count = lambda: db.session.query(Notification).filter_by(user_id=cash.payer_id, type="payment_confirmed").count()
    first = c.post(f"/payments/{cash.id}/confirm-cash", data={"csrf_token": c.csrf_token}, headers=headers)
    assert first.status_code == 200 and first.get_json()["message"] == "Cash payment confirmed."
    after_first = count()
    again = c.post(f"/payments/{cash.id}/confirm-cash", data={"csrf_token": c.csrf_token}, headers=headers)
    assert again.status_code == 200 and count() == after_first == 1


def test_confirming_a_payment_that_is_not_cash_is_refused_in_json(app, client_for, demo):
    paid = db.session.scalar(select(Payment).where(Payment.method != "cash", Payment.status == "paid"))
    c = client_for(db.session.get(User, paid.payee_id))
    response = c.post(f"/payments/{paid.id}/confirm-cash", data={"csrf_token": c.csrf_token},
                      headers={"Accept": "application/json"})
    assert response.status_code == 400
    assert response.get_json()["error"] == "Only a pending cash payment can be confirmed."


def test_the_pay_limit_answers_json_clients_with_429(app, client_for, demo):
    app.config["PAYMENT_RATE_LIMIT_ENABLED"] = True
    c = client_for(demo("mariam"))
    limit = app.config["PAYMENT_LIMIT"][0]
    codes = [c.post("/requests/999999/pay", data={"csrf_token": c.csrf_token},
                    headers={"Accept": "application/json"}).status_code for _ in range(limit + 1)]
    assert codes[-1] == 429 and 429 not in codes[:-1]


# ---- Evaluation result files --------------------------------------------------------------------------------------

def test_evaluation_loaders_explain_missing_and_broken_files(tmp_path):
    missing = str(tmp_path / "none.json")
    assert evaluation_view.load_json(missing)[0] is None and "No results yet" in evaluation_view.load_json(missing)[1]
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert "could not be read" in evaluation_view.load_json(str(broken))[1]
    assert evaluation_view.load_summary(str(broken))[0] is None
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert "could not be read" in evaluation_view.load_json(str(wrong), required_keys=("b",))[1]
    assert evaluation_view.load_summary(str(wrong))[0] is None
    wrong.write_text(json.dumps(["list"]), encoding="utf-8")
    assert evaluation_view.load_summary(str(wrong))[0] is None
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"b": 2}), encoding="utf-8")
    assert evaluation_view.load_json(str(good), required_keys=("b",)) == ({"b": 2}, None)


# ---- Safety -------------------------------------------------------------------------------------------------------

def test_blocking_twice_or_an_unknown_user_gives_a_clear_message(app):
    me, other = make_user(), make_user(name="Other Person")
    db.session.commit()
    safety_service.block_user(me, other.id)
    with pytest.raises(BusinessRuleError, match="already blocked Other Person"):
        safety_service.block_user(me, other.id)
    for bad in ("abc", None, 999999):
        with pytest.raises(BusinessRuleError, match="User not found"):
            safety_service.block_user(me, bad)
    assert safety_service.is_blocked_between(None, me.id) is False
