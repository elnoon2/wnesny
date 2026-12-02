"""Generate the synthetic Egyptian (Cairo and Giza) rideshare dataset.

    venv-analysis\\Scripts\\python -m simulation.generate_egypt [--size N] [--seed S]

Inputs: egypt_config.json (local assumptions), zones_cairo_giza.json (public points), reference/zone_routes.json
(OSRM road distances and durations, fetched once by routes.py), the Boston profile (boston_profile.json, optional:
without it the local weights are used alone) and app/config.py PRICING through app.services.pricing (the same formula
the booking flow uses).

Outputs in data/raw/: egypt_trips_full.csv, egypt_sample_1..4.csv, samples_manifest.json and
generation_summary.json. Every row is SYNTHETIC (is_synthetic = true): trips, times and fares are simulated.
No Boston row is mapped to an Egyptian trip; only shares and ratios from the profile shape the mix.
"""

import argparse
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.config import BaseConfig
from app.services import pricing
from simulation import paths

FIELDS = ["trip_id", "pickup_zone", "dropoff_zone", "pickup_lat", "pickup_lon", "dropoff_lat", "dropoff_lon",
          "requested_at", "distance_km", "duration_min", "ride_mode", "fare_egp", "pricing_version", "is_synthetic"]
EXTRA = ["pickup_point", "dropoff_point", "distance_band", "time_period"]
BBOX = {"lat": (29.75, 30.25), "lng": (30.80, 31.70)}


def load_inputs():
    config = json.loads(paths.CONFIG.read_text(encoding="utf-8"))
    matrix = json.loads(paths.ROUTE_MATRIX.read_text(encoding="utf-8"))
    profile_path = paths.DATA_CLEANED / "boston_profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.exists() else None
    return config, matrix, profile


def band_of(km: float, bands: dict) -> str:
    for name, (low, high) in bands.items():
        if low <= km < high:
            return name
    raise ValueError(km)


def period_of(hour: int, periods: dict) -> str:
    for name, (start, end) in periods.items():
        if (start <= hour < end) if start < end else (hour >= start or hour < end):
            return name
    raise ValueError(hour)


def boston_band_shares(profile: dict | None, bands: dict) -> dict | None:
    """Share of Boston quotes in each Egyptian distance band (from the profile's km histogram)."""
    if profile is None:
        return None
    shares = {name: 0.0 for name in bands}
    for item in profile["distance"]["histogram"]:
        middle = (item["from_km"] + item["to_km"]) / 2
        shares[band_of(middle, bands)] += item["share"]
    total = sum(shares.values())
    return {k: v / total for k, v in shares.items()}


def blend(local: dict, boston: dict | None, weight: float) -> dict:
    local_total = sum(local.values())
    local = {k: v / local_total for k, v in local.items()}
    if boston is None:
        return local
    mixed = {k: weight * boston.get(k, 0.0) + (1 - weight) * local[k] for k in local}
    total = sum(mixed.values())
    return {k: v / total for k, v in mixed.items()}


def truncated_normal(rng, sd, low, high, size):
    values = rng.normal(1.0, sd, size)
    for _ in range(100):
        bad = (values < low) | (values > high)
        if not bad.any():
            break
        values[bad] = rng.normal(1.0, sd, bad.sum())
    return np.clip(values, low, high)


