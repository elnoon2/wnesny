# AI audit: the current matching engine against the M1 proposal

Read-only audit, 2026-11-28. Every claim names a file and a function. Nothing in `app/`, `tests/`, `migrations/`,
`evaluation/`, `simulation/` or the database was changed. No network, no installs.

**Note on CLAUDE.md.** There is no `CLAUDE.md` at the repository root. Git shows it staged as renamed to
`docs/development-guide.md` (uncommitted). I followed `docs/development-guide.md` as the working rules.

**The short version.** The app today has a weighted scoring engine with three hard filters. It has **no CSP, no
Naive Bayes, no batch assignment, no seat count and no overlap rule**. The project docs (`docs/PROJECT.md` section 7,
`docs/development-guide.md` "Matching" and "Working rules": "no complex ML") describe the weighted engine, not the
M1 design. Two of the decisions you listed are **contradicted by the current code**: the time constraint is measured
at the driver's departure, not at the pickup, and drivers (and riders) can hold overlapping confirmed bookings.

---

## 1. Where the engine is, and filters versus scoring

Engine: `app/services/matching_service.py`. Everything above `rank_rides` is pure (no database or network).

**Hard filters run in two layers.**

Layer 1, SQL base rules (scheduled rides), `ride_service.search_rides(..., exclude_driver=passenger, exclude_full=True)`:

| Filter | Exact condition |
|---|---|
| Open, scheduled, future | `Ride.status == "open"`, `Ride.mode == "scheduled"`, `Ride.departure_time > local_now()` |
| Not own ride | `Ride.driver_id != passenger.id` |
| Not blocked | `~safety_service.blocked_between_clause(passenger.id, Ride.driver_id)` |
| Same-gender preference | `gender_service.allowed_driver_clause(passenger, Ride.driver_id)` |
| Not full | no `RideRequest` with `status == "accepted"` for this ride |
| Optional text and day | `Ride.origin/destination icontains` the typed text; departure inside the chosen day |

Layer 1 for instant rides, `instant_service.find_candidates`: `mode == "instant"`, `status == "open"`, location
updated in the last `INSTANT_LOCATION_FRESH_S` (60 s), not own, not full, not already tried by this passenger, not
blocked, gender rule, and **straight-line** distance driver-to-pickup `<= INSTANT_SEARCH_RADIUS_M` (5,000 m, via
`matching_service.distance_m`).

Layer 2, `matching_service.hard_filter_reason` (called by `score_ride`, used by `rank_rides` and
`score_instant_pair`):

| Filter | Exact condition | Applies only when |
|---|---|---|
| Outside time window | `abs(ride.departure_time - query.wanted_time)` in minutes `> cfg.time_window_min` (app: `MATCH_TIME_WINDOW_MIN = 15`) | the passenger gave a date **and** a time (`isinstance(wanted_time, datetime)`) |
| Wrong direction | pickup's position along the route `>` drop-off's position (`spatial_score(...).wrong_direction`) | the ride has a route and the passenger gave both points |
| Detour too long | `estimate_detour_s(...) > cfg.max_detour_min * 60` (app: `MATCH_MAX_DETOUR_MIN = 10`) | the ride has a route and at least one point |

Request-time rules, `request_service._check_can_request`: not own ride, not blocked, `gender_service.check_pair`,
ride open, not departed (scheduled) or location fresh (instant), no accepted request yet, no earlier request by the
same passenger. Then `request_service.measure_detour` (section 2) may refuse.

**Scoring** (only after the filters): `factor_scores` gives five factors in [0, 1] or `None`, `combine` takes a
weighted average over the available ones (weights renormalised), giving an integer 0 to 100. Weights from
`app/config.py` `MATCH_WEIGHTS`: interests 0.45, route 0.25, education 0.20, conversation 0.10, field 0.10.

