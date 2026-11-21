"""Pure scoring functions: no app, no database, no network."""

import itertools
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import matching_service as m

WEIGHTS = {"interests": 0.45, "route": 0.25, "education": 0.20, "conversation": 0.10}
CFG = m.MatchConfig(weights=dict(WEIGHTS))
BANNED = ("safe", "safety", "trust", "trustworthy", "personality")

# A straight route going east along latitude 30.0, about 9.6 km long.
ROUTE = [[30.0, 31.0], [30.0, 31.05], [30.0, 31.1]]


def person(pref="quiet", visibility="public", level=None, institution=None, field=None):
    return SimpleNamespace(conversation_preference=pref, education_visibility=visibility,
                           education_level=level, institution=institution, field_of_study=field)


def ride_for(driver, when=datetime(2030, 1, 1, 10, 0), origin="Sheikh Zayed", destination="Badya University"):
    return SimpleNamespace(departure_time=when, origin=origin, destination=destination, driver=driver)


# ---- interests ------------------------------------------------------------------------------------


def test_interests_full_partial_and_no_overlap():
    assert m.interests_score({"Music", "Travel"}, {"music", "travel"}) == 1.0  # case-insensitive
    assert m.interests_score({"Music", "Travel", "Reading"}, {"Music", "Gaming"}) == pytest.approx(1 / 4)
    assert m.interests_score({"Music"}, {"Gaming"}) == 0.0


@pytest.mark.parametrize(("a", "b"), [(set(), {"Music"}), ({"Music"}, set()), (None, {"Music"}), ([], [])])
def test_interests_none_when_either_is_empty(a, b):
    assert m.interests_score(a, b) is None


# ---- conversation ---------------------------------------------------------------------------------


def test_chat_matrix_values():
    assert m.chat_score("quiet", "quiet") == 1.0
    assert m.chat_score("talkative", "talkative") == 1.0
    assert m.chat_score("talkative", "quiet") == 0.2
    assert m.chat_score("quiet", "talkative") == 0.2


def test_chat_depends_rule():
    assert m.chat_score("depends", "quiet") == 0.7
    assert m.chat_score("talkative", "depends") == 0.7
    assert m.chat_score("depends", "depends") == 1.0  # same preference


@pytest.mark.parametrize(("a", "b"), [(None, "quiet"), ("quiet", None), ("", "quiet")])
def test_chat_none_when_missing(a, b):
    assert m.chat_score(a, b) is None


def test_chat_matrix_can_be_configured():
    assert m.chat_score("talkative", "quiet", {"same": 1.0, "talkative_quiet": 0.5, "depends": 0.6}) == 0.5


# ---- time -----------------------------------------------------------------------------------------


def test_time_score_at_zero_half_and_full_window():
    ten = datetime(2030, 1, 1, 10, 0)
    assert m.time_score(ten, ten, 120) == 1.0
    assert m.time_score(ten, ten + timedelta(minutes=60), 120) == pytest.approx(0.5)
    assert m.time_score(ten, ten - timedelta(minutes=60), 120) == pytest.approx(0.5)
    assert m.time_score(ten, ten + timedelta(minutes=120), 120) == 0.0


def test_time_score_none_without_wanted_time_or_with_date_only():
    assert m.time_score(datetime(2030, 1, 1, 10), None, 120) is None
    assert m.time_score(datetime(2030, 1, 1, 10), date(2030, 1, 1), 120) is None


# ---- spatial --------------------------------------------------------------------------------------


def test_spatial_point_on_route_scores_one():
    result = m.spatial_score(ROUTE, (30.0, 31.02), (30.0, 31.08), 3000)

    assert result.score == pytest.approx(1.0, abs=1e-6)
    assert result.pickup_m < 1 and result.dropoff_m < 1
    assert not result.wrong_direction


def test_spatial_point_near_route_scores_linearly():
    result = m.spatial_score(ROUTE, (30.01, 31.02), (30.0, 31.08), 3000)  # pickup ~1.11 km north of the route

    assert result.pickup_m == pytest.approx(1112, rel=0.01)
    assert result.score == pytest.approx(1 - 1112 / 3000, abs=0.01)  # the lower of the two points


