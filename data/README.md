# Data

Generated data lives here and is **not committed** (see `.gitignore`); only this file and the `.gitkeep` markers are.
Everything is produced by the `simulation/` package (see `simulation/README.md` for the commands, assumptions and
sources). All trips and fares are **SYNTHETIC**.

| Folder | Files | Produced by |
|---|---|---|
| `raw/` | `egypt_trips_full.csv` (12,000 synthetic Cairo/Giza trips), `egypt_sample_1.csv` … `egypt_sample_4.csv` (240 rows each, non-overlapping), `samples_manifest.json`, `generation_summary.json` | `python -m simulation.generate_egypt` |
| `cleaned/` | `boston_profile.json` (statistical profile of the cleaned Boston quotes), `boston_cleaning.md` (cleaning rules and row counts) | `python -m simulation.profile_boston --csv PATH` |

## Data dictionary: `raw/egypt_trips_full.csv`

| Field | Unit / values | Meaning |
|---|---|---|
| `trip_id` | `EG-SYN-000001` … | Unique id. |
| `pickup_zone`, `dropoff_zone` | zone slug | From `simulation/zones_cairo_giza.json`. |
| `pickup_lat`, `pickup_lon`, `dropoff_lat`, `dropoff_lon` | degrees | Public points (OpenStreetMap). |
| `requested_at` | ISO 8601 with offset | Local Africa/Cairo time (+02:00 or +03:00). |
| `distance_km` | km | OSRM road distance of the pair. |
| `duration_min` | minutes | Pre-booking estimate: OSRM free-flow × traffic factor (peak 2.0, off-peak 1.5). |
| `ride_mode` | `shared`, `instant` | Shared-ride contribution or instant-ride fare. |
| `fare_egp` | EGP (0.50 steps) | Synthetic: formula × bounded noise (0.85–1.15), never below the minimum. |
| `pricing_version` | string | The formula version used. |
| `is_synthetic` | `True` | Always true. |
| `pickup_point`, `dropoff_point` | text | The point names. |
| `distance_band` | `short` (under 8 km), `medium` (8–20), `long` (20 or more) | |
| `time_period` | `morning_peak` (7–10), `midday` (10–16), `evening_peak` (16–20), `night` (20–7) | |

The database tables are documented in `docs/database-schema.md`.
