"""Results dashboard (final test results) and 'Try the model' (Naive Bayes). Needs NO analysis packages."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

from app.ai import naive_bayes as nb
from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest
from app.services import ai_matching, demo_service, evaluation_view
from tests.factories import make_user

NAMES = ["Music", "Reading", "Travel"]


def metric(mean):
    return {"mean": mean, "ci_low": mean - 0.03, "ci_high": mean + 0.03}


def small_summary():
    return {
        "kind": "wnesny-final-results", "label": "FINAL", "protocol_version": "1.2", "scenarios": 266, "pairs": 2000,
        "h1": {"supported": True, "checks": {}},
        "comparisons": [{"comparison": "naive_bayes vs route_and_time", "metric": "ndcg3", "mean_difference": 0.12,
                         "ci_low": 0.09, "ci_high": 0.152, "p_holm": 1e-12, "significant_after_holm": True}],
        "ranking": [{"method": "naive_bayes", "label": "Naive Bayes (the model the site uses)",
                     "ndcg3": metric(0.811), "mrr": metric(0.7), "precision3": metric(0.5)}],
        "classifier": {"naive_bayes": {"auc": 0.71, "log_loss": 0.6, "brier": 0.2, "ece": 0.03}},
        "assignment": {"rows": [{"riders": 5, "method": "solver", "matched_rate": 1.0, "total_probability": 3.9,
                                 "violations_total": 0, "seconds_median": 0.001}],
                       "node_limit": 200000, "instances_per_size": 20},
        "charts": {"assignment_runtime": "evaluation/does_not_exist_in_tests.png"},
    }


@pytest.fixture
def summary_path(app, tmp_path):
    path = tmp_path / "final_summary.json"
    app.config["EVALUATION_SUMMARY_PATH"] = str(path)
    return path


@pytest.fixture
def interests(app):
    db.session.add_all(Interest(name=n) for n in NAMES)
    db.session.commit()
    return NAMES


def try_form(**overrides):
    data = MultiDict([("a_interests", "Music"), ("a_interests", "Reading"), ("a_preference", "quiet"),
                      ("b_interests", "Music"), ("b_interests", "Travel"), ("b_preference", "quiet"),
                      ("detour_min", "3")])
    for key, value in overrides.items():
        data.setlist(key, value if isinstance(value, list) else [value])
    return data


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
    html = client_for(make_user()).get("/matching-demo").get_data(as_text=True)

    assert 'id="results-missing"' in html and "ai_lab.export_dashboard" in html
    assert 'id="try-model"' in html  # the form works without the results file


@pytest.mark.parametrize("content", ["{not json", "[]", '{"kind": "other"}',
                                     json.dumps({**small_summary(), "ranking": []}),
                                     json.dumps({**small_summary(), "ranking": [{"ndcg3": {"mean": "x"}}]})])
def test_malformed_summary_shows_friendly_message(app, client_for, summary_path, content):
    summary_path.write_text(content, encoding="utf-8")

    response = client_for(make_user()).get("/matching-demo")

    assert response.status_code == 200
    assert "could not be read" in response.get_data(as_text=True)


def test_valid_summary_renders_results(app, client_for, summary_path):
    summary_path.write_text(json.dumps(small_summary()), encoding="utf-8")

    html = client_for(make_user()).get("/matching-demo").get_data(as_text=True)

    assert "Hypothesis H1: supported" in html
    assert "naive_bayes vs route_and_time" in html and "0.120 [0.090, 0.152]" in html and "&lt; 0.0001" in html
    assert "Naive Bayes (the model the site uses)" in html and "0.811 [0.781, 0.841]" in html
    assert 'id="assignment"' in html and "200000" in html
    assert "does_not_exist_in_tests.png" not in html  # charts only when the file exists


def test_real_exported_summary_is_valid():
    path = Path(__file__).resolve().parent.parent / "app" / "static" / "evaluation" / "final_summary.json"
    summary, problem = evaluation_view.load_summary(str(path))
    assert problem is None and summary["h1"]["supported"] is True


def test_chart_filenames_cannot_escape_the_static_folder(tmp_path):
    for name in ("../../secret.png", "evaluation/../x.png", "evaluation/x.txt", "other/x.png"):
        assert evaluation_view.chart_path({"charts": {"c": name}}, "c", str(tmp_path)) is None
    (tmp_path / "evaluation").mkdir()
    (tmp_path / "evaluation" / "ok.png").write_bytes(b"png")
    assert evaluation_view.chart_path({"charts": {"c": "evaluation/ok.png"}}, "c", str(tmp_path)) == "evaluation/ok.png"


# ---- Try the model --------------------------------------------------------------------------------


def test_try_model_matches_the_site_model(app):
    result = demo_service.try_model(try_form(), NAMES)

    expected = nb.predict(ai_matching.model_params(), {"shared_interest_count": 1, "detour_min": 3.0,
                                                       "conversation_pair": ai_matching.conversation_pair("quiet", "quiet")})
    assert result["score"] == nb.match_percentage(expected)
    rows = {r["label"]: r for r in result["rows"]}
    assert rows["Shared interests"]["used"] and rows["Driver's detour"]["used"]
    assert not rows["Study background"]["used"] and not rows["Trip length"]["used"]  # skipped, not zero


def test_try_model_missing_evidence_is_skipped(app):
    plain = demo_service.try_model(try_form(), NAMES)
    hidden = demo_service.try_model(try_form(education="hidden"), NAMES)
    same = demo_service.try_model(try_form(education="same"), NAMES)

    assert plain["probability"] == hidden["probability"]
    assert {r["label"]: r for r in same["rows"]}["Study background"]["used"]


@pytest.mark.parametrize(("overrides", "message"), [
    ({"a_preference": "chatty"}, "valid conversation preference"),
    ({"a_interests": ["Music", "Hacking"]}, "choose interests from the list"),
    ({"a_name": "x" * 61}, "at most 60"),
    ({"detour_min": ""}, "Please enter"),
    ({"detour_min": "11"}, "between 0 and 10"),
    ({"gap_min": "abc"}, "must be a number"),
    ({"education": "maybe"}, "study background"),
    ({"peak": "sometimes"}, "busy hour"),
])
def test_try_model_validates_input(app, overrides, message):
    with pytest.raises(BusinessRuleError, match=message):
        demo_service.try_model(try_form(**overrides), NAMES)


def test_try_form_shows_result(app, client_for, summary_path, interests):
    c = client_for(make_user())

    response = c.post("/matching-demo", data={**try_form().to_dict(flat=False), "csrf_token": c.csrf_token})

    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="try-result"' in html and "% match for Person A with Person B" in html
    assert "skipped (missing)" in html


def test_try_form_rejects_bad_input_with_message(app, client_for, summary_path, interests):
    c = client_for(make_user())

    response = c.post("/matching-demo", data={**try_form(a_preference="chatty").to_dict(flat=False),
                                              "csrf_token": c.csrf_token})

    assert response.status_code == 400
    html = response.get_data(as_text=True)
    assert "Person A: please choose a valid conversation preference." in html and 'id="try-result"' not in html


def test_try_form_escapes_names(app, client_for, summary_path, interests):
    c = client_for(make_user())
    form = try_form(a_name="<script>alert('a')</script>")

    html = c.post("/matching-demo", data={**form.to_dict(flat=False), "csrf_token": c.csrf_token}).get_data(as_text=True)

    assert "<script>alert('a')</script>" not in html
    assert "&lt;script&gt;alert(&#39;a&#39;)&lt;/script&gt;" in html


def test_try_form_without_csrf_is_rejected(app, client_for, summary_path, interests):
    response = client_for(make_user()).post("/matching-demo", data=try_form().to_dict(flat=False))

    assert response.status_code == 400
    assert 'id="try-result"' not in response.get_data(as_text=True)


def test_page_avoids_forbidden_words(app, client_for, summary_path, interests):
    summary_path.write_text(json.dumps(small_summary()), encoding="utf-8")
    c = client_for(make_user())
    pages = [c.get("/matching-demo").get_data(as_text=True),
             c.post("/matching-demo", data={**try_form().to_dict(flat=False),
                                             "csrf_token": c.csrf_token}).get_data(as_text=True)]
    for html in pages:
        main = html.split('id="results-note"', 1)[1].split("</main>", 1)[0] if "</main>" in html else html
        assert not re.search(r"\b(safe|safety|trust|trustworthy)\b", main, re.I)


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
