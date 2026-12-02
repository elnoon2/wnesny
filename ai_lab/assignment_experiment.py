"""Batch-assignment experiment, protocol v1.2 section 6.

    venv-analysis\\Scripts\\python -m ai_lab.assignment_experiment            # development run on VALIDATION

Batches: riders grouped by the hour of their wanted time; from the largest batch, 10 seeded instances for each size
5, 10, 20, 40 and 80 riders (fewer if the batch is smaller). Riders are unique inside an instance and repeat across
instances. Candidates = the rows of pairs.csv, weights = the RAW Naive Bayes probabilities, node limit 100,000.
The same functions serve the final run on the test split (ai_lab/final_run.py); this module never opens it.
Run times are measured here with time.perf_counter, never inside the solver.
"""

import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ai_lab import assignment, calibration, metrics, model_config as mc
from ai_lab import naive_bayes as nb
from app.ai import constraints as c
from app.ai import csp
from app.ai import naive_bayes as app_nb
from app.ai.travel_time import TravelTimeModel

RESULTS_DIR = Path(__file__).resolve().parent / "results"
SIZES = (5, 10, 20, 40, 80)
INSTANCES_PER_SIZE = 10
NODE_LIMIT = 100_000
DEVELOPMENT = "development result on the validation split, not a final claim"
PREREGISTERED = ("solver", "greedy", "random")
DESCRIPTIVE = ("nearest_driver", "independent_top_choice")


# ---- Building instances -----------------------------------------------------------------------------------------


def trip_ends(rows: pd.DataFrame) -> pd.Series:
    """The driver's new-trip end (arrival at D) of every row, from the real constraints and travel-time model."""
    model = TravelTimeModel.from_files()
    limits = c.Limits(now=datetime(2026, 12, 7))
    ends = []
    for row in rows.itertuples():
        offer = c.RideOffer(id=row.ride_id, driver_id=row.driver_id, origin=(row.origin_lat, row.origin_lng),
                            destination=(row.destination_lat, row.destination_lng),
                            departure=datetime.fromisoformat(row.departure_time))
        request = c.RideRequest(rider_id=row.rider_id, pickup=(row.pickup_lat, row.pickup_lng),
                                dropoff=(row.dropoff_lat, row.dropoff_lng))
        plan = c.plan_trip(offer, request, model, limits)[0]
        ends.append(c.driver_interval(plan, offer)[1])
    return pd.Series(ends, index=rows.index)


def largest_batch(rows: pd.DataFrame) -> tuple[int, list]:
    """(hour, sorted rider ids) of the hour with the most riders; ties go to the earlier hour."""
    hours = pd.to_datetime(rows.groupby("rider_id")["wanted_time"].first()).dt.hour
    counts = hours.value_counts()
    hour = int(min(h for h in counts.index if counts[h] == counts.max()))
    return hour, sorted(hours[hours == hour].index)


def build_instance(rows: pd.DataFrame, riders: list, weight: str = "probability") -> csp.Instance:
    part = rows[rows["rider_id"].isin(riders)]
    candidates = {r: [] for r in riders}
    for row in part.itertuples():
        candidates[row.rider_id].append(csp.Candidate(
            row.rider_id, row.ride_id, row.driver_id, float(getattr(row, weight)),
            datetime.fromisoformat(row.departure_time), row.trip_end, float(row.driver_to_pickup_min)))
    return csp.Instance(tuple(sorted(riders)), {r: tuple(v) for r, v in candidates.items()})


def instance_plan(batch_riders: list, sizes: tuple = SIZES) -> list:
    """(size, index, riders) for every instance: seeded with (2026, size, index), riders drawn without replacement.
    sizes is always the pre-registered SIZES, except in the dry-run TEST of the final script (smaller, for speed)."""
    plan = []
    for size in sizes:
        real = min(size, len(batch_riders))
        for index in range(INSTANCES_PER_SIZE):
            rng = np.random.default_rng([mc.SEED, size, index])
            plan.append((size, index, sorted(rng.choice(batch_riders, size=real, replace=False).tolist())))
    return plan


# ---- Running the methods ----------------------------------------------------------------------------------------


def timed(function, *args):
    started = time.perf_counter()
    result = function(*args)
    return result, time.perf_counter() - started


