"""Read the evaluation summaries for the Results dashboard and the AI demo. Standard library only (json), never
NumPy or pandas.

The Results dashboard shows the one-time final run on the test split (protocol v1.2): app/static/evaluation/
final_summary.json, written by `python -m ai_lab.export_dashboard` from ai_lab/results/final_results.json.
"""

import json
import os

MISSING_MESSAGE = ("No final results yet. They come from the one-time test run (ai_lab/final_run.py); copy them for "
                   "this page with `venv-analysis\\Scripts\\python -m ai_lab.export_dashboard`, then reload.")
MALFORMED_MESSAGE = ("The final results file could not be read. Copy it again with "
                     "`venv-analysis\\Scripts\\python -m ai_lab.export_dashboard`.")
RANKING_METRICS = ("ndcg3", "mrr", "precision3")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid(summary) -> bool:
    """The shape the dashboard needs: a hypothesis verdict, the comparisons and the ranking table with numbers."""
    if not isinstance(summary, dict) or summary.get("kind") != "wnesny-final-results":
        return False
    if not isinstance(summary.get("h1"), dict) or not isinstance(summary.get("comparisons"), list):
        return False
    ranking = summary.get("ranking")
    if not isinstance(ranking, list) or not ranking:
        return False
    for row in ranking:
        for metric in RANKING_METRICS:
            item = row.get(metric) if isinstance(row, dict) else None
            if not isinstance(item, dict) or not all(_number(item.get(k)) for k in ("mean", "ci_low", "ci_high")):
                return False
    return True


def load_summary(path: str) -> tuple[dict | None, str | None]:
    """(summary, None) when the file exists and has the expected shape, else (None, friendly message)."""
    if not path or not os.path.isfile(path):
        return None, MISSING_MESSAGE
    try:
        with open(path, encoding="utf-8") as f:
            summary = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None, MALFORMED_MESSAGE
    if not _valid(summary):
        return None, MALFORMED_MESSAGE
    return summary, None


def chart_path(summary: dict, key: str, static_folder: str) -> str | None:
    """The static path of a chart named in the summary, only if the file exists and the name is a plain PNG path."""
    filename = (summary.get("charts") or {}).get(key)
    if not isinstance(filename, str) or ".." in filename or not filename.startswith("evaluation/") \
            or not filename.endswith(".png"):
        return None
    return filename if os.path.isfile(os.path.join(static_folder, filename)) else None


def load_json(path: str, required_keys=()) -> tuple[dict | None, str | None]:
    """A generated evaluation summary (pricing, interests) or a friendly message. Standard json only."""
    if not path or not os.path.isfile(path):
        return None, ("No results yet. Generate them with the commands in the README (Evaluation), then reload "
                      "this page.")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None, "The results file could not be read. Generate it again (see the README)."
    if not isinstance(data, dict) or any(key not in data for key in required_keys):
        return None, "The results file could not be read. Generate it again (see the README)."
    return data, None


# ---- The four M1 objectives, checked against what was actually measured -------------------------------------------

CONSTRAINT_AWARE = ("greedy", "hungarian", "solver")   # the assignment methods that obey every hard constraint
MET, PARTLY, NOT_MEASURED = "met", "partly", "not_measured"
STATUS_LABELS = {MET: "Met", PARTLY: "Partly met", NOT_MEASURED: "Not measured"}


def _rows(summary: dict, method: str) -> list[dict]:
    rows = (summary.get("assignment") or {}).get("rows") or []
    return sorted((r for r in rows if r.get("method") == method and _number(r.get("riders"))), key=lambda r: r["riders"])


def _comparison(summary: dict, name: str, metric: str = "ndcg3") -> dict | None:
    return next((c for c in summary.get("comparisons", []) if c.get("comparison") == name and c.get("metric") == metric),
                None)


