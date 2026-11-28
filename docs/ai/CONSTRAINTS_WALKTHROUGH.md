# Walkthrough for the oral exam: travel times and hard constraints

Updated in step B2: the v2 matrix (66 points), the snap limit only in `Limits`, the new constraint `pickup_dropoff_distinct` (12 constraint functions in total) and the new rider busy interval.

Read this with the code open: `app/ai/travel_time.py` and `app/ai/constraints.py`.

## 1. What each function does, and why

### travel_time.py

| Function | What | Why |
|---|---|---|
| `haversine_km` | straight-line distance between two points on a sphere | only to find the nearest stored point; never used as a travel time |
| `TravelTimeModel.from_data` | builds a model from plain lists, checks ids, pairs and signs | tests can build a 4-point world with known answers; bad data fails early |
| `TravelTimeModel.from_files` | reads the v2 point file and matrix file (`app/ai/data/`), checks they list the same ids | the default; files sit next to the code, so a fresh clone works |
| `TravelTimeModel.from_v1_file` | reads the old `zone_routes.json`, converts seconds and metres | the old 23 points still load for comparison |
| `nearest` | nearest stored point, ties to the smaller id | the order of the list must never change the answer |
| `snap` | `nearest`, refused beyond the `max_snap_km` argument | we never invent a time for a place we know nothing about; the limit is a rule, so it lives in `Limits`, not in the data |
| `minutes`, `km` | directed lookup, 0 for the same point, `MissingPair` otherwise | streets are one-way, so X → Y and Y → X differ |
| `leg_minutes` | snap both ends, then look up | callers also get the snap distances, to report how approximate it is |

### constraints.py

| Function | What | Why |
|---|---|---|
| `RideOffer`, `RideRequest`, `Limits` | plain frozen dataclasses | no database objects: the same code runs in the app, the solver, training and tests |
| `plan_trip` | snaps A, B, C, D once and reads the seven times needed | constraints 7 to 11 share these numbers; reading them once is clearer and faster |
| `ride_is_open_and_future` ... `gender_preference_ok` | constraints 1 to 5 | cheap checks with no travel times, so they run first |
| `locations_supported` | constraint 6 | without supported points there are no times, so 7 to 12 cannot be checked |
| `pickup_dropoff_distinct` | constraint 7: B and C must snap to different points | otherwise every time between them is 0 and the trip says nothing true |
| `direction_valid` | forward order not worse than reverse order | a matrix has no "line" to project onto, so we compare the two orders instead |
| `detour_within_limit` | the agreed detour formula | the exact definition from the proposal, not an estimate |
| `arrival_time_ok` | arrival at the pickup within 15 minutes | the rider waits at the pickup, not at the driver's start |
| `no_overlap_driver`, `no_overlap_rider` | half-open interval check against confirmed bookings | one person cannot be in two cars at once |
| `rider_interval` | `[min(wanted, arrival at B), arrival at C)` | a rider whose driver is late is already waiting at the pickup, so that time is taken too |
| `intervals_overlap` | `s1 < e2 and s2 < e1`, empty intervals never overlap | touching trips (one ends as the next starts) are fine |
| `check_all` | runs everything, explains everything | to show a user or examiner every reason, not just the first |
| `first_violation` | stops at the first failure | for filtering many pairs quickly in the solver |

## 2. Design decisions and the alternatives we rejected

| Decision | Rejected alternative | Why |
|---|---|---|
| One stored matrix, offline | live OSRM per request | OSRM can fail or change; constraints must be deterministic and testable |
| Snap to the nearest point within 1.5 km (1.0 km before step C) | snap at any distance | a far snap would give a time for a different place |
| Refuse unsupported places | accept as "unverified" (what the app does today) | an unchecked constraint is not a constraint |
| Free-flow minutes as stored | apply a traffic factor | your decision: one unit everywhere; the limits are model units |
| Direction by comparing two orders | project points on the route polyline (old engine) | the matrix has no polyline; comparing orders uses only the same T values |
| Tie in direction is valid | tie is invalid | when both orders cost the same, the order asked for is not worse |
| Half-open intervals | closed intervals | with closed intervals, a trip ending at 09:00 would clash with one starting at 09:00 |
| Clamp detour at 0 | allow negative detours | a matrix can break the triangle rule; a negative detour would mean "the rider saves the driver time", which we do not model |
| More stored points (66, step B2) | a larger snap limit on 23 points | coverage grows while the snap error stays about the same (`COVERAGE.md`) |
| Snap limit only in `Limits` | a default in the model too | two defaults can disagree; one place is easier to explain and test |
| Refuse pickup and drop-off on one point | allow a 0-minute trip | the numbers would be meaningless |
| Rider busy from `min(wanted, arrival)` | from the arrival only (step B) | a rider waiting for a late driver cannot be in another car |
| Plain dataclasses, standard library only | pass ORM objects | the module must run without Flask or a database, in the solver and in training |
| `now` passed in | read the clock | tests must give the same answer every time |
| Neutral reason for gender and block refusals | say which preference failed | the reason must not reveal the other person's private data |

