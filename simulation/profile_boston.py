"""Clean and profile the Boston rideshare dataset (Kaggle "Uber and Lyft Dataset Boston, MA", rideshare_kaggle.csv).

    venv-analysis\\Scripts\\python -m simulation.profile_boston --csv PATH\\rideshare_kaggle.csv

Writes data/cleaned/boston_profile.json (read by the Egyptian generator) and boston_cleaning.md
(the cleaning rules with the row count after every stage). Only statistical PATTERNS leave this script: shares,
percentiles and fitted relative ratios. No Boston row, fare or ID is copied into the Egyptian dataset.

What the source actually is (checked while writing this script, see the README):
- Each row is a price QUOTE that a script collected every few minutes for 72 fixed origin-destination pairs between
  12 Boston neighbourhoods (late Nov to mid Dec 2018). It is not a log of real trips, so its hour-of-day profile is
  the collection schedule, not rider demand.
- The `hour`, `day` and `datetime` columns are UTC (they equal the UTC hour of `timestamp` in 100% of rows). Local
  time is derived here from `timestamp` with the America/New_York zone.
- `distance` is in miles; it is converted to kilometres.
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from simulation import paths

KEEP = ["id", "timestamp", "source", "destination", "cab_type", "product_id", "name", "price", "distance",
        "surge_multiplier"]
REQUIRED = ["id", "timestamp", "source", "destination", "cab_type", "name", "price", "distance"]
MILE_KM = 1.609344
LOCAL_TZ = "America/New_York"
# A plausible collection window guard (the data covers 2018-11-26..2018-12-18). Anything outside 2018 is invalid.
VALID_FROM, VALID_TO = pd.Timestamp("2018-01-01", tz="UTC"), pd.Timestamp("2019-01-01", tz="UTC")
# Comparable service categories across the two providers (product names as they appear in the CSV).
CATEGORY = {
    "Shared": "shared", "UberPool": "shared",
    "Lyft": "standard", "UberX": "standard", "WAV": "standard",
    "Lyft XL": "xl", "UberXL": "xl",
    "Lux": "premium", "Black": "premium",
    "Lux Black": "premium_plus", "Lux Black XL": "premium_plus", "Black SUV": "premium_plus",
}
# The same offer recorded twice under a different id: same moment, same pair, same product, same numbers.
OFFER_KEY = ["timestamp", "source", "destination", "product_id", "price", "distance", "surge_multiplier"]
PERCENTILES = [5, 10, 25, 50, 75, 90, 95]
DISTANCE_BINS_KM = [0, 1, 2, 3, 4, 5, 6, 8, 10, 13]


def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Apply the cleaning rules in order and record the row count after each one."""
    stages = [{"stage": "raw rows read (12 needed columns)", "rows": len(raw)}]
    df = raw.dropna(subset=REQUIRED)
    stages.append({"stage": "drop rows missing a required value (price is empty for every 'Taxi' row)", "rows": len(df)})

    ts = pd.to_datetime(df["timestamp"], unit="s", utc=True, errors="coerce")
    df = df[ts.notna() & (ts >= VALID_FROM) & (ts < VALID_TO)].copy()
    stages.append({"stage": "drop invalid timestamps (not parseable or outside 2018)", "rows": len(df)})

    df = df[(df["price"] > 0) & (df["distance"] > 0)]
    stages.append({"stage": "drop non-positive prices or distances", "rows": len(df)})

    df = df[df["name"].isin(CATEGORY)]
    stages.append({"stage": "keep products with a comparable service category", "rows": len(df)})

    df = df.drop_duplicates()
    stages.append({"stage": "drop exact duplicate rows", "rows": len(df)})

    df = df.drop_duplicates(subset=["id"], keep="first")
    stages.append({"stage": "drop repeated ids (keep the first)", "rows": len(df)})

    df = df.drop_duplicates(subset=OFFER_KEY, keep="first")
    stages.append({"stage": "drop duplicate offers under different ids (" + ", ".join(OFFER_KEY) + ")", "rows": len(df)})

    df = df.copy()
    df["category"] = df["name"].map(CATEGORY)
    df["distance_km"] = df["distance"] * MILE_KM
    local = pd.to_datetime(df["timestamp"], unit="s", utc=True).dt.tz_convert(LOCAL_TZ)
    df["local_hour"] = local.dt.hour
    df["local_dow"] = local.dt.dayofweek  # Monday = 0
    return df, stages


def _pct(series: pd.Series) -> dict:
    return {f"p{p}": round(float(np.percentile(series, p)), 3) for p in PERCENTILES}


def distance_profile(df: pd.DataFrame) -> dict:
    trips = df.drop_duplicates(subset=["source", "destination"])  # one row per pair: the pair's road distance
    hist = pd.cut(df["distance_km"], DISTANCE_BINS_KM, right=False).value_counts(normalize=True).sort_index()
    return {
        "unit": "km",
        "all_quotes": _pct(df["distance_km"]),
        "per_pair": _pct(trips["distance_km"]),
        "pairs": int(len(trips)),
        "histogram": [{"from_km": float(i.left), "to_km": float(i.right), "share": round(float(s), 4)}
                      for i, s in hist.items()],
    }


def time_profile(df: pd.DataFrame) -> dict:
    hours = df["local_hour"].value_counts(normalize=True).sort_index()
    days = df["local_dow"].value_counts(normalize=True).sort_index()
    uniform = 1 / 24
    return {
        "timezone": LOCAL_TZ,
        "hour_share": {int(h): round(float(s), 4) for h, s in hours.items()},
        "dow_share_monday_0": {int(d): round(float(s), 4) for d, s in days.items()},
        "max_abs_deviation_from_uniform_hour": round(float((hours - uniform).abs().max()), 4),
        "note": "Quotes were collected on a schedule, so this mostly reflects the collection script, not demand.",
    }