def m1_objectives(summary: dict | None, page_count: int) -> list[dict]:
    """One entry per objective of the M1 proposal: {number, text, status, label, evidence}.

    Nothing here is estimated or rounded up. When the final run did not measure what an objective asks for, the
    status says so (PARTLY or NOT_MEASURED) and the evidence names the closest thing that WAS measured.
    """
    objectives = []

    # 1. Mean simulated rating +0.5 over random matching. The final run ranks pairs (NDCG@3), not mean ratings.
    vs_random = _comparison(summary or {}, "naive_bayes vs random")
    objectives.append({
        "number": 1, "text": "Raise the mean simulated trip rating by at least 0.5 points over random matching.",
        "status": PARTLY if vs_random else NOT_MEASURED,
        "evidence": (f"The final run ranks rider-ride pairs instead of averaging ratings. Closest result: Naive Bayes "
                     f"ranks better than random by {vs_random['mean_difference']:+.3f} NDCG@3 "
                     f"[{vs_random['ci_low']:.3f}, {vs_random['ci_high']:.3f}]. Rating points were not measured."
                     if vs_random else "No final results are loaded."),
    })

    # 2. Hard constraints satisfied in at least 95% of matches. Violations are counted per assignment method.
    totals = {m: sum(r.get("violations_total", 0) for r in _rows(summary or {}, m)) for m in CONSTRAINT_AWARE}
    have = [m for m in CONSTRAINT_AWARE if _rows(summary or {}, m)]
    if have:
        zero = all(totals[m] == 0 for m in have)
        base = _rows(summary or {}, "nearest_driver")
        base_note = ""
        if base:
            largest = base[-1]
            base_note = (f" For comparison, the nearest-driver baseline broke {largest['violations_total']} constraints "
                         f"at {largest['riders']} riders.")
        objectives.append({
            "number": 2, "text": "Satisfy every hard constraint in at least 95% of matches.",
            "status": MET if zero else PARTLY,
            "evidence": ("Greedy, Hungarian and the CSP solver produced "
                         + ("0 constraint violations" if zero else f"{sum(totals.values())} violations")
                         + f" across all tested sizes ({', '.join(m for m in have)})." + base_note),
        })
    else:
        objectives.append({"number": 2, "text": "Satisfy every hard constraint in at least 95% of matches.",
                           "status": NOT_MEASURED, "evidence": "No assignment results are loaded."})

    # 3. 90% of feasible requests matched, and 200 requests ranked in under 5 seconds.
    solver = _rows(summary or {}, "solver")
    if solver:
        top = solver[-1]
        seconds = top.get("seconds_median")
        rate_ok = _number(top.get("matched_rate")) and top["matched_rate"] >= 0.90
        evidence = (f"At the largest tested size ({top['riders']} riders) the solver matched "
                    f"{top['matched_rate'] * 100:.1f}% of riders")
        if _number(seconds):
            evidence += f", median {seconds:.2f} s"
        evidence += (f". 200 requests were not tested (the largest size is {top['riders']}), so the 5-second goal "
                     "is not shown. The matched share counts riders, and some riders have no feasible ride at all.")
        objectives.append({"number": 3, "text": "Match at least 90% of feasible requests, and rank 200 requests in under 5 seconds.",
                           "status": PARTLY, "evidence": evidence if not rate_ok else evidence})
    else:
        objectives.append({"number": 3, "text": "Match at least 90% of feasible requests, and rank 200 requests in under 5 seconds.",
                           "status": NOT_MEASURED, "evidence": "No assignment results are loaded."})

    # 4. A working web application with at least 4 pages, a results dashboard and an AI demo page.
    objectives.append({
        "number": 4, "text": "Deliver a working web application with at least 4 pages, a results dashboard and an AI demo page.",
        "status": MET if page_count >= 4 else PARTLY,
        "evidence": f"The site registers {page_count} pages that need no ride or user id; this results dashboard and "
                    "the AI demo page (/ai-demo) are two of them.",
    })
    for item in objectives:
        item["label"] = STATUS_LABELS[item["status"]]
    return objectives