def run_methods(inst: csp.Instance, seed: int) -> dict:
    """Every method on one instance: its assignment, score, violations and run time."""
    out = {}
    solution, seconds = timed(csp.solve, inst, NODE_LIMIT)
    out["solver"] = {"assignment": solution.assignment, "seconds": seconds, "nodes": solution.nodes_visited,
                     "optimal": solution.optimal}
    for name, function, args in (("greedy", csp.greedy, (inst,)),
                                 ("random", assignment.random_assignment, (inst, seed)),
                                 ("nearest_driver", assignment.nearest_driver, (inst,)),
                                 ("independent_top_choice", assignment.independent_top_choice, (inst,))):
        result, seconds = timed(function, *args)
        out[name] = {"assignment": result, "seconds": seconds}
    relaxed, seconds = timed(assignment.hungarian, inst)
    if not assignment.has_same_driver_pairs(inst):
        out["hungarian"] = {"assignment": relaxed, "seconds": seconds}
    for record in out.values():
        record["matched"], record["total_probability"] = csp.score(record["assignment"])
        record["violations"] = csp.violations(record["assignment"], inst)
    # Descriptive upper bound (not pre-registered): the Hungarian optimum WITHOUT the same-driver overlap rule solves
    # a relaxed problem, so no feasible assignment can beat it. It brackets the solver's gap where the limit is hit.
    out["solver"]["bound_matched"], out["solver"]["bound_probability"] = csp.score(relaxed)
    return out


def instance_rows(rows: pd.DataFrame, plan: list) -> tuple[pd.DataFrame, list]:
    records, raw = [], []
    for size, index, riders in plan:
        inst = build_instance(rows, riders)
        results = run_methods(inst, mc.SEED + index)
        raw.append((size, index, riders, results))
        hung = results.get("hungarian")
        for method, r in results.items():
            records.append({"size": size, "instance": index, "riders": len(riders), "method": method,
                            "matched": r["matched"], "matched_rate": r["matched"] / len(riders),
                            "total_probability": r["total_probability"], "violations": r["violations"],
                            "seconds": r["seconds"], "nodes": r.get("nodes"), "optimal": r.get("optimal"),
                            "hungarian_applies": hung is not None,
                            "equals_hungarian": None if hung is None else bool(
                                r["matched"] == hung["matched"]
                                and abs(r["total_probability"] - hung["total_probability"]) < 1e-9),
                            "gap_to_hungarian": None if hung is None else
                            hung["total_probability"] - r["total_probability"],
                            "bound_matched_gap": None if method != "solver" else r["bound_matched"] - r["matched"],
                            "bound_probability_gap": None if method != "solver" else
                            r["bound_probability"] - r["total_probability"]})
    return pd.DataFrame(records), raw


# ---- Summaries --------------------------------------------------------------------------------------------------


def summarise(table: pd.DataFrame) -> pd.DataFrame:
    """Per size and method: means with 95% bootstrap intervals over the instances (seeded), run-time median and
    95th percentile, and for the solver the share of instances that hit the node limit."""
    rows = []
    for (size, method), part in table.groupby(["size", "method"], sort=True):
        indices = metrics.bootstrap_indices(len(part), mc.BOOTSTRAP_RESAMPLES, mc.SEED)
        entry = {"size": size, "method": method, "instances": len(part), "riders": int(part["riders"].iloc[0]),
                 "violations_total": int(part["violations"].sum()),
                 "seconds_median": float(part["seconds"].median()),
                 "seconds_p95": float(np.percentile(part["seconds"], 95))}
        for metric in ("matched_rate", "total_probability"):
            mean, low, high = metrics.bootstrap_mean_ci(part[metric].to_numpy(), indices)
            entry.update({metric: mean, f"{metric}_low": low, f"{metric}_high": high})
        if method == "solver":
            entry["limit_hit_share"] = float((~part["optimal"].astype(bool)).mean())
            entry["nodes_median"] = float(part["nodes"].median())
            entry["nodes_max"] = int(part["nodes"].max())
            entry["relaxation_matched_gap_max"] = int(part["bound_matched_gap"].max())
            entry["relaxation_probability_gap_mean"] = float(part["bound_probability_gap"].mean())
        applies = part["hungarian_applies"]
        entry["hungarian_applies"] = int(applies.sum())
        if applies.any():
            entry["equals_hungarian"] = int(part.loc[applies, "equals_hungarian"].sum())
            entry["max_gap_to_hungarian"] = float(part.loc[applies, "gap_to_hungarian"].max())
        entry["label"] = ("pre-registered" if method in PREREGISTERED else
                          "descriptive" if method in DESCRIPTIVE else "reference")
        rows.append(entry)
    return pd.DataFrame(rows)


