"""Tests for the one-time final run script (ai_lab/final_run.py), WITHOUT ever opening the test split.

Every test replaces splits.load_test with a function that fails the test if called, and checks that the real access
log is unchanged. The analysis itself is exercised only through the dry run on the VALIDATION split.
"""

import json
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("pandas")
pytest.importorskip("scipy")
pytest.importorskip("statsmodels")

from ai_lab import final_run, protocol, splits  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
ACCESS_LOG = PROJECT / "ai_lab" / "data" / "test_access.log"
needs_data = pytest.mark.skipif(not (PROJECT / "ai_lab" / "data" / "pairs.csv").exists(),
                                reason="ai_lab/data/pairs.csv has not been generated.")


@pytest.fixture(autouse=True)
def test_split_forbidden(monkeypatch):
    """The real test loader must never be called by any test; the access log must not change."""
    before = ACCESS_LOG.read_bytes() if ACCESS_LOG.exists() else None

    def forbidden(*args, **kwargs):
        raise AssertionError("A test tried to open the test split.")
    monkeypatch.setattr(splits, "load_test", forbidden)
    yield
    assert (ACCESS_LOG.read_bytes() if ACCESS_LOG.exists() else None) == before


def test_without_the_flag_it_only_prints_the_plan(capsys):
    assert final_run.main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith("The final run would:") and "Nothing was done." in out


def test_confirm_final_needs_a_time_for_the_access_log():
    with pytest.raises(SystemExit):
        final_run.main(["--confirm-final"])


def test_refuses_when_the_test_split_was_already_opened(tmp_path):
    (tmp_path / splits.ACCESS_LOG).write_text("2026-12-01 10:00\tsomeone\n", encoding="utf-8")
    with pytest.raises(final_run.FinalRunRefused, match="opened before"):
        final_run.require_unopened(tmp_path)
    final_run.require_unopened(tmp_path / "nothing-here")        # no log yet: allowed


def fake_git(stdout=None, missing=False):
    def runner(*args, **kwargs):
        if missing:
            raise FileNotFoundError("git")
        return subprocess.CompletedProcess(args, 0, stdout=stdout, stderr="")
    return runner


def test_git_tag_rules():
    assert "found" in final_run.require_git_tag(False, fake_git(stdout="nb-validation-done\n"))
    with pytest.raises(final_run.FinalRunRefused, match="does not exist"):
        final_run.require_git_tag(False, fake_git(stdout=""))
    with pytest.raises(final_run.FinalRunRefused, match="--no-git-check"):
        final_run.require_git_tag(False, fake_git(missing=True))
    assert "skipped" in final_run.require_git_tag(True, fake_git(missing=True))


def test_model_freeze_verifies_and_a_change_is_refused(tmp_path):
    frozen = protocol.verify_model_freeze()
    assert frozen["protocol_version"] == "1.2" and set(frozen["platt"]) >= {"a", "b"}
    edited = dict(frozen, platt=dict(frozen["platt"], a=frozen["platt"]["a"] + 0.1))
    path = tmp_path / "model_freeze.json"
    path.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(protocol.ModelFreezeMismatch, match="platt"):
        protocol.verify_model_freeze(path)


def test_holm_verdict_rules():
    primary = {"mean_difference": 0.05, "p_holm": 0.01, "ci_low": 0.02}
    assert final_run.h1_verdict(primary)["supported"]
    assert not final_run.h1_verdict(dict(primary, mean_difference=0.02))["supported"]     # below +0.03
    assert not final_run.h1_verdict(dict(primary, p_holm=0.2))["supported"]
    assert not final_run.h1_verdict(dict(primary, ci_low=-0.01))["supported"]


@needs_data
def test_dry_run_on_validation_writes_only_to_its_folder(tmp_path):
    doc = PROJECT / "docs" / "ai" / "FINAL_RESULTS.md"
    doc_before = doc.exists()
    results = final_run.analyse(splits.load_validation(), "DRY RUN on validation (not a result)", tmp_path,
                                sizes=(5,))
    assert (tmp_path / "final_results.json").exists() and (tmp_path / "assignment_DRY.json").exists()
    assert doc.exists() == doc_before
    assert len(results["comparisons"]) == 9
    assert results["comparisons"][0]["comparison"] == "naive_bayes vs route_and_time"
    assert set(results["h1"]["checks"]) == {"direction_positive", "holm_p_below_0_05", "difference_at_least_0_03",
                                            "interval_excludes_0"}
    assert all(r["violations_total"] == 0 for r in results["assignment"]["summary"] if r["method"] == "solver")