| Factor | Function | Rule |
|---|---|---|
| interests | `interests_score` | Jaccard of interest names (driver's interests + ride's preferred interests, `ride_interest_names`) |
| route | `route_score` | `0.75 * place + 0.25 * time`; place = `spatial_score` (min of pickup/drop-off closeness, linear to 0 at 3,000 m) or `text_route_score` (word overlap) without coordinates; time = `time_score`, linear to 0 at the window edge |
| education | `education_score` | only if both users are `public`; 1.0 / 0.7 / 0.5 / 0.3 / 0 |
| conversation | `chat_score` | `MATCH_CHAT_MATRIX`: same 1.0, "depends" 0.7, talkative vs quiet 0.2 |
| field | `field_score` | ride's preferred field vs passenger's field, not if private; 1.0 / 0.6 / 0 |

Ranking: `ranking_key` = score descending, unscored last, then earlier departure, then ride id.

## 2. How detour and time are computed

**Time.** Only one time is compared: `ride.departure_time` (when the driver leaves origin A) against the passenger's
`wanted_time`. There is **no estimate of when the driver reaches pickup B**. Instant searches build `MatchQuery`
with no `wanted_time` (`score_instant_pair`, `instant_service.find_candidates`), so the time filter never applies to
instant rides.

**Detour at search time: ESTIMATED.** `matching_service.estimate_detour_s`:
`sum over pickup and drop-off of 2 * (straight-line distance from the point to the route polyline) * ROAD_FACTOR (1.3)`
divided by the ride's average speed (`distance_m / duration_s`) or 25 km/h when unknown. This is not
`T(A,B)+T(B,C)+T(C,D)-T(A,D)`: it ignores where along the route the points sit and assumes an out-and-back trip
for each point.

**Detour at request time: MEASURED (once).** `request_service.measure_detour`, called from `create_request` before
anything is written: one OSRM call `geo_service.get_route_via([A, B, C, D])`, detour =
`max(0, via.duration_s - ride.duration_s)`. This **is** the formula from your decision. If it exceeds 10 minutes
the request is refused (`DETOUR_TOO_LONG`).

**The "unverified" path.** `measure_detour` returns `(None, "unverified")` when `ride.duration_s` is missing or
`get_route_via` raises `BusinessRuleError` (OSRM down). The request is **still created**, with
`detour_status = "unverified"`, and the driver sees "Detour not verified: the routing service was unavailable."
(`templates/requests/incoming.html`). So when OSRM fails, the 10-minute constraint is **not enforced**. It returns
`(None, None)` (no check at all) when either side has no coordinates or `MATCH_VERIFY_DETOUR` is off (off in tests).

**Other gaps found while tracing this:**

- **Ride without a stored route.** `ride_service.apply_route` does nothing when routing failed when the ride was
  created. Then `spatial_score` and `estimate_detour_s` return `None`, so the direction and detour filters are
  **skipped** at search time, and `measure_detour` returns "unverified" at request time.
- **Free-flow times.** Both the estimate and the measured detour use raw OSRM durations, which are free-flow.
  `app/services/pricing.py` multiplies the same durations by 1.5 (off-peak) or 2.0 (peak) for fares
  (`PRICING["traffic_factor"]`). A 10-minute free-flow detour is 15 to 20 expected minutes by the app's own
  pricing assumption.
- **Instant rides use a frozen origin.** `instant_service.go_online` sets `origin_lat/lng` and the route once.
  Tracking updates `current_lat/lng` only. `measure_detour` and the route filters keep using the go-online point.
- **No re-check at accept.** `request_service.accept_request` checks status and the one-accepted rule only; it does
  not re-check time, detour or overlaps.

| Constraint | At search | At request | At accept |
|---|---|---|---|
| Time window | departure vs wanted time, ±15 min, scheduled only, only if a time was given | not checked | not checked |
| Direction | from the polyline, if a route exists | not checked | not checked |
| Detour ≤ 10 min | **estimated** (2 × offset × 1.3 / speed) | **measured** by OSRM, or skipped if OSRM fails | not checked |
| Seat free | SQL "no accepted request" | same | partial unique index |

## 3. The "95.3 percent" constraint number

Code: `evaluation/matching/run_objectives.py`, objective 2, `satisfied / matched` where `satisfied` counts the
engine's top ride passing `truly_feasible` (free seat, departure gap ≤ 15, `true_detour_s ≤ 600`, right direction).