## 3. Likely viva questions

1. **Why free-flow minutes?** It is the unit stored in the matrix and the one decision you took. Real traffic is
   1.5 to 2 times slower (`pricing.py`), so "10 minutes" is a model unit, not a promise. Using one unit everywhere
   keeps the rules consistent and testable.
2. **Why snapping?** Users click anywhere, but we only know road times between 23 stored points. Snapping maps a
   click to the stored point it stands for, and refuses it if no point is close enough.
3. **What does the approximation cost?** Measured on the real matrix (`COVERAGE.md`): two stored points under
   1 km apart differ by 1.8 minutes typically and up to 5.8 minutes to some destination. So with the 1.5 km
   limit the arrival time is typically off by about 3.7 minutes and the detour by about 7.4, and the rare worst cases
   are much larger. With the 66 points, 1.5 km covers three quarters of the populated areas (22% of the whole box).
4. **Why does the detour use the matrix, not a straight line?** Roads are not straight. The old straight-line
   estimate accepted a real 31-minute detour and refused a real 1-minute one (`CONSTRAINTS_VS_CURRENT.md`, cases 3
   and 4).
5. **Why is the detour never negative?** If the matrix broke the triangle rule, the formula could go below 0. We
   clamp it at 0. The real matrix has no such case (checked on all triples).
6. **How is direction decided without a map line?** We compute the detour for pickup-then-drop-off and for
   drop-off-then-pickup. If the order asked for costs more, the rider is going the wrong way.
7. **Why arrival at the pickup and not the departure?** The rider waits at B. A driver who leaves on time but needs
   23 minutes to reach B is 23 minutes late for the rider.
8. **Why half-open intervals?** So that back-to-back trips are allowed: `[8:00, 9:00)` and `[9:00, 10:00)` do not
   share any moment.
9. **What happens with missing information?** It is never a violation by itself. No wanted time: the time rule does
   not apply. No gender and no preference: allowed. No bookings: no overlap.
10. **How do you know the gender rule matches the app?** A test runs both functions on all 36 combinations of gender
    and preference and checks that they always agree.
11. **Why check every constraint instead of stopping at the first?** `check_all` explains a decision fully;
    `first_violation` is the fast version for filtering.
12. **Is any of this AI?** These are the constraints of a CSP. The search (Backtracking, MRV, Forward Checking) that
    uses them comes in the next step. Here we define the domains: a ride is in a rider's domain only if every
    constraint passes.
13. **Why did you add points instead of raising the snap limit?** Coverage grows either way, but a bigger limit
    replaces a click by a point farther away. Adding points keeps the replacement close (`COVERAGE.md`).
14. **Why does a late driver make the rider busy earlier?** The rider is at the pickup from the wanted time. If the
    driver arrives 10 minutes late, those 10 minutes are spent waiting and cannot be used for another trip. An early
    driver changes nothing for the rider.

## 4. What you must read, run and rewrite yourself

**Read:** `app/ai/travel_time.py` (all of it), `app/ai/constraints.py` (all of it), the test files
`tests/test_ai_*.py`, and the point-selection part of `tools/build_travel_matrix.py` (`ring_candidates`,
`select_points`, `blocks`, `validate`).

**Run:**

```powershell
venv\Scripts\python -m pytest tests\test_ai_travel_time.py tests\test_ai_constraints.py tests\test_ai_constraints_vs_current.py tests\test_ai_matrix_v2.py -v
```

```powershell
venv\Scripts\python -m tools.build_travel_matrix --dry-run
```

Then change one number in a test (for example the detour limit) and watch the right test fail.

**Compute by hand:** example 1 in `CONSTRAINTS.md` (detour 5.30, reverse 8.29, arrival 08:23:01) and the boundary
cases (10 passes, 10.01 fails; 15 passes, 15.01 fails).

**Rewrite by hand, without any tool**, so you can defend it:

1. `haversine_km` and `nearest` (with the tie rule).
2. `intervals_overlap`.
3. `detour_within_limit`, `direction_valid` and `arrival_time_ok`.
4. `_person_accepts` and `gender_preference_ok`.
5. `pickup_dropoff_distinct` and `rider_interval`.
