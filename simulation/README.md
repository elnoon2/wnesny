# Synthetic Egyptian rideshare dataset (Cairo and Giza)

**Every trip and every fare in this dataset is SYNTHETIC.** It is simulated for a course project. It is not real
Egyptian demand and not real Egyptian prices. Each row has `is_synthetic = true`, and the AI demo page in the app
says so.

The Boston dataset (Kaggle "Uber and Lyft Dataset Boston, MA", `rideshare_kaggle.csv`) only provides **statistical
patterns**: distance shape, relative prices between service categories, and how large surge multipliers are. No
Boston row, fare or ID is copied, converted from USD, or mapped one-to-one to an Egyptian trip.

## Reproduce

Use the analysis environment (see `evaluation/README.md`; it needs `evaluation/requirements-analysis.txt`):

```powershell
# 1. Clean and profile Boston (needs the CSV, about 370 MB, not in Git)
venv-analysis\Scripts\python -m simulation.profile_boston --csv C:\path\to\rideshare_kaggle.csv
# 2. (Rarely) look up the public points again with Nominatim, then fetch the OSRM road matrix again
venv-analysis\Scripts\python -m simulation.build_zones
venv-analysis\Scripts\python -m simulation.routes
# 3. Generate the Egyptian dataset and the four samples (seed 2026, 12,000 trips; --size / --seed to change)
venv-analysis\Scripts\python -m simulation.generate_egypt
```

Steps 2 and 3 work offline with the files in Git: the zone catalog `zones_cairo_giza.json` and the road matrix
`reference/zone_routes.json`. Outputs go to `data/raw/` (generated trips and samples) and `data/cleaned/` (the cleaned Boston profile), which Git ignores:

| File | Content |
|---|---|
| `boston_profile.json` | The reproducible statistical profile used by the generator |
| `boston_cleaning.md` | Cleaning rules and row counts after each stage |
| `egypt_trips_full.csv` | The full clean dataset (12,000 rows) |
| `egypt_sample_1.csv` … `egypt_sample_4.csv` | Four non-overlapping samples (240 rows each) |
| `samples_manifest.json` | How the samples were selected, and their coverage |
| `generation_summary.json` | Row counts, distributions and validation results |

## 1. Boston: cleaning rules and row counts (run on 2026-11-23)

What the source is: price **quotes** collected on a schedule for 72 fixed pairs of 12 Boston neighbourhoods
(26 Nov to 18 Dec 2018). They are not completed trips. Checked facts:

- `hour`, `day` and `datetime` are **UTC**. They equal the UTC hour of `timestamp` in 100% of rows. Local time is
  derived from `timestamp` with America/New_York.
- `distance` is in miles and is converted to km (× 1.609344).
- Only Lyft quotes carry surge multipliers above 1.

Fields kept: id, timestamp, source, destination, cab_type (provider), product_id, name (product), price, distance,
surge_multiplier. The weather columns are dropped.

| Stage | Rows after | Removed |
|---|---:|---:|
| Raw rows (12 needed columns) | 693,071 | |
| Missing required value (every "Taxi" row has no price) | 637,976 | 55,095 |
| Invalid timestamp (unparseable, or outside 2018) | 637,976 | 0 |
| Non-positive price or distance | 637,976 | 0 |
| Product without a comparable category | 637,976 | 0 |
| Exact duplicate rows | 637,976 | 0 |
| Repeated ids | 637,976 | 0 |
| Same offer under different ids (timestamp, pair, product, price, distance, surge) | **636,929** | 1,047 |

Comparable service categories: shared (Shared, UberPool), standard (Lyft, UberX, WAV), xl (Lyft XL, UberXL), premium
(Lux, Black), premium_plus (Lux Black, Lux Black XL, Black SUV).

### What the profile found (medians and percentiles, so outliers matter less)

- **Distance (km):** p5 0.93, p25 2.06, median 3.48, p75 4.72, p95 7.18. All Boston quotes are under 13 km.
- **Request time:** almost flat over the day. The largest gap from a uniform hour share is 0.66 percentage points.
  This reflects the **collection schedule**, not demand, so it is given little weight.
- **Fare against distance** (median regression of price on km, unsurged quotes, per category): relative to standard,
  shared has intercept × 0.814, per km × 0.775 and price at 3 km × 0.802. The standard category's price divided by
  its median fit has p25 0.932 and p75 1.073.
- **Surge:** 6.8% of Lyft quotes are surged. The median multiplier when surged is 1.25 (53% are exactly 1.25). There
  is **no hour pattern** (6–8% in every hour).

## 2. The Egyptian simulation: what comes from where

