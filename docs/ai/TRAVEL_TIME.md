# Travel-time model (`app/ai/travel_time.py`)

Every travel time used by the AI constraints comes from **one deterministic, offline function** over a stored
point-to-point road matrix. No network, no clock, no randomness. Numbers below were computed on 2026-11-28 by running
the code on the stored files.

## 00. The site reads v3; the evaluation keeps v2

| What | Path | Used by |
|---|---|---|
| 231 points: the 66 v2 points first (same ids, order and coordinates), then 165 points for 41 more Cairo and Giza areas | `app/ai/data/travel_points_v3.json` | the site |
| Directed minutes and km, 231 × 231; the 66 × 66 part copied unchanged from v2 | `app/ai/data/travel_matrix_v3.json` | the site |
| Date, server, the areas, validation, SHA-256 checksums | `app/ai/data/travel_matrix_v3.meta.json` | tests |

- Built by `tools/build_travel_matrix_v3.py` (`EXTRA_AREAS`): each area's centre and a ring of four points at
  1.3 km, with the v2 spacing (0.6 km) and road (150 m) rules. Only the new rows and columns were fetched from OSRM.
  A new point that no route reaches or leaves is removed (one: `shubra_el_kheima:W`). Validation: no missing pair,
  no negative time, 2 triangle triples over 5% out of 12.2 million checked.
- `TravelTimeModel.for_site()` loads v3 (`app/services/ai_matching.travel_model`); `TravelTimeModel.from_files()`
  still loads v2, so `ai_lab` and the frozen results are unchanged. `tests/test_ai_matrix_v3.py` checks that the v2
  part of v3 is identical, the checksums, and that every listed area centre is covered.
- The area centres are approximate district centres, not surveyed points. Coverage is in `COVERAGE.md`, section v3.

## 0. Step B2 update: the v2 matrix is now the default

| What | Path | Size | Tracked by git? |
|---|---|---|---|
| 66 points (23 original + 43 generated) | `app/ai/data/travel_points_v2.json` | 9 KB | new, **meant to be committed** |
| Directed minutes and km, 66 × 66 | `app/ai/data/travel_matrix_v2.json` | 55 KB | new, **meant to be committed** |
| Date, server, request count, validation, SHA-256 checksums | `app/ai/data/travel_matrix_v2.meta.json` | 1 KB | new, **meant to be committed** |

- Built by `tools/build_travel_matrix.py` (run once on 2026-11-28 against `https://router.project-osrm.org`:
  60 requests, 1.1 minutes). The 23 original points come first with the same ids and coordinates. 43 points sit on
  rings of 1.3 km (north, east, south, west) around the 14 zone centres, moved onto a road by OSRM "nearest" (median
  17 m, at most 136 m; one candidate dropped for a 223 m move), with at least 0.6 km between any two points
  (12 candidates dropped). Median nearest-neighbour spacing: 1.16 km.
- Validation: all 4,290 ordered pairs present, no negative value, zeros on the diagonal, 0 triangle violations over 5%
  (274,560 triples checked).
- Matrix format: `{"point_ids": [...], "minutes": [[...]], "km": [[...]]}`, row = from, column = to, minutes rounded to
  0.01 and km to 0.001. The loader checks that the point file and the matrix list the same ids in the same order.
- API changes: `TravelTimeModel.from_files()` now loads v2; `from_v1_file()` loads the old 23 points (still used by
  the /zones page, unchanged). **The model no longer has a snap limit**: `snap(lat, lng, max_snap_km)` and
  `leg_minutes(..., max_snap_km)` take it as an argument, and `Limits.max_snap_km` in `constraints.py` is the only
  place it is set (default 1.5 km since step C).
- Coverage and the measured snap error for both point sets are in `COVERAGE.md`. **Section 4 below is corrected
  there**: measured on the real matrix, the snap error is larger than the speed-based estimate.

Sections 1 to 4 describe the v1 files as written in step B.

## 1. The files

| What | Path | Size | Tracked by git? |
|---|---|---|---|
| Route matrix **and** its point list | `simulation/reference/zone_routes.json` | 59 KB | **No: untracked** (not ignored) |
| Zone catalog (names, zones, sources) | `simulation/zones_cairo_giza.json` | 12 KB | **No: untracked** (not ignored) |

The whole `simulation/` folder has never been committed (`git status` shows `?? simulation/`). `.gitignore` does not
ignore it; it even says the matrix "IS kept (small, needed offline)". **Recommendation: commit both files.** They are
small, they are needed to run the AI tests and the dataset generator offline, and without them a fresh clone cannot
reproduce any travel time. Until then, the tests that use the real matrix skip themselves with a clear message if the
file is missing.

**Structure of `zone_routes.json`:**

```json
{
  "source": "...", "retrieved": "2026-11-23", "verified": true,
  "points": [{"id": "downtown:0", "zone": "downtown", "name": "Tahrir Square", "lat": 30.04439, "lng": 31.23575}, ...],
  "routes": [{"from": "downtown:0", "to": "downtown:1", "distance_m": 5339, "duration_s": 306}, ...],
  "failures": []
}
```

