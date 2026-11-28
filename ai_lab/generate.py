"""Generate the simulated training data for the Naive Bayes model.

    venv-analysis\\Scripts\\python -m ai_lab.generate            # the real run, writes ai_lab/data/
    venv-analysis\\Scripts\\python -m ai_lab.generate --quick    # small, for a fast look

Steps (each in its own module):
1. world.py: people (with hidden community and hidden effects), corridors, rides, requests. People are put in
   train, validation or test BEFORE anything else, so no person crosses splits.
2. candidates.py: the feasible rides of each rider, from the app's real constraints (app/ai/constraints.py).
3. outcome.py: the true latent satisfaction and the rating, from the TRUE values.
4. here: masking (what the model may see), then two files written separately:
   pairs.csv (identifiers, split, masked evidence, outcome, analysis-only columns) and
   hidden_truth.csv (the true values and hidden effects).

Fully deterministic: one seed, one fixed anchor day, no clock, no network. Each stage gets its own random stream
(seed, stage number), so changing one stage does not reshuffle the others.
"""

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ai_lab import dictionary
from ai_lab.candidates import find_candidates
from ai_lab.config import Config
from ai_lab.outcome import (CONVERSATION_MATCH, calibrate_intercept, conversation_pair, education_match, jaccard,
                            latent_without_intercept, ratings)
from ai_lab.world import choose_corridors, hubs_of, is_peak, make_people, make_requests, make_rides
from app.ai import constraints as c
from app.ai.travel_time import TravelTimeModel

DATA_DIR = Path(__file__).resolve().parent / "data"
SPLIT_ORDER = {"train": 0, "validation": 1, "test": 2}
# One random stream per stage: (seed, stage number).
STAGE = {"drivers": 1, "riders": 2, "corridors": 3, "rides": 4, "requests": 5, "candidates": 6, "noise": 7,
         "hiding": 8}


def rng_for(cfg: Config, stage: str) -> np.random.Generator:
    return np.random.default_rng([cfg.seed, STAGE[stage]])


def load_model() -> TravelTimeModel:
    """The v2 travel-time model (66 stored points), the same one the app's constraints use."""
    return TravelTimeModel.from_files()


