"""Run the whole evaluation:  python -m evaluation.run_evaluation [--quick] [--out DIR] [--no-copy]

Writes evaluation/results/ (summary.json, CSVs, PNG charts, survey_scenarios.csv) and copies summary.json and the
charts to app/static/evaluation/ for the Results Dashboard. Synthetic data only: no database, no network.
"""

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # files only, no window

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from app.services import matching_service as ms  # noqa: E402
from evaluation import methods, metrics, sensitivity, stats, synthetic  # noqa: E402

ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = ROOT / "results"
APP_STATIC = ROOT.parent / "app" / "static" / "evaluation"
CHARTS = {
    "method_comparison": "method_comparison.png",
    "interests_sweep": "interests_sweep.png",
    "weight_vectors": "weight_vectors.png",
    "missing_data": "missing_data.png",
    "route_time_split": "route_time_split.png",
}
HEADLINE_METHODS = ("random", "baseline", "engine")


def load_config(path: Path, quick: bool) -> tuple[int, dict]:
    config = json.loads(path.read_text(encoding="utf-8"))
    return int(config["seed"]), dict(config["quick" if quick else "full"])


def per_scenario_metrics(prepared_list, rankings) -> pd.DataFrame:
    rows = []
    for index, prepared in enumerate(prepared_list):
        grades = {c.ride.id: prepared.scenario.labels[c.ride.id] for c in prepared.candidates}
        if not metrics.evaluable(grades):
            continue
        for method, ranked_lists in rankings.items():
            rows.append({"scenario": prepared.scenario.id, "method": method, "candidates": len(prepared.candidates),
                         **metrics.evaluate(ranked_lists[index], grades)})
    return pd.DataFrame(rows)


def method_summaries(frame: pd.DataFrame, resamples: int, seed: int) -> dict:
    out = {}
    for offset, (name, (label, weights)) in enumerate(methods.method_table().items()):
        part = frame[frame["method"] == name]
        out[name] = {
            "label": label,
            "weights": weights,
            "metrics": {m: stats.bootstrap_ci([None if pd.isna(v) else float(v) for v in part[m]],
                                              resamples, seed + offset * 31 + i)
                        for i, m in enumerate(metrics.METRICS)},
        }
    return out


def paired_tests(frame: pd.DataFrame, labels: dict) -> list:
    def column(method, metric):
        part = frame[frame["method"] == method].sort_values("scenario")
        return [None if pd.isna(v) else float(v) for v in part[metric]]

    tests = []
    for other in ("baseline", "random"):
        for metric in ("ndcg@5", "mrr"):
            tests.append(stats.wilcoxon_paired(column("engine", metric), column(other, metric), metric, "engine", other))
    return stats.adjust_and_interpret(tests, labels)


# ---- Charts --------------------------------------------------------------------------------------