def generate(config: dict, matrix: dict, profile: dict | None, size: int, seed: int) -> tuple[pd.DataFrame, dict]:
    rng = np.random.default_rng(seed)
    pricing_cfg = BaseConfig.PRICING
    bands = config["distance_bands_km"]
    points = {p["id"]: p for p in matrix["points"]}

    pairs = pd.DataFrame(matrix["routes"])
    pairs["km"] = pairs["distance_m"] / 1000
    pairs["band"] = pairs["km"].map(lambda km: band_of(km, bands))
    zone_weight = config["zone_weights"]
    pairs["weight"] = [zone_weight.get(points[a]["zone"], 1.0) * zone_weight.get(points[b]["zone"], 1.0)
                       for a, b in zip(pairs["from"], pairs["to"])]

    w = config["boston_blend_weight"]
    band_share = blend(config["local_band_weights"], boston_band_shares(profile, bands), w)
    available = set(pairs["band"])
    band_share = {k: v for k, v in band_share.items() if k in available}
    total = sum(band_share.values())
    band_share = {k: v / total for k, v in band_share.items()}

    boston_hours = ({int(h): s for h, s in profile["request_time"]["hour_share"].items()} if profile else None)
    hour_share = blend(dict(enumerate(config["local_hour_weights"])), boston_hours, w)
    dow_weights = np.array(config["local_dow_weights_monday_0"], dtype=float)

    band_names = list(band_share)
    chosen_bands = rng.choice(band_names, size=size, p=[band_share[b] for b in band_names])
    pair_index = np.empty(size, dtype=int)
    for band in band_names:
        mask = chosen_bands == band
        candidates = pairs.index[pairs["band"] == band].to_numpy()
        p = pairs.loc[candidates, "weight"].to_numpy()
        pair_index[mask] = rng.choice(candidates, size=mask.sum(), p=p / p.sum())

    tz = ZoneInfo(config["period"]["timezone"])
    start = datetime.fromisoformat(config["period"]["start"])
    days = np.array([start + timedelta(days=d) for d in range(config["period"]["days"])])
    day_p = np.array([dow_weights[d.weekday()] for d in days])
    chosen_days = rng.choice(len(days), size=size, p=day_p / day_p.sum())
    hours = rng.choice(24, size=size, p=[hour_share[h] for h in range(24)])
    minutes = rng.integers(0, 60, size=size)
    seconds = rng.integers(0, 60, size=size)

    mode_names = list(config["mode_weights"])
    mode_p = np.array([config["mode_weights"][m] for m in mode_names])
    modes = rng.choice(mode_names, size=size, p=mode_p / mode_p.sum())
    fare_noise = truncated_normal(rng, config["fare_noise"]["sd"], config["fare_noise"]["min"],
                                  config["fare_noise"]["max"], size)
    step = pricing_cfg["round_to_piasters"]

    rows = []
    for i in range(size):
        pair = pairs.loc[pair_index[i]]
        a, b = points[pair["from"]], points[pair["to"]]
        naive = days[chosen_days[i]].replace(hour=int(hours[i]), minute=int(minutes[i]), second=int(seconds[i]))
        when = naive.replace(tzinfo=tz)
        mode = str(modes[i])
        formula = pricing.breakdown(pair["distance_m"], pair["duration_s"], mode, naive, pricing_cfg)
        minimum = formula["minimum_piasters"]
        fare = max(minimum, int(round(formula["total_piasters"] * fare_noise[i] / step) * step))
        rows.append({
            "trip_id": f"EG-SYN-{i + 1:06d}",
            "pickup_zone": a["zone"], "dropoff_zone": b["zone"],
            "pickup_lat": a["lat"], "pickup_lon": a["lng"], "dropoff_lat": b["lat"], "dropoff_lon": b["lng"],
            "requested_at": when.isoformat(),
            "distance_km": round(pair["distance_m"] / 1000, 3),
            "duration_min": round(formula["expected_minutes"], 1),  # pre-booking estimate (OSRM x traffic factor)
            "ride_mode": mode,
            "fare_egp": fare / 100,
            "pricing_version": pricing_cfg["version"],
            "is_synthetic": True,
            "pickup_point": a["name"], "dropoff_point": b["name"],
            "distance_band": pair["band"],
            "time_period": period_of(int(hours[i]), config["time_periods"]),
        })
    frame = pd.DataFrame(rows, columns=FIELDS + EXTRA).sort_values("requested_at", kind="stable").reset_index(drop=True)
    info = {"band_share_target": band_share, "hour_share_target": hour_share}
    return frame, info


def validate(frame: pd.DataFrame) -> dict:
    """Raise AssertionError on any broken rule; return the checks that passed."""
    checks = {}
    assert frame["trip_id"].is_unique, "trip_id must be unique"
    checks["unique_trip_ids"] = True
    assert not frame[FIELDS].isna().any().any(), "required fields must not be empty"
    checks["required_fields_present"] = True
    for column in ("distance_km", "duration_min", "fare_egp"):
        assert (frame[column] > 0).all(), f"{column} must be positive"
    checks["positive_distance_duration_fare"] = True
    assert frame["distance_km"].between(0.3, 200).all(), "distance_km out of range (km expected)"
    assert frame["duration_min"].between(1, 600).all(), "duration_min out of range (minutes expected)"
    checks["units_plausible_km_min_egp"] = True
    for lat, lng in (("pickup_lat", "pickup_lon"), ("dropoff_lat", "dropoff_lon")):
        assert frame[lat].between(*BBOX["lat"]).all() and frame[lng].between(*BBOX["lng"]).all(), "outside Cairo/Giza"
    checks["coordinates_inside_cairo_giza"] = True
    assert ((frame["pickup_lat"] != frame["dropoff_lat"]) | (frame["pickup_lon"] != frame["dropoff_lon"])).all()
    checks["pickup_differs_from_dropoff"] = True
    offsets = frame["requested_at"].str[-6:]
    assert offsets.isin(["+02:00", "+03:00"]).all(), "requested_at must carry the Africa/Cairo offset"
    checks["africa_cairo_offsets"] = sorted(offsets.unique().tolist())
    assert frame["is_synthetic"].all()
    checks["all_marked_synthetic"] = True
    return checks


