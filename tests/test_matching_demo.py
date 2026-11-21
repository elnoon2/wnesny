"""Results Dashboard and 'Try the engine'. Needs NO analysis packages."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest
from app.services import demo_service, evaluation_view
from app.services.matching_service import MatchConfig
from tests.factories import make_user

NOTE = ("Results come from synthetic data. They are supporting evidence only and do not replace testing with real users. "
        "The match score is a recommendation score, not a safety or trust rating.")


def metric(mean):
    return {"mean": mean, "ci_low": mean - 0.05, "ci_high": mean + 0.05, "n": 10}


def small_summary():
    methods = {}
    for name, label, base in (("engine", "Wnesny engine", 0.81), ("baseline", "Baseline", 0.72),
                              ("random", "Random", 0.43)):
        methods[name] = {"label": label, "metrics": {"ndcg@5": metric(base), "mrr": metric(base - 0.02),
                                                     "precision@3": metric(base - 0.3)}}
    return {
        "generated_at": "2026-11-21T10:00:00+00:00", "seed": 4242, "quick": True,
        "dataset": {"users": 80, "rides": 60, "scenarios": 40, "scenarios_evaluated": 37},
        "weights_default": {"interests": 0.45, "route": 0.25, "education": 0.2, "conversation": 0.1},
        "route_time_split_default": 0.75,
        "methods": methods,
        "tests": [{"metric": "ndcg@5", "significant": True,
                   "interpretation": "On NDCG@5, the engine scored higher than the baseline (synthetic data)."}],
        "sensitivity": {
            "interests_sweep": [{"interests_weight": 0.05, "ndcg5": 0.7, "mrr": 0.6},
                                {"interests_weight": 0.45, "ndcg5": 0.81, "mrr": 0.79}],
            "weight_vectors": {"n": 30, "default_ndcg5": 0.81, "default_rank": 3, "default_percentile": 93.3,
                               "best": {"ndcg5": 0.83}, "worst": {"ndcg5": 0.5}},
            "stability": {"kendall_tau_mean": 0.95, "top3_overlap_mean": 0.97},
            "missing_data": [{"hidden_share": 0.0, "engine_ndcg5": 0.81, "baseline_ndcg5": 0.72},
                             {"hidden_share": 0.6, "engine_ndcg5": 0.76, "baseline_ndcg5": 0.72}],
            "route_time_split": [{"split": 0.75, "ndcg5": 0.81}],
        },
        "charts": {"method_comparison": "does_not_exist_in_tests.png"},
    }


@pytest.fixture
def summary_path(app, tmp_path):
    path = tmp_path / "summary.json"
    app.config["EVALUATION_SUMMARY_PATH"] = str(path)
    return path


@pytest.fixture
def interests(app):
    names = ["Music", "Reading", "Travel"]
    db.session.add_all(Interest(name=n) for n in names)
    db.session.commit()
    return names


def page(client):
    return client.get("/matching-demo").get_data(as_text=True)


# ---- Access ---------------------------------------------------------------------------------------


def test_page_needs_login(client):
    response = client.get("/matching-demo")

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_navbar_link_only_when_logged_in(app, client, client_for):
    assert 'href="/matching-demo"' in client_for(make_user()).get("/").get_data(as_text=True)
    assert 'href="/matching-demo"' not in client.get("/").get_data(as_text=True)


# ---- Summary file ---------------------------------------------------------------------------------


def test_missing_summary_shows_friendly_message(app, client_for, summary_path):
    response = client_for(make_user()).get("/matching-demo")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "No results to show yet" in html and "evaluation.run_evaluation" in html
    assert NOTE in html


@pytest.mark.parametrize("content", ["{not json", "[]", '{"methods": {}}', '{"methods": {"engine": {"metrics": {}}}}',
                                     json.dumps({**small_summary(), "methods": {"engine": {"metrics": {"ndcg@5": "x"}}}})])
def test_malformed_summary_shows_friendly_message(app, client_for, summary_path, content):
    summary_path.write_text(content, encoding="utf-8")

    response = client_for(make_user()).get("/matching-demo")

    assert response.status_code == 200
    assert "could not be read" in response.get_data(as_text=True)


def test_valid_summary_renders_numbers_and_note(app, client_for, summary_path):
    summary_path.write_text(json.dumps(small_summary()), encoding="utf-8")

    html = page(client_for(make_user()))

    assert NOTE in html
    assert "Wnesny engine" in html and "Baseline" in html and "Random" in html
    assert "0.810" in html and "0.720" in html and "0.430" in html  # NDCG@5 means
    assert "[0.760 – 0.860]" in html  # engine CI
    assert "On NDCG@5, the engine scored higher than the baseline" in html
    assert "seed 4242" in html and "80 users, 60 rides, 40 scenarios" in html and "2026-11-21" in html
    assert "0.45" in html  # default weights table
    assert "better than" in html and "93%" in html  # sensitivity highlight
    assert 'id="missing-data"' in html
    assert "does_not_exist_in_tests.png" not in html  # charts are shown only when the file exists


def test_load_summary_rejects_missing_or_bad_files(tmp_path):
    assert evaluation_view.load_summary(str(tmp_path / "none.json"))[0] is None
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff\xfe\x00garbage")
    assert evaluation_view.load_summary(str(bad)) == (None, evaluation_view.MALFORMED_MESSAGE)


def test_chart_filenames_cannot_escape_the_static_folder(tmp_path):
    summary = {"charts": {"a": "../../secret.png", "b": "sub/x.png", "c": "x.txt"}}
    assert evaluation_view.available_charts(summary, str(tmp_path)) == []


# ---- Try the engine -------------------------------------------------------------------------------


def try_form(**overrides):
    data = MultiDict([("a_interests", "Music"), ("a_interests", "Reading"), ("a_preference", "quiet"),
                      ("b_interests", "Music"), ("b_interests", "Travel"), ("b_preference", "quiet")])
    for key, value in overrides.items():
        data.setlist(key, value if isinstance(value, list) else [value])
    return data


def test_try_engine_service_returns_breakdown_and_reasons(app):
    result = demo_service.try_engine(try_form(), ["Music", "Reading", "Travel"], MatchConfig.from_app(app.config))

    rows = {r["factor"]: r for r in result["rows"]}
    assert result["score"] == round(100 * (0.45 * (1 / 3) + 0.10 * 1.0) / 0.55)  # 45
    assert rows["interests"]["used"] and rows["interests"]["score"] == 33
    assert not rows["route"]["used"] and not rows["education"]["used"]  # skipped, not penalised
    assert rows["conversation"]["weight"] == 18
    assert "You share 1 interest: Music." in result["reasons"]


@pytest.mark.parametrize(("overrides", "message"), [
    ({"a_preference": "chatty"}, "valid conversation preference"),
    ({"b_preference": ""}, "valid conversation preference"),
    ({"a_interests": ["Music", "Hacking"]}, "choose interests from the list"),
    ({"b_level": "wizard"}, "valid education level"),
    ({"a_name": "x" * 61}, "at most 60"),
])
def test_try_engine_validates_input(app, overrides, message):
    with pytest.raises(BusinessRuleError, match=message):
        demo_service.try_engine(try_form(**overrides), ["Music", "Reading", "Travel"], MatchConfig.from_app(app.config))


def test_try_engine_education_counts_only_when_both_public(app):
    names = ["Music", "Reading", "Travel"]
    both = try_form(a_level="bachelor", a_institution="Badya", a_field_of_study="CS", a_public="1",
                    b_level="bachelor", b_institution="Badya", b_field_of_study="CS", b_public="1")
    one_hidden = try_form(a_level="bachelor", a_institution="Badya", a_field_of_study="CS", a_public="1",
                          b_level="bachelor", b_institution="Badya", b_field_of_study="CS")
    cfg = MatchConfig.from_app(app.config)

    assert {r["factor"]: r for r in demo_service.try_engine(both, names, cfg)["rows"]}["education"]["used"]
    hidden = demo_service.try_engine(one_hidden, names, cfg)
    assert not {r["factor"]: r for r in hidden["rows"]}["education"]["used"]
    assert hidden["score"] == demo_service.try_engine(try_form(), names, cfg)["score"]


def test_try_engine_form_shows_breakdown(app, client_for, summary_path, interests):
    c = client_for(make_user())

    response = c.post("/matching-demo", data={**try_form().to_dict(flat=False), "csrf_token": c.csrf_token})

    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="trial-result"' in html and "Match 45%" in html
    assert "Shared interests" in html and "skipped (no usable data)" in html
    assert "You share 1 interest: Music." in html


def test_try_engine_rejects_bad_preference_with_message(app, client_for, summary_path, interests):
    c = client_for(make_user())

    response = c.post("/matching-demo", data={**try_form(a_preference="chatty").to_dict(flat=False),
                                              "csrf_token": c.csrf_token})

    assert response.status_code == 400
    assert "Person A: please choose a valid conversation preference." in response.get_data(as_text=True)
    assert 'id="trial-result"' not in response.get_data(as_text=True)


def test_try_engine_escapes_names(app, client_for, summary_path, interests):
    c = client_for(make_user())
    form = try_form(a_name="<script>alert('a')</script>", b_name='Bob "<b>bold</b>"')

    html = c.post("/matching-demo", data={**form.to_dict(flat=False), "csrf_token": c.csrf_token}).get_data(as_text=True)

    assert "<script>alert('a')</script>" not in html and "<b>bold</b>" not in html
    assert "&lt;script&gt;alert(&#39;a&#39;)&lt;/script&gt;" in html


def test_try_engine_post_without_csrf_is_rejected(app, client_for, summary_path, interests):
    response = client_for(make_user()).post("/matching-demo", data=try_form().to_dict(flat=False))

    assert response.status_code == 400
    assert 'id="trial-result"' not in response.get_data(as_text=True)


def test_page_never_says_safe_or_trustworthy_outside_the_note(app, client_for, summary_path, interests):
    summary_path.write_text(json.dumps(small_summary()), encoding="utf-8")
    c = client_for(make_user())
    pages = [page(c), c.post("/matching-demo", data={**try_form().to_dict(flat=False),
                                                      "csrf_token": c.csrf_token}).get_data(as_text=True)]

    for html in pages:
        cleaned = html.replace(NOTE, "").replace("The match score is a recommendation score, not a safety or trust rating.", "")
        assert not re.search(r"\b(safe|trustworthy)\b", cleaned, re.I)


# ---- The app must not depend on the analysis packages --------------------------------------------


def test_app_does_not_import_analysis_packages():
    """In a fresh interpreter: create the app and render a page; none of the analysis packages may be imported."""
    code = (
        "import sys\n"
        "from app import create_app\n"
        "app = create_app('testing')\n"
        "with app.app_context():\n"
        "    from app.extensions import db\n"
        "    db.create_all()\n"
        "    app.test_client().get('/')\n"
        "bad = [m for m in ('numpy', 'pandas', 'scipy', 'statsmodels', 'matplotlib') if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""


def test_main_requirements_do_not_list_analysis_packages():
    root = Path(__file__).resolve().parent.parent
    requirements = (root / "requirements.txt").read_text(encoding="utf-8").lower()

    for package in ("numpy", "pandas", "scipy", "statsmodels", "matplotlib"):
        assert package not in requirements