**What it covers.** 23 public points in 14 zones of Cairo and Giza (Downtown, Zamalek, Dokki, Mohandessin, Giza and
Cairo University, Haram, Maadi, Nasr City, Heliopolis, Abbassia, Mokattam, New Cairo, 6th of October, Sheikh Zayed).
506 routes = every ordered pair of different points (23 × 22). Fetched once from OSRM on 2026-11-23, 0 failures.

**Checked by code:** 0 missing pairs, 0 negative values, 0 violations of the triangle rule
(`T(a,b) + T(b,c) >= T(a,c)` for all 10,626 triples), so no detour in the real data is ever negative before
clamping. Directions differ: the median gap between `T(a,b)` and `T(b,a)` is 1.43 minutes, the largest 8.13.
Times range from 3.2 to 62.0 minutes (median 24.7).

## 2. The model

```python
model = TravelTimeModel.from_files()                       # v2 (66 points); the caller keeps it
model = TravelTimeModel.from_v1_file()                     # the old 23 points
model = TravelTimeModel.from_data(points, pairs)           # small hand-made data for tests
model.snap(lat, lng, max_snap_km)    # -> Snap(point_id, snap_km), or UnsupportedLocation
model.nearest(lat, lng)              # the same without a limit
model.minutes("a", "b")       # directed, as stored; 0 for the same point; MissingPair if absent
model.km("a", "b")
model.leg_minutes(lat1, lng1, lat2, lng2, max_snap_km)   # snaps both ends; returns minutes, km and both snap distances
```

- Seconds become minutes and metres become kilometres once, when loading.
- `from_data` checks the data once: unique ids, every pair names a known point, no negative value.
- Snapping uses the haversine straight-line distance to every stored point. Ties go to the smaller id, so the result
  never depends on the order of the list. A distance exactly equal to `max_snap_km` is still supported.
- The model is a frozen dataclass with no global state. Loading is explicit; the caller caches it.

## 3. Choosing `max_snap_km`

**Spacing between stored points** (straight line to each point's nearest neighbour, all 23 points, km):

```
0.75 0.75 0.88 0.88 1.14 1.14 1.32 1.32 1.32 1.37 1.91 1.95 1.95 2.12 2.18 2.25 2.25 2.97 3.38 3.38 3.66 4.36 5.51
min 0.75   median 1.95   mean 2.12   max 5.51
```

**Snap distance of an arbitrary click.** A grid of 4,080 points every 0.005 degrees (about 500 m) over the box around
all stored points (latitude 29.95 to 30.11, longitude 30.92 to 31.52, which includes a lot of desert):

| Snap distance | p10 | p25 | median | p75 | p90 | max |
|---|---:|---:|---:|---:|---:|---:|
| km | 1.34 | 2.34 | 4.03 | 6.47 | 8.56 | 12.52 |

| `max_snap_km` | Share of the box that is supported |
|---:|---:|
| 0.5 | 1.5% |
| **1.0** | **6.0%** |
| 1.5 | 12.1% |
| 2.0 | 19.6% |
| 3.0 | 35.2% |
| 5.0 | 61.2% |

**Default chosen in step B: 1.0 km** (`DEFAULT_MAX_SNAP_KM`; changed to 1.5 km in step C with the 66 points, see
`COVERAGE.md`). Reasons:

1. It is about half the median spacing (1.95 km). A click is snapped only to a point that is clearly "its" point, not
   to one of two neighbours at similar distance.
2. It keeps the snap error small next to the 10- and 15-minute limits (section 4).

**The cost, said plainly:** with 23 points and 1.0 km, only about 6% of the box is supported, so **most clicks on the
map today would be refused**. A larger radius covers more but makes the limits meaningless (at 3 km the snap error can
exceed the 10-minute limit by itself). The real fix is more stored points, which needs one more OSRM fetch. This is an
open question for you.

## 4. Error budget (limitation)

- A snapped point is at most `max_snap_km` = 1.0 km (straight line) from the real click.
- Roads are longer than straight lines. With the usual city factor of about 1.3, that is about 1.3 km of road.
- Free-flow speed in the matrix: median 48.6 km/h on legs shorter than 10 km (58.9 km/h over all legs). So 1.3 km is
  about **1.6 free-flow minutes per snapped end**.

Consequences:

| Quantity | Points snapped | Rough worst case |
|---|---|---|
| Arrival at pickup `T(A,B)` | A and B | about ±3 minutes, against a 15-minute limit |
| Detour `T(A,B)+T(B,C)+T(C,D)-T(A,D)` | B and C each appear in two legs; A and D appear in a leg that is added and one that is subtracted, so their error mostly cancels | about ±6 minutes, against a 10-minute limit |

So a pair accepted with a detour of 9 minutes could really need 13, and a pair refused at 11 could really need 7.

**Correction (step B2).** The estimate above assumed an average speed. Measured on the real matrix (`COVERAGE.md`),
two stored points under 1 km apart differ by 1.8 minutes typically and up to 5.8 minutes to some destination, so the
typical detour error is about 7 minutes and the worst case is much larger.
**The limits are limits in model units** (snapped, free-flow minutes), not guarantees about the street. Real
in-traffic times are longer still: `app/services/pricing.py` assumes 1.5 times free-flow off-peak and 2 times at peak.