def pair_rows(kept: list, drivers: pd.DataFrame, riders: pd.DataFrame, hides: dict, model: TravelTimeModel,
              cfg: Config) -> pd.DataFrame:
    """One row per feasible pair with BOTH the true values and the masked (observed) values."""
    driver_by_id = {d.person_id: d for d in drivers.itertuples()}
    rider_by_id = {r.person_id: r for r in riders.itertuples()}
    rows = []
    for req, ride, report, plan in kept:
        rider, driver = rider_by_id[req.rider_id], driver_by_id[ride.driver_id]
        shared = len(set(rider.interests) & set(driver.interests))
        conversation = conversation_pair(rider.conversation, driver.conversation)
        education_true = education_match(rider, driver)
        hidden_interests = hides[req.rider_id]
        education_seen = rider.education_public and driver.education_public
        rows.append({
            "pair_id": f"{req.rider_id}|{ride.ride_id}", "scenario_id": req.rider_id, "rider_id": req.rider_id,
            "driver_id": ride.driver_id, "ride_id": ride.ride_id, "split": req.split,
            # Masked evidence: hidden means missing (None), never 0.
            "shared_interest_count": None if hidden_interests else shared,
            "jaccard": None if hidden_interests else jaccard(rider.interests, driver.interests),
            "detour_min": report.detour_min, "arrival_gap_min": report.gap_min,
            "arrival_gap_abs_min": abs(report.gap_min), "peak_flag": int(is_peak(report.arrival, cfg)),
            "hour_of_day": report.arrival.hour, "conversation_pair": conversation,
            "education_match": education_true if education_seen else None,
            "ride_distance_km": model.km(plan.b_id, plan.c_id),
            "interests_hidden": int(hidden_interests), "education_hidden": int(not education_seen),
            "driver_to_pickup_min": plan.ab_min, "snap_max_km": max(report.snap_km.values()),
            "rider_gender": rider.gender, "driver_gender": driver.gender,
            "rider_same_gender_only": int(rider.same_gender_only),
            "driver_same_gender_only": int(driver.same_gender_only),
            "rider_conversation": rider.conversation, "driver_conversation": driver.conversation,
            "rider_interests_shown": "" if hidden_interests else ";".join(rider.interests),
            "driver_interests": ";".join(driver.interests),
            "departure_time": ride.departure.isoformat(timespec="seconds"),
            "wanted_time": req.wanted.isoformat(timespec="seconds"),
            "arrival_time": report.arrival.isoformat(timespec="seconds"),
            "origin_lat": ride.origin[0], "origin_lng": ride.origin[1],
            "destination_lat": ride.destination[0], "destination_lng": ride.destination[1],
            "pickup_lat": req.pickup[0], "pickup_lng": req.pickup[1],
            "dropoff_lat": req.dropoff[0], "dropoff_lng": req.dropoff[1],
            # True values (only for hidden_truth.csv and the outcome).
            "true_jaccard": jaccard(rider.interests, driver.interests), "true_shared_count": shared,
            "true_education_match": education_true, "conversation_match": CONVERSATION_MATCH[conversation],
            "both_talkative": int(rider.conversation == driver.conversation == "talkative"),
            "rider_community": rider.community, "driver_community": driver.community,
            "driver_effect": driver.effect, "rider_effect": rider.effect,
        })
    frame = pd.DataFrame(rows)
    frame["split_rank"] = frame["split"].map(SPLIT_ORDER)
    return frame.sort_values(["split_rank", "scenario_id", "ride_id"]).drop(columns="split_rank").reset_index(drop=True)