| Element | Source |
|---|---|
| Shared vs instant price ratios (base, per km, minimum) | **Boston** (shared/standard ratios above) |
| Size of the peak multiplier (1.20, capped at 1.25) | **Boston** (median surge 1.25), but the peak **hours** are local |
| Size of the random fare variation (truncated normal, sd 0.08, bounds 0.85–1.15) | **Boston** (standard residual IQR) |
| Distance-band mix | `0.3 × Boston + 0.7 × local weights` (configurable `boston_blend_weight`) |
| Hour-of-day mix | `0.3 × Boston + 0.7 × local Cairo weights` (Boston is nearly flat) |
| Price scale in EGP: base, per km, per minute, minimum | **Local assumption** (`app/config.py` `PRICING`) |
| Peak hours (Sun–Thu 07–10 and 16–20) and peak only on instant fares | **Local assumption** |
| Traffic factor on OSRM free-flow minutes (1.5 off-peak, 2.0 peak) | **Local assumption** |
| Day-of-week weights (Friday quietest), zone popularity, shared/instant mix | **Local assumption** (`egypt_config.json`) |
| Road distance and free-flow duration of each pair | **OSRM** (OpenStreetMap data), fetched once |
| Pickup and drop-off points | **OpenStreetMap Nominatim** (public places) |

### Local fare assumptions (pricing version `eg-synthetic-2026.11`)

`total = max(minimum, (base + per_km × km + per_min × expected minutes) × peak)`, rounded to 0.50 EGP. Expected
minutes are OSRM minutes × the traffic factor.

| Mode | Base | Per km | Per min | Minimum | Peak |
|---|---:|---:|---:|---:|---|
| `shared`: shared-ride contribution (Wnesny's carpool) | 10.00 | 3.10 | 0.60 | 24.00 | never |
| `instant`: instant-ride fare (a driver comes to you now) | 12.00 | 4.00 | 0.75 | 30.00 | × 1.20 at peak |

These EGP values are **not verified market prices**. They are placeholders chosen to be plausible for 2026 and
must be calibrated (section 5). The app's booking flow and this generator call the same function
(`app/services/pricing.py`), so they never disagree.

## 3. Zone catalog and routes

`zones_cairo_giza.json` lists 14 zones and 23 public points: Downtown Cairo, Zamalek, Dokki, Mohandessin, Giza and
Cairo University, Haram, Maadi, Nasr City, Heliopolis, Abbassia, Mokattam, New Cairo, 6th of October and Sheikh
Zayed. Each point records the Nominatim query, the OSM label and the retrieval date (2026-11-23). A result counted
only if it was within 6 km of the zone's hand-entered expected centre. That check rejected a "Pyramids Heights"
compound and an off-site "Citadel" match, and the queries were then corrected.

`reference/zone_routes.json` holds the road distance and free-flow duration of all 506 ordered pairs. They came from
**one** OSRM `table` request through `geo_service.get_route_table`, which applies the app's 1-request-per-second
limit. A pair the table could not route is retried with a single route request, at most `--retries` times (default
2), and is logged in `failures` if it still fails. On 2026-11-23: 506 routed pairs, 0 failures. Pair distances range
from 1.6 to 70.5 km (median 23 km). Every trip that uses a pair reuses this result. The file has
`"verified": true`. Test fixtures with hand-made numbers are marked `"verified": false` and the app labels them as
unverified.

## 4. The generated dataset (seed 2026)

12,000 trips over 505 origin-destination pairs, requested from 6 Sep to 28 Nov 2026 (Africa/Cairo, with the +02:00
or +03:00 offset).

- Distance (km): p5 2.4, median 7.5, p95 39.7.
- Expected duration (min): p5 5.8, median 15.4, p95 60.6.
- Median fare: shared 42.50 EGP, instant 58.00 EGP.
- By band: short (under 8 km) 6,410, medium (8–20 km) 3,440, long (20 km or more) 2,150.
- By time: morning peak 2,170, midday 3,216, evening peak 2,918, night 3,696.
- By mode: instant 6,533, shared 5,467.

Fields: `trip_id, pickup_zone, dropoff_zone, pickup_lat, pickup_lon, dropoff_lat, dropoff_lon, requested_at,
distance_km, duration_min, ride_mode, fare_egp, pricing_version, is_synthetic`, plus `pickup_point, dropoff_point,
distance_band, time_period`. `duration_min` is the **pre-booking estimate** (OSRM × traffic factor). See
`data/README.md`.

**Validation** (`validate()`, run on every generation; all passed): unique ids, no empty required field, positive
distance, duration and fare, plausible units (km, minutes, EGP), coordinates inside Cairo and Giza, pickup different
from drop-off, Africa/Cairo offsets, every row synthetic.

**Samples:** four files of 240 rows each, with no row in more than one sample. Method: stratify by distance band ×
time period (12 strata, 20 rows per stratum per sample). Inside a stratum, rows are shuffled with the seed and ordered
so pickup zones alternate, then dealt round-robin to the samples. Each sample has 80 short, 80 medium and 80 long
trips, 60 per time period, and covers all 14 pickup zones.

## 5. Calibrating against real Egyptian prices later

1. **Collect** independent reference quotes: for example 300 or more app quotes, or posted fares, for known
   pickup and drop-off pairs in these zones. Record the timestamp, mode and the displayed price only. Respect the
   apps' terms, and never scrape or automate.
2. **Split** the references by time and pair. Use one part to **calibrate** `PRICING` (fit base, per km, per minute
   and the peak multiplier with a median or robust regression on the same features), and keep the other part
   **untouched** for evaluation.
3. **Evaluate** the calibrated formula and the models on the held-out references only. Report MAE in EGP by distance
   band. Until that exists, no accuracy claim about real Egyptian fares can be made.
4. Bump `PRICING["version"]`, regenerate the dataset and record the calibration date.