def test_spatial_point_beyond_detour_limit_scores_zero():
    result = m.spatial_score(ROUTE, (30.05, 31.02), (30.0, 31.08), 3000)  # ~5.6 km away

    assert result.score == 0.0


def test_spatial_wrong_direction_when_pickup_is_after_dropoff():
    result = m.spatial_score(ROUTE, (30.0, 31.08), (30.0, 31.02), 3000)

    assert result.wrong_direction is True
    assert result.score is None


@pytest.mark.parametrize(("route", "pickup", "dropoff"), [
    (None, (30.0, 31.02), (30.0, 31.08)),
    ([], (30.0, 31.02), (30.0, 31.08)),
    ([[30.0, 31.0]], (30.0, 31.02), None),
    (ROUTE, None, None),
])
def test_spatial_none_without_route_or_coordinates(route, pickup, dropoff):
    assert m.spatial_score(route, pickup, dropoff, 3000) is None


def test_spatial_with_only_one_point_has_no_direction_check():
    result = m.spatial_score(ROUTE, None, (30.0, 31.01), 3000)

    assert result.score == pytest.approx(1.0, abs=1e-6) and not result.wrong_direction


# ---- text fallback --------------------------------------------------------------------------------


def test_text_route_ignores_case_punctuation_and_extra_spaces():
    exact = m.text_route_score("  SHEIKH   zayed!! ", "Badya-University", "Sheikh Zayed", "Badya University")
    assert exact == 1.0


def test_text_route_partial_and_no_match():
    partial = m.text_route_score("Zayed", None, "Sheikh Zayed", "Cairo")
    assert partial == pytest.approx(0.5)  # {zayed} vs {sheikh, zayed}
    assert m.text_route_score("Maadi", "Heliopolis", "Sheikh Zayed", "Badya University") == 0.0


def test_text_route_ignores_very_short_tokens_and_needs_input():
    assert m.text_route_score("el 6 of Zayed", "", "Sheikh Zayed", "x") == pytest.approx(0.5)
    assert m.text_route_score("", None, "Sheikh Zayed", "Badya") is None
    assert m.text_route_score("of", "6", "Sheikh Zayed", "Badya") is None  # only short tokens = nothing typed


def test_route_score_combines_place_and_time():
    spatial = m.SpatialResult(0.8)
    assert m.route_score(spatial, None, 0.4, 0.75) == pytest.approx(0.75 * 0.8 + 0.25 * 0.4)
    assert m.route_score(None, 0.6, None, 0.75) == 0.6
    assert m.route_score(None, None, 0.4, 0.75) == 0.4
    assert m.route_score(None, None, None, 0.75) is None
    assert m.route_score(spatial, 0.1, None, 0.75) == 0.8  # spatial wins over the text fallback


# ---- education ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("other", "expected"), [
    (dict(level="bachelor", institution="Badya University", field="Computer Science"), 1.0),
    (dict(level="master", institution="Cairo University", field="computer science"), 0.7),
    (dict(level="phd", institution="badya university", field="Medicine"), 0.5),
    (dict(level="bachelor", institution="Cairo University", field="Medicine"), 0.3),
    (dict(level="phd", institution="Cairo University", field="Medicine"), 0.0),
])
def test_education_five_levels_of_similarity(other, expected):
    me = person(level="bachelor", institution="Badya University", field="Computer Science")

    assert m.education_score(me, person(**other)) == expected


@pytest.mark.parametrize("visibility", ["matches", "private"])
def test_education_none_unless_both_are_public(visibility):
    public = person(level="bachelor", institution="Badya University", field="CS")
    hidden = person(visibility=visibility, level="bachelor", institution="Badya University", field="CS")

    assert m.education_score(public, hidden) is None
    assert m.education_score(hidden, public) is None


def test_education_none_when_either_has_no_info():
    public = person(level="bachelor", institution="Badya University", field="CS")

    assert m.education_score(public, person()) is None
    assert m.education_score(person(), public) is None