def platt_sensitivity(rows: pd.DataFrame, plan: list, raw: list, a: float, b: float) -> dict:
    """Exploratory (v1.2): rerun the solver with Platt probabilities and count changed assignments."""
    rows = rows.assign(platt=calibration.apply_platt(rows["log_odds"].to_numpy(), a, b))
    changed_instances, changed_riders, total_riders = 0, 0, 0
    for (size, index, riders), (_, _, _, results) in zip(plan, raw):
        new = csp.solve(build_instance(rows, riders, weight="platt"), NODE_LIMIT).assignment
        old = results["solver"]["assignment"]
        diff = sum((new[r].ride_id if new[r] else None) != (old[r].ride_id if old[r] else None) for r in riders)
        changed_instances += diff > 0
        changed_riders += diff
        total_riders += len(riders)
    return {"platt_a": a, "platt_b": b, "instances": len(plan), "instances_changed": int(changed_instances),
            "riders_changed": int(changed_riders), "riders_total": int(total_riders)}


def runtime_chart(summary: pd.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figure, axis = plt.subplots(figsize=(6, 4))
    for method in ("solver", "hungarian", "greedy"):
        part = summary[summary["method"] == method]
        if len(part):
            axis.plot(part["riders"], part["seconds_median"] * 1000, marker="o", label=method)
    axis.set_xlabel("riders in the instance")
    axis.set_ylabel("median run time (ms, log scale)")
    axis.set_yscale("log")
    axis.set_title("Run time versus batch size")
    axis.legend()
    figure.tight_layout()
    figure.savefig(path, dpi=120)
    plt.close(figure)


def run(rows: pd.DataFrame, params: dict, platt: dict, label: str, results_dir: Path, sizes: tuple = SIZES) -> dict:
    """The whole experiment on one split's rows; writes assignment_<split>.json/.csv and the chart."""
    scored = nb.score_frame(params, rows)
    rows = rows.assign(probability=scored["probability"], log_odds=scored["log_odds"])
    hour, batch = largest_batch(rows)
    rows = rows[rows["rider_id"].isin(batch)].copy()
    rows["trip_end"] = trip_ends(rows)
    plan = instance_plan(batch, sizes)
    table, raw = instance_rows(rows, plan)
    summary = summarise(table)
    split = label.split()[0]
    results = {
        "label": label, "protocol_version": "1.2", "node_limit": NODE_LIMIT, "weights": "raw Naive Bayes",
        "batch_hour": hour, "unique_riders_in_batch": len(batch),
        "riders_appearing_in_any_instance": len({r for _, _, riders in plan for r in riders}),
        "sizes": {str(size): min(size, len(batch)) for size in sizes}, "instances_per_size": INSTANCES_PER_SIZE,
        "summary": summary.to_dict("records"),
        "platt_sensitivity": platt_sensitivity(rows, plan, raw, platt["a"], platt["b"]),
        "confirmed_trips": "none in the simulated data (no driver has a confirmed booking yet)",
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / f"assignment_{split}.json").write_text(json.dumps(results, indent=1, default=float) + "\n",
                                                           encoding="utf-8", newline="\n")
    table.to_csv(results_dir / f"assignment_{split}_instances.csv", index=False, lineterminator="\n")
    runtime_chart(summary, results_dir / f"assignment_{split}_runtime.png")
    return results


def main() -> int:
    from ai_lab.splits import load_validation
    analysis = json.loads((RESULTS_DIR / "validation_analysis.json").read_text(encoding="utf-8"))
    platt = analysis["calibration"]["platt_final_for_test_run"]
    results = run(load_validation(), app_nb.load_params(), platt, "validation " + DEVELOPMENT, RESULTS_DIR)
    print(json.dumps({k: results[k] for k in ("batch_hour", "unique_riders_in_batch", "sizes", "platt_sensitivity")},
                     indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