**Reproduced offline, exactly**, with a read-only script that imports the module's own functions and writes
nothing (`make_request`, `engine_rank`, `truly_feasible`, seed 2026, 1,000 requests):

```
matched 994  satisfied 947  share 0.9527
violations by reason {'detour': 47}
estimated detour of violators (min): min 6.24 max 9.99
true detour of violators (min): min 10.00 max 15.69
```

**Why it is below 100%.** All 47 violations are the detour constraint. The engine filters on the estimate
(≤ 10 min), and the "true" detour is defined in `make_request` as:

```python
estimate = ms.estimate_detour_s(points, pickup, dropoff, ride.distance_m, ride.duration_s)
ride.true_detour_s = None if estimate is None else estimate * rng.lognormvariate(0, 0.25)
```

So the gap is **an estimation gap injected by construction**: a ride with an estimate of 8 minutes and a random
multiplier above 1.25 fails. It is not a bug in the engine, and it is not a measurement of anything real.

**What the number does not show.** The "true" detour is not `T(A,B)+T(B,C)+T(C,D)-T(A,D)`; it is the same rough
estimate times noise. The 95.3% says how often lognormal noise with sigma 0.25 pushes an estimate between 6 and 10
minutes over 10 minutes. It says nothing about real roads. The time constraint here is also departure-time based
(the same definition difference as in section 2). In the real app the measured detour at request time would catch
these cases, unless OSRM is down.

## 4. Seats

- There is **no `seat_capacity` (or any seat) column** on `rides` (`app/models/ride.py`, class `Ride`). Capacity is
  implicitly one.
- "One accepted rider per ride" is enforced twice:
  - Service: `ride_service.accepted_request(ride)` is checked in `_check_can_request` and `accept_request`.
    `accept_request` sets the request to accepted, flushes, then rejects every other pending request for the ride,
    all in one transaction.
  - Database: partial unique index `uq_ride_requests_one_accepted_per_ride` on `ride_requests(ride_id)` where
    `status = 'accepted'`. An `IntegrityError` becomes `ALREADY_ACCEPTED_MESSAGE`.
- Also `uq_ride_requests_ride_passenger` (one request per passenger per ride) and
  `uq_ride_requests_one_pending_instant` (one pending instant offer per passenger).
- `docs/PROJECT.md` section 14 already says "the initial implementation treats ride capacity as one passenger".

## 5. Gender and the same-gender preference

- Stored on `users`: `gender` (`'female'`, `'male'` or NULL, check constraint `gender_valid`) and
  `same_gender_only` (boolean). `app/models/user.py`. Asked at registration (`auth/register.html`, required by
  `gender_service.clean_gender`).
- Who sees it: never shown to other users (help text in `register.html`, `pages/privacy.html`). Only the owner sees
  it on their profile.
- Used as a **hard filter only, never in the score**: `gender_service.allowed_driver_clause` (SQL, in
  `search_rides` and `find_candidates`) and `gender_service.check_pair` (in `_check_can_request`). Rule: a pair is
  allowed unless either person has the preference on and the other is not the same gender. A person with no gender
  never matches someone who has the preference on.