def test_private_education_scores_exactly_like_no_education():
    me = person(level="bachelor", institution="Badya University", field="CS")
    private_twin = person(visibility="private", level="bachelor", institution="Badya University", field="CS")
    no_info = person()
    my_interests = ["Music"]

    with_private = m.score_ride(me, my_interests, ride_for(private_twin), ["Music"], None, m.MatchQuery(), CFG)
    with_nothing = m.score_ride(me, my_interests, ride_for(no_info), ["Music"], None, m.MatchQuery(), CFG)

    assert with_private["score"] == with_nothing["score"]
    assert with_private["breakdown"] == with_nothing["breakdown"]
    assert with_private["reasons"] == with_nothing["reasons"]
    assert "education" not in with_private["breakdown"]


# ---- combine --------------------------------------------------------------------------------------


def test_combine_renormalizes_so_two_factors_can_reach_100():
    score, breakdown = m.combine({"interests": 1.0, "route": None, "education": None, "conversation": 1.0}, WEIGHTS)

    assert score == 100
    assert breakdown["interests"]["weight_used"] == pytest.approx(0.45 / 0.55)
    assert breakdown["conversation"]["weight_used"] == pytest.approx(0.10 / 0.55)
    assert sum(item["weight_used"] for item in breakdown.values()) == pytest.approx(1.0)


def test_combine_missing_factor_never_lowers_the_score():
    base = {"interests": 0.8, "route": 0.6, "conversation": 1.0}
    with_missing = dict(base, education=None)

    assert m.combine(with_missing, WEIGHTS)[0] == m.combine(base, WEIGHTS)[0]
    # whereas a real zero does count
    assert m.combine(dict(base, education=0.0), WEIGHTS)[0] < m.combine(base, WEIGHTS)[0]


def test_combine_weighted_average_and_breakdown():
    score, breakdown = m.combine({"interests": 0.6, "route": 1.0, "education": 0.0, "conversation": 1.0}, WEIGHTS)

    assert score == 62  # 100 * (0.45*0.6 + 0.25*1.0 + 0.20*0.0 + 0.10*1.0)
    assert breakdown["route"]["contribution"] == pytest.approx(25.0)


def test_combine_none_when_no_factor_exists():
    assert m.combine({"interests": None, "route": None, "education": None, "conversation": None}, WEIGHTS) is None
    assert m.combine({}, WEIGHTS) is None


def test_combine_uses_the_given_weights():
    scores = {"interests": 1.0, "route": 0.0}
    assert m.combine(scores, {"interests": 0.5, "route": 0.5})[0] == 50
    assert m.combine(scores, {"interests": 0.9, "route": 0.1})[0] == 90


# ---- explanations ---------------------------------------------------------------------------------


def test_explanation_lists_shared_interest_names_and_strongest_factors_first():
    me, driver = person("quiet"), person("quiet")
    result = m.score_ride(me, ["Music", "Travel", "Reading", "Gaming"], ride_for(driver),
                          ["Reading", "Music", "Travel", "Cooking"], None, m.MatchQuery(), CFG)

    assert result["reasons"][0] == "You share 3 interests: Music, Reading, Travel."
    assert "You both prefer quiet rides." in result["reasons"]


def test_explanation_has_at_most_max_reasons():
    me = person("quiet", level="bachelor", institution="Badya", field="CS")
    driver = person("quiet", level="bachelor", institution="Badya", field="CS")
    ten = datetime(2030, 1, 1, 10, 0)
    query = m.MatchQuery(pickup=(30.0, 31.02), dropoff=(30.0, 31.08), wanted_time=ten + timedelta(minutes=25))
    cfg = m.MatchConfig(weights=dict(WEIGHTS), max_reasons=2)

    result = m.score_ride(me, ["Music"], ride_for(driver, when=ten), ["Music"], ROUTE, query, cfg)

    assert len(result["reasons"]) == 2
    full = m.score_ride(me, ["Music"], ride_for(driver, when=ten), ["Music"], ROUTE, query, CFG)
    assert len(full["reasons"]) == 3