def add_outcome(frame: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Draw the noise, calibrate b0, compute u, the rating and good. Uses only TRUE columns."""
    frame = frame.copy()
    frame["noise"] = rng_for(cfg, "noise").normal(0.0, cfg.coef("noise_sd"), len(frame))
    partial = latent_without_intercept(frame, cfg)
    b0 = calibrate_intercept(partial, cfg)
    frame["b0"] = b0
    frame["latent_u"] = b0 + partial
    frame["rating"] = ratings(frame["latent_u"].to_numpy(), cfg)
    frame["good"] = (frame["rating"] >= 4).astype(int)
    return frame


INTEGER_COLUMNS = ("shared_interest_count", "education_match", "true_shared_count", "true_education_match")


def to_csv_text(frame: pd.DataFrame, columns: list[str]) -> str:
    """The exact CSV text: fixed column order, floats rounded to 4 decimals (coordinates keep their 5, so the
    exported places re-check exactly), missing values empty, '\\n' endings."""
    out = frame[columns].copy()
    for name in columns:
        if name in INTEGER_COLUMNS:
            out[name] = out[name].astype("Int64")
        elif pd.api.types.is_float_dtype(out[name]):
            out[name] = out[name].round(5 if name.endswith(("_lat", "_lng")) else 4)
    return out.to_csv(index=False, lineterminator="\n")


def summary(frame: pd.DataFrame, stats, drivers: pd.DataFrame, riders: pd.DataFrame, cfg: Config) -> dict:
    """Counts and rates for the report. Run time is added by main (it is the only non-deterministic number)."""
    per_split = {}
    for split in SPLIT_ORDER:
        part = frame[frame["split"] == split]
        per_split[split] = {
            "rows": int(len(part)), "scenarios": int(part["scenario_id"].nunique()),
            "drivers_in_pairs": int(part["driver_id"].nunique()), "riders_in_pairs": int(part["rider_id"].nunique()),
            "drivers_assigned": int((drivers["split"] == split).sum()),
            "riders_assigned": int((riders["split"] == split).sum()),
            "positive_rate": round(float(part["good"].mean()), 4) if len(part) else None,
        }
    per_scenario = frame.groupby("scenario_id").size()
    return {
        "config": cfg.as_dict(), "rows": int(len(frame)), "b0": round(float(frame["b0"].iloc[0]), 4),
        "positive_rate": round(float(frame["good"].mean()), 4),
        "rating_distribution": {int(k): int(v) for k, v in frame["rating"].value_counts().sort_index().items()},
        "per_split": per_split,
        "candidates_per_scenario": {"min": int(per_scenario.min()), "median": float(per_scenario.median()),
                                    "max": int(per_scenario.max())},
        "search": {"riders_total": stats.riders_total, "riders_dropped_fewer_than_min": stats.riders_dropped,
                   "riders_capped_at_max": stats.riders_capped, "pairs_in_time_window": stats.pairs_in_time_window,
                   "refused_by_first_failed_constraint": dict(sorted(stats.refused_by.items())),
                   "feasible_pairs_kept": stats.feasible_pairs},
    }


def generate(cfg: Config) -> tuple[pd.DataFrame, dict]:
    """Build the full table (true and observed columns) and its summary. Writes nothing."""
    model = load_model()
    drivers = make_people(rng_for(cfg, "drivers"), cfg.n_drivers, "D", cfg.coef("driver_effect_sd"), cfg)
    riders = make_people(rng_for(cfg, "riders"), cfg.n_riders, "R", cfg.coef("rider_effect_sd"), cfg)
    hiding = rng_for(cfg, "hiding").random(len(riders)) < cfg.hide_interests_rate
    hides = dict(zip(riders["person_id"], hiding.tolist()))
    corridors = choose_corridors(rng_for(cfg, "corridors"), hubs_of(model), cfg)
    rides = make_rides(rng_for(cfg, "rides"), drivers, corridors, cfg)
    requests = make_requests(rng_for(cfg, "requests"), riders, rides, cfg)
    limits = c.Limits(now=datetime.combine(cfg.anchor_monday, datetime.min.time()), max_snap_km=cfg.max_snap_km)
    kept, stats = find_candidates(rng_for(cfg, "candidates"), rides, requests, drivers, riders, model, limits, cfg)
    frame = add_outcome(pair_rows(kept, drivers, riders, hides, model, cfg), cfg)
    return frame, summary(frame, stats, drivers, riders, cfg)


def write_outputs(frame: pd.DataFrame, info: dict, out_dir: Path, with_dictionary: bool = True) -> dict:
    """pairs.csv and hidden_truth.csv (separate on purpose), the summary, and (by default) the data dictionary."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"pairs": out_dir / "pairs.csv", "hidden_truth": out_dir / "hidden_truth.csv",
             "summary": out_dir / "generation_summary.json"}
    paths["pairs"].write_text(to_csv_text(frame, dictionary.PAIRS_COLUMNS), encoding="utf-8", newline="\n")
    paths["hidden_truth"].write_text(to_csv_text(frame, dictionary.HIDDEN_COLUMNS), encoding="utf-8", newline="\n")
    paths["summary"].write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8", newline="\n")
    if with_dictionary:
        dictionary.write_dictionary()
    return paths


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate the simulated training data (ai_lab/data/).")
    parser.add_argument("--quick", action="store_true", help="small sizes")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=DATA_DIR)
    args = parser.parse_args(argv)
    cfg = Config.quick(args.seed) if args.quick else Config().with_seed(args.seed)
    started = time.perf_counter()
    frame, info = generate(cfg)
    info["run_seconds"] = round(time.perf_counter() - started, 1)
    paths = write_outputs(frame, info, args.out)
    low, high = cfg.positive_rate_range
    print(f"{info['rows']} pairs, positive rate {info['positive_rate']} (range {low} to {high}), "
          f"{info['search']['riders_dropped_fewer_than_min']} riders dropped, {info['run_seconds']} s")
    for name, path in paths.items():
        print(f"  {name}: {path} ({path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