def chart_methods(summaries, path):
    names = list(summaries)
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.8), sharey=False)
    for ax, metric in zip(axes, ("ndcg@5", "mrr", "precision@3")):
        means = [summaries[n]["metrics"][metric]["mean"] or 0 for n in names]
        lows = [m - (summaries[n]["metrics"][metric]["ci_low"] or 0) for m, n in zip(means, names)]
        highs = [(summaries[n]["metrics"][metric]["ci_high"] or 0) - m for m, n in zip(means, names)]
        colors = ["#0d6efd" if n == "engine" else "#6c757d" if n == "baseline" else "#adb5bd" for n in names]
        ax.barh(names, means, xerr=[lows, highs], color=colors, capsize=3)
        ax.set_title(metric.upper())
        ax.set_xlim(0, 1)
        ax.invert_yaxis()
    fig.suptitle("Method comparison (mean with 95% bootstrap CI), synthetic data")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def chart_line(rows, x, ys, labels, title, xlabel, path, mark_x=None):
    fig, ax = plt.subplots(figsize=(6.5, 4))
    for y, label in zip(ys, labels):
        ax.plot([r[x] for r in rows], [r[y] for r in rows], marker="o", label=label)
    if mark_x is not None:
        ax.axvline(mark_x, color="#dc3545", linestyle="--", label="default")
    ax.set_xlabel(xlabel)
    ax.set_ylabel("score")
    ax.set_ylim(0, 1)
    ax.set_title(title)
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def chart_weight_vectors(result, path):
    fig, ax = plt.subplots(figsize=(6.5, 4))
    ax.hist([r["ndcg5"] for r in result["rows"]], bins=20, color="#adb5bd")
    ax.axvline(result["default_ndcg5"], color="#0d6efd", linewidth=2,
               label=f"default weights (better than {result['default_percentile']:.0f}%)")
    ax.set_xlabel("mean NDCG@5")
    ax.set_ylabel("number of random weight vectors")
    ax.set_title(f"{result['n']} random weight vectors (Dirichlet)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ---- Survey --------------------------------------------------------------------------------------


def survey_rows(prepared_list, count: int) -> list:
    cfg = methods.default_config()
    rows = []
    for prepared in prepared_list:
        if len(rows) == count:
            break
        if not prepared.candidates:
            continue
        top_id = methods.rank_by_weights(prepared, methods.DEFAULT_WEIGHTS)[0]
        top = next(c for c in prepared.candidates if c.ride.id == top_id)
        scenario, ride = prepared.scenario, top.ride
        result = ms.score_ride(scenario.passenger, scenario.passenger.interests, ride, ride.driver.interests,
                               ride.route_points, scenario.query, cfg)
        rows.append({
            "example": len(rows) + 1,
            "passenger_interests": ", ".join(scenario.passenger.interests) or "(none)",
            "passenger_conversation_preference": scenario.passenger.conversation_preference,
            "passenger_preferred_time": scenario.query.wanted_time.strftime("%H:%M"),
            "recommended_ride": f"{ride.origin} -> {ride.destination}, departs {ride.departure_time:%H:%M}",
            "driver_interests": ", ".join(ride.driver.interests) or "(none)",
            "match_score": result["score"],
            "explanation": " ".join(result["reasons"]),
            "rating_sensible_1_to_5": "",
            "rating_explanation_helpful_1_to_5": "",
        })
    return rows


# ---- Main ----------------------------------------------------------------------------------------


def run(quick: bool = False, out_dir: Path = DEFAULT_OUT, copy_to: Path | None = APP_STATIC,
        config_path: Path = ROOT / "config.json") -> dict:
    seed, params = load_config(config_path, quick)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    dataset = synthetic.generate(seed, params)
    prepared = methods.prepare(dataset)
    rankings = methods.rank_all(prepared, seed)
    frame = per_scenario_metrics(prepared, rankings)
    labels = {name: label for name, (label, _) in methods.method_table().items()}
    summaries = method_summaries(frame, params["bootstrap_resamples"], seed)
    tests = paired_tests(frame, labels)

    sweep = sensitivity.interests_sweep(prepared)
    vectors = sensitivity.weight_vectors(prepared, params["weight_vectors"], seed)
    stable = sensitivity.stability(prepared)
    missing = sensitivity.missing_data(dataset, seed)
    split = sensitivity.route_time_split(prepared)
    removed = [reason for p in prepared for _, reason in p.removed]

    frame.to_csv(out_dir / "per_scenario_metrics.csv", index=False)
    pd.DataFrame(sweep).to_csv(out_dir / "sensitivity_interests_weight.csv", index=False)
    pd.DataFrame(vectors["rows"]).to_csv(out_dir / "sensitivity_weight_vectors.csv", index=False)
    pd.DataFrame(stable["variants"]).to_csv(out_dir / "sensitivity_stability.csv", index=False)
    pd.DataFrame(missing).to_csv(out_dir / "sensitivity_missing_data.csv", index=False)
    pd.DataFrame(split).to_csv(out_dir / "sensitivity_route_time_split.csv", index=False)
    pd.DataFrame(survey_rows(prepared, params["survey_scenarios"])).to_csv(out_dir / "survey_scenarios.csv", index=False)

    chart_methods(summaries, out_dir / CHARTS["method_comparison"])
    chart_line(sweep, "interests_weight", ["ndcg5", "mrr"], ["NDCG@5", "MRR"],
               "Changing the interests weight (others rescaled)", "interests weight",
               out_dir / CHARTS["interests_sweep"], mark_x=methods.DEFAULT_WEIGHTS["interests"])
    chart_weight_vectors(vectors, out_dir / CHARTS["weight_vectors"])
    chart_line(missing, "hidden_share", ["engine_ndcg5", "baseline_ndcg5"], ["Engine NDCG@5", "Baseline NDCG@5"],
               "Hiding interests and education", "share of users hiding data",
               out_dir / CHARTS["missing_data"])
    chart_line(split, "split", ["ndcg5", "mrr"], ["NDCG@5", "MRR"], "Route factor: place vs time split",
               "MATCH_ROUTE_TIME_SPLIT (1 = place only)", out_dir / CHARTS["route_time_split"], mark_x=0.75)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": seed,
        "quick": quick,
        "params": params,
        "dataset": {
            "users": len(dataset.users), "rides": len(dataset.rides), "scenarios": len(dataset.scenarios),
            "scenarios_evaluated": int(frame["scenario"].nunique()) if not frame.empty else 0,
            "communities": params["communities"], "label_noise": params["label_noise"],
            "candidates_removed_by_hard_filters": {r: removed.count(r) for r in sorted(set(removed))},
        },
        "weights_default": methods.DEFAULT_WEIGHTS,
        "route_time_split_default": 0.75,
        "metrics": list(metrics.METRICS),
        "methods": summaries,
        "headline_methods": list(HEADLINE_METHODS),
        "tests": tests,
        "sensitivity": {
            "interests_sweep": sweep,
            "weight_vectors": {k: v for k, v in vectors.items() if k != "rows"},
            "stability": stable,
            "missing_data": missing,
            "route_time_split": split,
        },
        "charts": CHARTS,
        "note": "Results come from synthetic data. They are supporting evidence only and do not replace testing with real users.",
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    if copy_to is not None:
        copy_to = Path(copy_to)
        copy_to.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_dir / "summary.json", copy_to / "summary.json")
        for name in CHARTS.values():
            shutil.copy2(out_dir / name, copy_to / name)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate the Wnesny matching engine on synthetic data.")
    parser.add_argument("--quick", action="store_true", help="small sizes, finishes in a few seconds")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (default evaluation/results)")
    parser.add_argument("--no-copy", action="store_true", help="do not copy results to app/static/evaluation")
    args = parser.parse_args(argv)
    summary = run(quick=args.quick, out_dir=args.out, copy_to=None if args.no_copy else APP_STATIC)
    engine, baseline = summary["methods"]["engine"]["metrics"], summary["methods"]["baseline"]["metrics"]
    print(f"Seed {summary['seed']}, {summary['dataset']['scenarios_evaluated']} scenarios evaluated.")
    print(f"NDCG@5  engine {engine['ndcg@5']['mean']:.3f}  baseline {baseline['ndcg@5']['mean']:.3f}")
    print(f"MRR     engine {engine['mrr']['mean']:.3f}  baseline {baseline['mrr']['mean']:.3f}")
    for test in summary["tests"]:
        print("-", test["interpretation"])
    print(f"Results written to {args.out}")


if __name__ == "__main__":
    main()