- **Indirect disclosure.** `DRIVER_PREFERENCE_MESSAGE` ("This driver rides only with passengers of the same
  gender.") tells a refused passenger that the driver's gender differs from theirs, which reveals it.
  `instant_service.no_driver_reason` has a similar message. This is small but real for the Responsible AI section.

## 6. Overlapping bookings

**There is no rule.** I searched `ride_service`, `request_service` and `instant_service` for overlap, conflict or
same-time checks and found none.

- `ride_service.create_ride` checks only text, notes and a future departure. A driver can publish two scheduled
  rides at the same time, and each can get an accepted passenger.
- `instant_service.go_online` refuses only a second **instant** ride (`open_instant_ride`). A driver with an accepted
  scheduled ride can go online for instant rides at the same time.
- On the rider side there is no rule either: one passenger can be accepted on two rides that leave at the same time.
  So "one ride per rider" is also not enforced.

This contradicts your decision "a driver cannot have two confirmed bookings that overlap in time".

## 7. Travel-time data

**Zone catalog**, `simulation/zones_cairo_giza.json`: `{"description", "zones": [...]}`, 14 zones, each with `slug`,
`name_en`, `name_ar`, `governorate` and `points` (23 public points in total). Each point has `name`, `lat`, `lng` and a
`source` (Nominatim query, OSM label, retrieved 2026-11-23).

**Route matrix**, `simulation/reference/zone_routes.json` (59 KB): keys `source`, `retrieved`, `verified: true`,
`points` (23, id like `"downtown:0"`), `routes` (506 entries = 23 × 22 ordered pairs, **point to point**, including
pairs within a zone), `failures` (0). Entry: `{"from": "downtown:0", "to": "downtown:1", "distance_m": 5339,
"duration_s": 306}`. Durations are OSRM **free-flow**.

**Who uses it.** Only `zone_service` (Dijkstra on a sparse 3-nearest-neighbour graph of zones, `/zones/shortest-path`),
`app/cli.py load-zones`, `demo_seed` and the dataset generator. **The matching engine, the quotes and the detour
check never use it.** They call OSRM live (`geo_service.get_route`, `get_route_via`, `get_route_table`).

**How users choose points.** Free map clicks and draggable markers (`app/static/js/map.js`: `map.on("click")`,
`marker.on("dragend")`), or a Nominatim search result. `validation.clean_point` only checks the ranges, rounds to
5 decimals and requires a short text. There is **no fixed list of points** and no snapping.

**Can T(X, Y) be computed offline and deterministically for every pair a user can choose? No.** Cases that cannot:

1. Any clicked or dragged coordinate (the normal case): not in the matrix.
2. Any Nominatim search result: also an arbitrary coordinate.
3. A driver's origin and destination (`Ride.origin_lat` etc.): arbitrary, and their A→D time comes from a live
   OSRM call stored in `ride.duration_s`.
4. An instant driver's current position: changes every few seconds.
5. Pairs between a public point and anything else: not stored.
6. Ride routes: the polyline is from OSRM; without it (routing failed) there is nothing.

The matrix is complete only for the 23 public points (all 506 ordered pairs). T(X, Y) offline is deterministic
**only if** every A, B, C and D is one of those 23 points (or is snapped to one).

## 8. Data for a Naive Bayes model

| Source | Outcome | Rows | Columns | Circular? |
|---|---|---|---|---|
| App database `reviews` | `rating` 1 to 5 | not opened (you asked me not to touch it). It was created empty on 2026-11-27; `seed-demo` adds **4** reviews on 2 rides | `ride_id, reviewer_id, reviewee_id, rating, comment, created_at` | real outcomes, but far too few |
| App database `ride_requests` | `status` accepted / rejected / cancelled / pending | not opened; `seed-demo` adds about 10 | `ride_id, passenger_id, status, pickup/dropoff, detour_s, detour_status, price, ...` | acceptance is a driver choice; too few |
| `evaluation/matching/run_objectives.py` `true_rating` | continuous rating 1 to 5 | 1,000 requests × 15 rides = 15,000 pairs, in memory only | passenger, ride, wanted time | **yes, partly** (below) |
| `evaluation/synthetic.py` `true_grade` | graded relevance 0 to 3, then 10% label noise | 200 scenarios × 12 candidates (175 evaluated), in memory | community, corridor, offsets, times | **yes, partly** (below) |
| `evaluation/results/survey_scenarios.csv` | empty rating columns for people to fill in | 15 | `example, passenger_interests, ..., rating_sensible_1_to_5, rating_explanation_helpful_1_to_5` | no answers yet |
| `data/raw/egypt_trips_full.csv` and 4 samples | **none** (fare only) | 12,000 (+4 × 240) | `trip_id, zones, coordinates, requested_at, distance_km, duration_min, ride_mode, fare_egp, ...` | no rider or driver ids, no rating |
| `evaluation/interests/labeled_answers.jsonl` | interest labels | 160 | text, labels | not a trip outcome |

**Circularity, quoted.** `run_objectives.py`, `true_rating`:

```python
rating = 1.5
rating += 2.0 if passenger.community == ride.driver.community else 0.0
pair = {passenger.conversation_preference, ride.driver.conversation_preference}
rating += 1.0 if len(pair) == 1 else (0.0 if pair == {"talkative", "quiet"} else 0.5)
rating += 0.5 * max(0.0, 1 - abs((ride.departure_time - wanted).total_seconds()) / 60 / 15)
```

- `conversation_preference` is **an engine feature** (`chat_score` uses the same three-way logic and almost the
  same weights: 1.0 / 0.5 / 0 here versus 1.0 / 0.7 / 0.2 in `MATCH_CHAT_MATRIX`).
- The departure gap is **an engine feature** (`time_score`).
- `community` is hidden, but interests are drawn from the community pool (`person()`), so interests are a noisy
  copy of it.
- There is **no noise term, no per-driver or per-rider effect, no detour effect**. The rating is a deterministic
  function, and 4 + 0 + ... means `rating >= 4` happens only for the same community with a matching chat style
  (or same community, "depends", and a close time).

`evaluation/synthetic.py`, `true_grade`: grade from `same_community`, `usable_route` (corridor, direction, coverage,
offsets ≤ 800 m) and `good_time` (≤ 45 min). Route geometry and time are what the engine's route factor measures.
Education is also derived from the community (`make_users`: institutions and field partly from `community`), so the
education factor carries community signal too.

**Conclusion.** There is no data today that can train a Naive Bayes model honestly. The real outcomes are 4 reviews.
Every synthetic outcome is a fixed formula of features the engine already sees (or near copies of them), without
noise, so a model trained on it would mostly rediscover that formula.

## 9. Peak hour, detour minutes and shared interests today

- **Peak hour:** `pricing.is_peak(when, cfg)`, `PRICING["peak"]`: working days Sunday to Thursday
  (`workdays_python = [6, 0, 1, 2, 3]`) and hours `[7, 10)` and `[16, 20)`. Used for fares and the traffic factor
  only, not in matching. The generator adds `time_period` (morning peak, midday, evening peak, night) to the CSV.
- **Detour minutes:** `estimate_detour_s` (search, estimate, returned as `detour_estimate_s`) and
  `measure_detour` (request, OSRM, stored as `RideRequest.detour_s` with `detour_status`). Neither is used as a
  scoring feature.
- **Shared interests:** `factor_scores` builds `details["shared_interests"]` (sorted case-insensitive intersection),
  and `interests_score` gives the Jaccard ratio. The count is not stored anywhere.

## 10. What depends on the matching functions

Modules that import `matching_service`:

- app (6): `routes/matching_demo.py`, `routes/rides.py`, `services/demo_service.py`, `services/fare_service.py`
  (`segment_on_route`), `services/instant_service.py`, `services/ride_service.py`.
- evaluation (4): `evaluation/matching/run_objectives.py`, `evaluation/methods.py`, `evaluation/run_evaluation.py`,
  `evaluation/synthetic.py`.
- tests (10 files, 209 test functions): `test_demo_seed.py` (16), `test_evaluation.py` (13),
  `test_instant_people.py` (28), `test_instant_service.py` (36), `test_matching_constraints.py` (17),
  `test_matching_demo.py` (17), `test_matching_rank.py` (10), `test_matching_scores.py` (37), `test_onboarding.py`
  (13), `test_safety_service.py` (22). Not every function in these files uses matching; this is the upper bound.

References outside `matching_service.py` per function: `combine` 24, `score_ride` 17, `chat_score` 9,
`score_instant_pair` 9, `route_score` 7, `time_score` 6, `spatial_score` 6, `text_route_score` 6,
`rank_rides` 5, `education_score` 5, `interests_score` 4, `estimate_detour_s` 4, `factor_scores` 4,
`ranking_key` 4, `passes_hard_filters` 3, `hard_filter_reason` 2, `field_score` 2, `build_explanation` 1,
`segment_on_route` 1. The full test suite passed on 2026-11-27 (1,218 passed, 2 skipped).

## 11. Dead or duplicated code

- **Three distance functions:** `matching_service.distance_m` (equirectangular), `tracking_service.distance_m`
  (haversine) and `fare_service.haversine_m` (the same haversine, copied).
- **A drifted copy of the config:** `evaluation/methods.py` `default_config` says it "Mirrors the app's defaults"
  but uses `time_window_min=120` (the app uses 15) and no `max_detour_min` (the app uses 10). So the published
  NDCG/MRR comparison (`evaluation/results/summary.json`) is **not** of the engine as configured in the app.
- `MatchConfig.time_window_min` defaults to 120 in the dataclass, while the app config is 15. Anyone who builds a
  `MatchConfig` by hand gets the wrong window.
- `demo_service.FACTOR_LABELS` has no label for `field`.
- No dead functions: `explanation_items`, `effective_chat_preference` and `ride_interest_names` are used inside the
  module only. `text_route_score` is live (used when there are no coordinates).

---

## Rubric for the AI part: current state and gap

| Rubric requirement | Current state | Gap |
|---|---|---|
| A course technique (CSP with Backtracking, MRV, Forward Checking) | none; weighted scoring + filters | the whole CSP solver, batch mode, and the overlap and one-ride-per-rider constraints |
| A course technique (Naive Bayes) | none; `interest_ai` uses a lexicon and n-grams | the model, its training script and its parameter file |
| Train/test split | exists for fares and interests, not for matching | a grouped split by driver and rider for the NB data |
| Baseline | random and "route and time only" in `evaluation/`; the baseline beats the engine on MRR | new baselines (nearest driver, current engine, Hungarian) and a pre-registered protocol |
| Error analysis | none for matching | inspection plan and per-case tables |
| Responsible AI | missing data is never penalised (tested); score "not a safety rating" in docs and UI; gender used only as a filter | fairness check across groups, calibration, gender-message leak, written discussion |
| Explainable to every team member | weighted engine is simple; docs describe it | new code must be small and hand-explainable |
| Data with an outcome | 4 real reviews; synthetic ratings are deterministic formulas of engine features | a new generator with hidden effects and noise, documented circularity |
| Deterministic hard constraints | detour is estimated at search, measured only if OSRM works; time uses departure, not pickup | a travel-time source and the ETA-at-pickup definition |

## Surprises and bugs, ranked by damage to the AI work

1. **The time constraint uses the wrong moment.** `hard_filter_reason` compares the driver's departure from A with
   the wanted time. Your decision says the driver's arrival at B. For a pickup 15 km along a route this is wrong
   by 20 to 30 minutes.
2. **No travel time can be computed offline for real user points.** Points are free clicks; the stored matrix covers
   only 23 public points and is not used by matching. The CSP's hard constraints cannot be deterministic without a
   decision here.
3. **No honest training data for Naive Bayes.** 4 real reviews. The only large synthetic rating
   (`run_objectives.true_rating`) is a noiseless formula of conversation preference, time gap and a hidden community
   that interests copy.
4. **No overlap rule and no one-ride-per-rider rule.** Both are needed as CSP constraints and as database rules at
   booking time.
5. **The 95.3% figure measures injected noise, not constraint satisfaction.** The "true" detour is the estimate
   times lognormal noise, and the estimate formula is not the agreed detour formula.
6. **The published engine-versus-baseline comparison used a 120-minute window and no detour filter**
   (`evaluation/methods.py`), not the app's 15 and 10. The baseline still won on MRR (0.945 vs 0.819, significant).
7. **When OSRM fails, the detour constraint is not enforced** (request goes through as "unverified"), and rides
   without a stored route skip the direction and detour filters entirely.
8. **Free-flow durations versus traffic factors.** The detour limit is on free-flow minutes, while pricing assumes
   real minutes are 1.5 to 2 times longer.
9. **Instant rides keep the go-online origin** for route and detour, even after the driver has moved.
10. **The docs contradict the M1 design.** `docs/PROJECT.md` and `docs/development-guide.md` describe the weighted
    engine and say "no complex ML". They must be updated when the design is accepted. I have not seen the M1
    proposal itself; this audit relies on your description of it.
11. **Gender can be inferred** from the refusal messages of the same-gender rule.
12. Small: three distance helpers, the `MatchConfig` default window of 120, and the missing `field` label in
    `demo_service`.