def fare_profile(df: pd.DataFrame) -> dict:
    """Median (quantile 0.5) regression price ~ a + b*km per category on unsurged quotes, plus medians per
    distance bin, the residual spread, and how surge relates to price."""
    base = df[df["surge_multiplier"] == 1.0]
    out = {"method": "median regression (statsmodels QuantReg, q=0.5) of price_usd on distance_km, surge = 1 only",
           "categories": {}}
    for category, part in base.groupby("category"):
        fit = smf.quantreg("price ~ distance_km", part).fit(q=0.5)
        a, b = float(fit.params["Intercept"]), float(fit.params["distance_km"])
        ratio = part["price"] / (a + b * part["distance_km"])
        bins = pd.cut(part["distance_km"], DISTANCE_BINS_KM, right=False)
        medians = part.groupby(bins, observed=True)["price"].median()
        out["categories"][category] = {
            "rows": int(len(part)),
            "intercept_usd": round(a, 3), "per_km_usd": round(b, 3),
            "price_at_3km_usd": round(a + 3 * b, 3),
            "residual_ratio": {"p5": round(float(ratio.quantile(0.05)), 3), "p25": round(float(ratio.quantile(0.25)), 3),
                               "p50": round(float(ratio.quantile(0.5)), 3), "p75": round(float(ratio.quantile(0.75)), 3),
                               "p95": round(float(ratio.quantile(0.95)), 3)},
            "median_price_by_distance_bin": [{"from_km": float(i.left), "to_km": float(i.right),
                                              "median_usd": round(float(m), 2)} for i, m in medians.items()],
        }
    std = out["categories"]["standard"]
    out["relative_to_standard"] = {
        c: {"intercept_ratio": round(v["intercept_usd"] / std["intercept_usd"], 3),
            "per_km_ratio": round(v["per_km_usd"] / std["per_km_usd"], 3),
            "price_at_3km_ratio": round(v["price_at_3km_usd"] / std["price_at_3km_usd"], 3)}
        for c, v in out["categories"].items()
    }
    # Surge: only Lyft products carry multipliers above 1 in this data.
    lyft = df[df["cab_type"] == "Lyft"]
    surged = lyft[lyft["surge_multiplier"] > 1]
    by_hour = lyft.assign(s=lyft["surge_multiplier"] > 1).groupby("local_hour")["s"].mean()
    # How much of the multiplier shows up in the price: price per km vs the unsurged median for the same product/pair.
    ref = lyft[lyft["surge_multiplier"] == 1].groupby(["name", "source", "destination"])["price"].median()
    joined = surged.join(ref.rename("ref"), on=["name", "source", "destination"]).dropna(subset=["ref"])
    out["surge"] = {
        "provider_with_surge": "Lyft",
        "share_of_quotes_surged": round(float(len(surged) / len(lyft)), 4),
        "multiplier_share_when_surged": {str(k): round(float(v), 4)
                                         for k, v in surged["surge_multiplier"].value_counts(normalize=True).sort_index().items()},
        "median_multiplier_when_surged": float(surged["surge_multiplier"].median()),
        "surged_share_by_local_hour": {int(h): round(float(s), 4) for h, s in by_hour.items()},
        "median_price_ratio_vs_unsurged_same_product_and_pair": round(float((joined["price"] / joined["ref"]).median()), 3),
    }
    return out


def write_report(path: Path, stages: list[dict], profile: dict) -> None:
    lines = ["# Boston dataset cleaning report", "", f"Generated {profile['generated_at']} from `{profile['source_file']}`.",
             "", "| Stage | Rows after stage | Removed |", "|---|---:|---:|"]
    previous = None
    for stage in stages:
        removed = "" if previous is None else f"{previous - stage['rows']:,}"
        lines.append(f"| {stage['stage']} | {stage['rows']:,} | {removed} |")
        previous = stage["rows"]
    lines += ["", "Units: miles converted to km (x 1.609344). Local time: America/New_York derived from `timestamp` "
              "(the CSV's `hour`/`datetime` columns are UTC).", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", required=True, type=Path, help="path to rideshare_kaggle.csv")
    parser.add_argument("--out", type=Path, default=paths.DATA_CLEANED)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    raw = pd.read_csv(args.csv, usecols=KEEP)
    df, stages = clean(raw)
    profile = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_file": args.csv.name,
        "source_description": "Uber and Lyft price quotes for 72 fixed pairs of 12 Boston neighbourhoods, "
                              "Nov-Dec 2018 (collected on a schedule; quotes, not completed trips).",
        "cleaning": stages,
        "clean_rows": int(len(df)),
        "rows_by_category": {k: int(v) for k, v in df["category"].value_counts().sort_index().items()},
        "category_map": CATEGORY,
        "distance": distance_profile(df),
        "request_time": time_profile(df),
        "fares": fare_profile(df),
    }
    (args.out / "boston_profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    write_report(args.out / "boston_cleaning.md", stages, profile)
    print(f"Clean rows: {len(df):,}. Wrote {args.out / 'boston_profile.json'} and boston_cleaning.md")
    for stage in stages:
        print(f"  {stage['rows']:>9,}  {stage['stage']}")


if __name__ == "__main__":
    main()
