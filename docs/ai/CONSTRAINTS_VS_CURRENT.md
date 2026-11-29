# New constraints versus the current engine's hard filters

> **Historical (2026-11-29):** the old engine and `tests/test_ai_constraints_vs_current.py` were removed when the site
> switched to the AI matching. This page records the comparison as it was made in step B.

The current engine was **not changed**. Its pure filter `app/services/matching_service.hard_filter_reason` can be
called without a database, so every case below was run through both: the old filter with the app's own `MATCH_*`
config (15-minute window, 10-minute detour, 25 km/h fallback speed), and `app/ai/constraints.check_all` with the
stored matrix. The cases are pinned in `tests/test_ai_constraints_vs_current.py`.

**One approximation.** In the app, the old filter gets the ride's OSRM street polyline. Offline there is none, so it
gets the straight line A → D plus the stored A → D distance and duration. Its answers on real streets could differ
a little; the kinds of differences below do not depend on that.

## Where the rules differ

| Topic | Current engine | New constraints |
|---|---|---|
| Time rule | `abs(departure - wanted) <= 15`, departure from A (`hard_filter_reason`) | `abs(departure + T(A,B) - wanted) <= 15`, arrival at the pickup |
| Detour | **estimated**: `2 × distance from the route × 1.3 ÷ speed`, per point (`estimate_detour_s`); measured by OSRM only when a request is sent (`request_service.measure_detour`) | `T(A,B) + T(B,C) + T(C,D) - T(A,D)` from the stored matrix, always |
| Direction | pickup's position along the polyline after the drop-off's (`spatial_score`) | forward detour larger than the reverse order's detour |
| Unknown place | no check: any coordinate is accepted; with no route, direction and detour are **skipped** | refused if a point is more than 1.0 km from every stored point |
| Routing failure | request sent as "unverified" | cannot happen: no network |
| Overlapping bookings | **no rule** for drivers or riders (audit, section 6) | `no_overlap_driver`, `no_overlap_rider` |
| Seat, own ride, open and future | SQL in `ride_service.search_rides` and `request_service._check_can_request` | `seat_is_free`, `not_own_ride`, `ride_is_open_and_future` (plain values) |
| Blocks and same-gender preference | SQL in `search_rides` (`safety_service.blocked_between_clause`, `gender_service.allowed_driver_clause`) and `_check_can_request`; not in the pure filter | `not_blocked`, `gender_preference_ok` (same semantics, neutral reason) |
| No wanted time | time rule skipped | time rule skipped (same) |

## Hand-made cases on real points

Departure 08:00 unless stated. "Old" is the reason returned by `hard_filter_reason` (none means it passes).

| # | Driver A → D | Rider B → C | Extra | Old filter | New constraints | Why they differ |
|---|---|---|---|---|---|---|
| 1 | Sheikh Zayed → Tahrir | Mohandessin → Dokki | wanted 08:00 | **passes** (departure gap 0) | **refused**: arrival 08:23, 23.02 minutes late | **time rule**: the old rule looks at the departure, not the pickup |
| 2 | Sheikh Zayed → Tahrir | Mohandessin → Dokki | departs 07:37, wanted 08:00 | **refused**: outside time window (23 minutes) | **passes**: arrival 08:00, gap 0.02 | **time rule**, the other way round |
| 3 | Cairo University → Sheikh Zayed (Zayed Mall) | Dokki → Mohandessin | | **refused**: estimated detour 10.8 minutes | **passes**: stored detour 1.07 minutes | the estimate charges a round trip per point off a straight line |
| 4 | Mokattam → 6th of October (El Hosary) | Maadi Metro → Great Pyramid | | **passes**: estimated detour 8.5 minutes | **refused**: detour 31.15 minutes | the estimate misses a long real detour |
| 5 | Grand Egyptian Museum → Ain Shams University | Mohandessin → Dokki | | **passes** | **refused**: wrong direction (4.60 forward vs 3.93 reverse) | the new rule compares both orders |
| 6 | Sheikh Zayed → Tahrir | Mohandessin → Dokki | driver booked 08:20–09:00 | **passes** | **refused**: driver overlap | **no overlap rule today** |
| 7 | Sheikh Zayed → Tahrir | Mohandessin → Dokki | rider booked 08:20–08:40 | **passes** | **refused**: rider overlap | **no overlap rule today** |
| 8 | Sheikh Zayed → Tahrir | halfway Sheikh Zayed–Mohandessin → Dokki | | **passes** (estimated detour 2.5 minutes) | **refused**: pickup 4.9 km from the nearest point | the old filter accepts any coordinate |
| 9 | Sheikh Zayed → Tahrir | Mohandessin → Dokki | no time | passes | passes (detour 5.30) | agree |
| 10 | Sheikh Zayed → Tahrir | Ramses Station → Sheikh Zayed (Zayed Mall) | | refused: wrong direction | refused: wrong direction and detour 57.32 | agree |

## How often they disagree

All 212,520 combinations of four different stored points (driver A → D, rider B → C), departure 08:00, no wanted
time, no bookings:

| | Count |
|---|---:|
| Old passes, new refuses | 2,687 |
| Old refuses, new passes | 2,875 |
| Agree | 206,958 |

This count leaves the time rule out. With a wanted time, cases like 1 and 2 add more disagreements: for example,
whenever the wanted time equals the departure and `T(A,B)` is more than 15 minutes, the old rule passes and the new
one refuses.

## What this means

- **The time rule changes results.** The old rule lets a rider whose pickup is 23 minutes along the route be matched
  at "08:00" while the driver arrives at 08:23 (case 1), and it refuses a driver who would arrive exactly on time
  (case 2).
- **The overlap rule is new.** Today a driver or a rider can hold two confirmed trips at the same time (cases 6 and 7).
- **Detours disagree in both directions**, because the old search-time detour is a rough estimate (cases 3 and 4).
  The app measures the real detour later with OSRM, but only if OSRM is up.
- Nothing was changed in the old code. Wiring the new constraints into the app is a later step.
