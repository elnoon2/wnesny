"""The M1 objectives table on the Results page: honest statuses computed from the real summary file."""

import json
import os

from app.services import evaluation_view
from app.services.evaluation_view import MET, NOT_MEASURED, PARTLY


def _real_summary(app):
    summary, problem = evaluation_view.load_summary(
        os.path.join(app.root_path, "static", "evaluation", "final_summary.json"))
    assert problem is None
    return summary


def test_four_objectives_with_statuses_from_the_real_results(app):
    objectives = evaluation_view.m1_objectives(_real_summary(app), page_count=20)
    assert [o["number"] for o in objectives] == [1, 2, 3, 4]
    by = {o["number"]: o for o in objectives}
    assert by[1]["status"] == PARTLY and "NDCG@3" in by[1]["evidence"]     # no rating points were measured
    assert by[2]["status"] == MET and "0 constraint violations" in by[2]["evidence"]
    assert by[3]["status"] == PARTLY and "200 requests were not tested" in by[3]["evidence"]
    assert by[4]["status"] == MET


def test_a_violation_in_a_constraint_aware_method_is_not_called_met(app):
    summary = json.loads(json.dumps(_real_summary(app)))
    row = next(r for r in summary["assignment"]["rows"] if r["method"] == "solver")
    row["violations_total"] = 3
    assert evaluation_view.m1_objectives(summary, 20)[1]["status"] == PARTLY


def test_nothing_is_claimed_without_results():
    objectives = evaluation_view.m1_objectives(None, page_count=2)
    assert [o["status"] for o in objectives] == [NOT_MEASURED, NOT_MEASURED, NOT_MEASURED, PARTLY]


def test_results_page_shows_the_objectives(logged_in_client):
    html = logged_in_client.get("/matching-demo").get_data(as_text=True)
    assert 'id="objectives"' in html and all(f'id="objective-{n}"' in html for n in (1, 2, 3, 4))
    assert "Partly met" in html