def make_samples(frame: pd.DataFrame, count: int, rows_per_sample: int, seed: int) -> tuple[list[pd.DataFrame], dict]:
    """Four non-overlapping samples spread across distance bands, time periods and pickup zones.

    Method: stratify by (distance_band, time_period). Inside each stratum, shuffle with the seed, then order rows so
    pickup zones alternate (the k-th row of every zone comes before the (k+1)-th of any zone). Deal the ordered rows
    round-robin to the samples, up to an equal quota per stratum. A row goes to at most one sample.
    """
    rng = np.random.default_rng(seed + 1)
    strata = frame.groupby(["distance_band", "time_period"]).groups
    quota = max(1, rows_per_sample // len(strata))
    buckets = [[] for _ in range(count)]
    for key in sorted(strata):
        part = frame.loc[strata[key]].sample(frac=1.0, random_state=int(rng.integers(0, 2**31 - 1)))
        part = part.assign(_rank=part.groupby("pickup_zone").cumcount()).sort_values("_rank", kind="stable")
        ids = part.index.tolist()[: quota * count]
        for position, index in enumerate(ids):
            buckets[position % count].append(index)
    samples = [frame.loc[sorted(b)].copy() for b in buckets]
    all_ids = [tid for s in samples for tid in s["trip_id"]]
    assert len(all_ids) == len(set(all_ids)), "samples must not overlap"
    manifest = {
        "method": make_samples.__doc__.strip().split("\n\n")[1].replace("\n    ", " "),
        "quota_per_stratum": quota,
        "strata": len(strata),
        "non_overlapping": True,
        "samples": [{
            "file": f"egypt_sample_{n + 1}.csv", "rows": int(len(s)),
            "distance_bands": {k: int(v) for k, v in s["distance_band"].value_counts().sort_index().items()},
            "time_periods": {k: int(v) for k, v in s["time_period"].value_counts().sort_index().items()},
            "pickup_zones_covered": int(s["pickup_zone"].nunique()),
            "dropoff_zones_covered": int(s["dropoff_zone"].nunique()),
            "ride_modes": {k: int(v) for k, v in s["ride_mode"].value_counts().sort_index().items()},
        } for n, s in enumerate(samples)],
    }
    return samples, manifest


def summarize(frame: pd.DataFrame, info: dict, checks: dict, matrix: dict, seed: int) -> dict:
    by_mode = frame.groupby("ride_mode")
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "synthetic": True,
        "note": "SYNTHETIC trips and fares for Cairo and Giza. Not real Egyptian prices or demand.",
        "seed": seed,
        "rows": int(len(frame)),
        "unique_od_pairs": int(frame.groupby(["pickup_point", "dropoff_point"]).ngroups),
        "routed_pairs_available": len(matrix["routes"]),
        "route_source": matrix["source"],
        "route_retrieved": matrix["retrieved"],
        "pricing_version": BaseConfig.PRICING["version"],
        "distance_km": {f"p{p}": round(float(frame["distance_km"].quantile(p / 100)), 2) for p in (5, 25, 50, 75, 95)},
        "duration_min": {f"p{p}": round(float(frame["duration_min"].quantile(p / 100)), 1) for p in (5, 25, 50, 75, 95)},
        "fare_egp_median_by_mode": {m: float(g["fare_egp"].median()) for m, g in by_mode},
        "rows_by_band": {k: int(v) for k, v in frame["distance_band"].value_counts().sort_index().items()},
        "rows_by_period": {k: int(v) for k, v in frame["time_period"].value_counts().sort_index().items()},
        "rows_by_mode": {k: int(v) for k, v in frame["ride_mode"].value_counts().sort_index().items()},
        "band_share_target": {k: round(v, 4) for k, v in info["band_share_target"].items()},
        "validation": checks,
    }


def main(argv=None) -> None:
    config, matrix, profile = load_inputs()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--size", type=int, default=config["size"])
    parser.add_argument("--seed", type=int, default=config["seed"])
    parser.add_argument("--out", default=str(paths.DATA_RAW))
    args = parser.parse_args(argv)
    out = paths.DATA_RAW if args.out == str(paths.DATA_RAW) else __import__("pathlib").Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if profile is None:
        print("Note: boston_profile.json not found; using the local weights alone (run profile_boston first).")

    frame, info = generate(config, matrix, profile, args.size, args.seed)
    checks = validate(frame)
    frame.to_csv(out / "egypt_trips_full.csv", index=False)
    samples, manifest = make_samples(frame, config["samples"]["count"], config["samples"]["rows_per_sample"], args.seed)
    for n, sample in enumerate(samples):
        sample.to_csv(out / f"egypt_sample_{n + 1}.csv", index=False)
    (out / "samples_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    summary = summarize(frame, info, checks, matrix, args.seed)
    summary["samples"] = [{"file": s["file"], "rows": s["rows"]} for s in manifest["samples"]]
    (out / "generation_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"{len(frame):,} synthetic trips ({summary['unique_od_pairs']} OD pairs) -> {out / 'egypt_trips_full.csv'}")
    print("Samples:", ", ".join(f"{s['file']} ({s['rows']} rows)" for s in manifest["samples"]))
    print("Median fare by mode (EGP):", summary["fare_egp_median_by_mode"])


if __name__ == "__main__":
    main()