def test_explanation_route_and_time_sentences():
    ten = datetime(2030, 1, 1, 10, 0)
    query = m.MatchQuery(pickup=(30.007, 31.02), dropoff=(30.0, 31.08), wanted_time=ten + timedelta(minutes=25))
    cfg = m.MatchConfig(weights={"route": 1.0}, max_reasons=3)

    result = m.score_ride(person(None), [], ride_for(person(None), when=ten), [], ROUTE, query, cfg)

    assert "Your pickup and drop-off are within about 0.8 km of this route." in result["reasons"]
    assert "It departs 25 minutes from your preferred time." in result["reasons"]


def test_explanation_never_reveals_private_education():
    me = person(level="bachelor", institution="Badya University", field="Computer Science")
    hidden = person(visibility="matches", level="bachelor", institution="Badya University", field="Computer Science")

    result = m.score_ride(me, ["Music"], ride_for(hidden), ["Music"], None, m.MatchQuery(), CFG)
    text = " ".join(result["reasons"]).lower()

    assert "education" not in text and "badya" not in text and "computer" not in text


def test_education_sentence_only_when_allowed():
    me = person(level="bachelor", institution="Badya", field="CS")
    other = person(level="master", institution="Cairo", field="CS")
    cfg = m.MatchConfig(weights={"education": 1.0})

    result = m.score_ride(me, [], ride_for(other), [], None, m.MatchQuery(), cfg)

    assert result["reasons"] == ["You have a similar educational background."]


def test_low_score_with_complete_profile_says_weak_match_not_complete_your_profile():
    result = m.score_ride(person("talkative"), ["Music"], ride_for(person("quiet")), ["Gaming"], None,
                          m.MatchQuery(), CFG)

    assert result["score"] < CFG.low_score
    assert result["reasons"] == [m.WEAK_MATCH_SENTENCE]


def test_low_score_without_interests_asks_to_complete_profile():
    result = m.score_ride(person("talkative"), [], ride_for(person("quiet")), ["Gaming"], None,
                          m.MatchQuery(), CFG)

    assert result["score"] < CFG.low_score
    assert result["reasons"] == [m.LOW_SCORE_SENTENCE]


def test_no_factor_available_gives_neutral_sentence_and_no_score():
    result = m.score_ride(person(None, visibility="private"), [], ride_for(person(None)), [], None,
                          m.MatchQuery(), CFG)

    assert result["score"] is None
    assert result["reasons"] == [m.LOW_SCORE_SENTENCE]


def test_explanations_never_mention_safety_trust_or_personality():
    prefs = ("quiet", "talkative", "depends", None)
    interest_sets = ([], ["Music"], ["Music", "Travel", "Reading", "Gaming", "Art"])
    ten = datetime(2030, 1, 1, 10, 0)
    queries = [m.MatchQuery(), m.MatchQuery(origin_text="Sheikh Zayed", wanted_time=ten),
               m.MatchQuery(pickup=(30.001, 31.01), dropoff=(30.0, 31.09), wanted_time=ten + timedelta(minutes=70))]
    sentences = {m.LOW_SCORE_SENTENCE, m.WEAK_MATCH_SENTENCE}
    for p1, p2, mine, theirs, query in itertools.product(prefs, prefs, interest_sets, interest_sets, queries):
        me = person(p1, level="bachelor", institution="Badya", field="CS")
        driver = person(p2, level="bachelor", institution="Badya", field="Law")
        for route in (None, ROUTE):
            result = m.score_ride(me, mine, ride_for(driver, when=ten), theirs, route, query, CFG)
            sentences.update(result.get("reasons", []))

    assert len(sentences) >= 8  # we really exercised many different sentences
    for sentence in sentences:
        assert not any(word in sentence.lower() for word in BANNED), sentence


def test_combine_rounds_half_up():
    assert m.combine({"interests": 0.5, "route": 1.0, "education": 0.0, "conversation": 1.0}, WEIGHTS)[0] == 58  # 57.5
