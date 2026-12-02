# Hard constraints (`app/ai/constraints.py`)

A rider can share a driver's trip only if **every** constraint below is satisfied. Each constraint is one pure
function that returns `ConstraintResult(name, satisfied, value, limit, reason, checked)`. `reason` is one plain
sentence.

## Notation and units

- A = driver's origin, B = rider's pickup, C = rider's drop-off, D = driver's destination. Points are
  (latitude, longitude) in degrees. Each is snapped to a stored point (`TRAVEL_TIME.md`).
- `T(X, Y)` = stored free-flow **minutes** from X to Y. Distances are in **km**.
- `detour_min = max(0, T(A,B) + T(B,C) + T(C,D) - T(A,D))`
- `reverse_detour_min = max(0, T(A,C) + T(C,B) + T(B,D) - T(A,D))`
- `arrival = departure + T(A,B)`; `gap_min = arrival - wanted` (signed; positive means late)
- Driver busy: `[departure, departure + T(A,B) + T(B,C) + T(C,D))`. Rider busy:
  `[min(wanted, arrival at B), arrival at C)` (since step B2; without a wanted time it starts at the arrival).
  Intervals are **half-open**: touching intervals do not overlap, and an empty interval overlaps nothing.
- Limits: `max_detour_min = 10`, `max_time_gap_min = 15`, `max_snap_km = 1.5` (1.0 before step C). `now` is passed in. `Limits` is the
  only place the snap limit is set (since step B2 the travel-time model has none).
- "Equal to the limit passes." Comparisons allow 0.000001 minutes for floating-point rounding.

All minutes are model units: free-flow and snapped. Real in-traffic times are longer.

## The constraints, in the order they run

Cheap checks first; the travel-time checks run only when all four points are supported.

| # | Function | Satisfied when | Rejection reason |
|---|---|---|---|
| 1 | `ride_is_open_and_future` | `is_open` and `departure > now` | "This ride is no longer open." / "This ride has already departed." |
| 2 | `seat_is_free` | `seat_free` (one seat per ride) | "This ride already has an accepted passenger." |
| 3 | `not_own_ride` | `driver_id != rider_id` | "You cannot request your own ride." |
| 4 | `not_blocked` | neither `(driver, rider)` nor `(rider, driver)` is in `blocked` | "This ride is not available for this request." |
| 5 | `gender_preference_ok` | the app's same-gender rule (below) | "This ride is not available for this request." |
| 6 | `locations_supported` | A, B, C, D each snap within `max_snap_km` | "The pickup: this location is 4.9 km from the nearest supported point; the limit is 1.5 km." |
| 7 | `pickup_dropoff_distinct` | B and C snap to different stored points | "Pickup and drop-off are too close together." |
| 8 | `direction_valid` | `detour_min <= reverse_detour_min` (a tie is valid) | "The rider is travelling the opposite way to the driver." |
| 9 | `detour_within_limit` | `detour_min <= 10` | "The driver would detour 14 minutes; the limit is 10." |
| 10 | `arrival_time_ok` | `abs(gap_min) <= 15`, or no wanted time given | "The driver would reach the pickup 23.02 minutes after the wanted time; the limit is 15." |
| 11 | `no_overlap_driver` | the driver interval overlaps no confirmed driver interval | "The driver already has a confirmed trip at that time." |
| 12 | `no_overlap_rider` | the rider interval overlaps no confirmed rider interval | "You already have a confirmed trip at that time." |

There are **12 constraint functions** (11 in step B; step B2 added number 7). Constraints 11 and 12 are the one rule
"no overlapping bookings", written once for each person, so they are reported separately. When 6 fails, 7 to 12 are
returned with `checked=False` ("Not checked, because a location is not supported.") and are not counted as separate
violations. Constraint 7 needs the snapped points but only compares two ids, so it is the first of them.

**Why `pickup_dropoff_distinct`.** If the pickup and the drop-off snap to the same stored point, every time between
them is 0: the trip would cost the driver nothing and both orders would tie. The answer would say nothing true about
the ride, so the request is refused.

**Same-gender rule (mirrors `app/services/gender_service.pair_allowed` exactly).** Gender is `"female"`, `"male"`
or `None`. A person "accepts" the other if they do not have `same_gender_only`, or if both genders are set and equal.
The pair is allowed when both accept each other. So a person with no gender never matches someone who has the
preference on. A test compares the new function with the app's function on all 36 combinations. The result keeps
`value` and `limit` empty, and the reason is the same neutral sentence used for blocks, so it reveals nothing about
the other person.

**Rider busy interval (step B2).** The rider is busy from `min(wanted, arrival at B)` to the arrival at C. If the
driver is late, the rider is already waiting at the pickup from the wanted time, and that wait now counts. Example
(departure 08:00, `T(A,B) = 10`, `T(B,C) = 20`):

```
rider wanted 08:00, driver arrives 08:10 (10 minutes late)
rider busy = [min(08:00, 08:10), 08:30) = [08:00, 08:30)        step B rule: [08:10, 08:30)
a confirmed booking 07:50-08:05 now clashes (it did not before)
```

If the driver is **early** (wanted 08:20, arrival 08:10), the minimum is the arrival, so nothing changes: the rider
gets in at 08:10. The early driver's wait is already inside the driver's interval, which starts at the departure.

**Missing information is never a violation by itself.** No wanted time means the time rule does not apply. No
gender and no preference pass. Empty busy lists pass.

## Running them

- `check_all(offer, request, model, limits, blocked)` runs all 11 and returns a `FeasibilityReport`: `feasible`,
  every result in order, `violated` (names), and the derived numbers `detour_min`, `arrival`, `gap_min`, `snap_km`
  (for A, B, C, D) and `driver_trip_min`.
- `first_violation(...)` returns the first failed result, or `None`. It stops early and reads travel times only if
  the cheap checks pass. Use it for fast filtering.

## Worked examples on the stored matrix

Computed by running the code on the **v1** (23-point) matrix, as in step B. Departure 08:00 in all cases; minutes
rounded to two decimals. The v2 matrix was fetched five days later and OSRM's data changed a little: 131 of the 506
pairs of original points differ, by at most 1.38 minutes (example 1: `T(A,B)` 23.30 instead of 23.02, reverse
detour 8.33 instead of 8.29). Every outcome below is the same on v2.

**Example 1. Driver Sheikh Zayed (Arkan Plaza) to Tahrir Square, rider Mostafa Mahmoud Square (Mohandessin) to
Dokki Square.**

```
T(A,B) = 23.02   T(B,C) = 4.95   T(C,D) = 3.50   T(A,D) = 26.17
detour = 23.02 + 4.95 + 3.50 - 26.17 = 5.30 minutes          (limit 10: passes)
reverse: T(A,C) + T(C,B) + T(B,D) - T(A,D) = 27.05 + 3.18 + 4.23 - 26.17 = 8.29  (5.30 <= 8.29: right direction)
arrival = 08:00 + 23.02 min = 08:23:01
driver busy [08:00, 08:31:28), rider busy [08:23:01, 08:27:58)
```

If the rider wanted 08:00, the gap is +23.02 minutes and the time rule fails. The old rule (departure 08:00 versus
08:00) would have passed. If the rider wanted 08:15, the gap is +8.02 and it passes.

**Example 2. Same driver, rider Mohandessin to Ramses Station.**

```
detour = 23.02 + 7.63 + 3.67 - 26.17 = 8.15 minutes   (passes)
reverse = 30.00 + 6.25 + 4.23 - 26.17 = 14.31         (8.15 <= 14.31: right direction)
```

**Example 3. Driver Middle Plateau (Mokattam) to El Hosary Square (6th of October), rider Maadi Metro to the Great
Pyramid.**

```
detour = 15.90 + 25.93 + 26.45 - 37.13 = 31.15 minutes  (limit 10: fails)
```

**Example 4. Driver Grand Egyptian Museum to Ain Shams University, rider Mohandessin to Dokki.**

```
forward detour = 15.52 + 4.95 + 9.45 - 25.32 = 4.60
reverse detour = 15.87 + 3.18 + 10.20 - 25.32 = 3.93   (4.60 > 3.93: wrong direction, refused)
```

The rider's detour alone (4.6) is within the limit, but dropping them off first would cost the driver less. The order
asked for is the wrong way along this driver's trip.

## Accepted and rejected cases

| Case | Result | Reason |
|---|---|---|
| Example 1, no wanted time | accepted | detour 5.30, right direction, no bookings |
| Example 1, wanted 08:00 | rejected | "The driver would reach the pickup 23.02 minutes after the wanted time; the limit is 15." |
| Example 1, driver booked 08:20 to 09:00 | rejected | "The driver already has a confirmed trip at that time." |
| Example 1, rider booked 08:20 to 08:40 | rejected | "You already have a confirmed trip at that time." |
| Example 1, rider booked 08:27:58 to 09:00 | accepted | touching intervals do not overlap |
| Example 3 | rejected | "The driver would detour 31.15 minutes; the limit is 10." |
| Example 4 | rejected | "The rider is travelling the opposite way to the driver." |
| Pickup halfway between Sheikh Zayed and Mohandessin | rejected | "The pickup: this location is 4.9 km from the nearest supported point; the limit is 1.5 km." |
| Driver with the same-gender preference, rider of the other gender | rejected | "This ride is not available for this request." |
| Rider is the driver | rejected | "You cannot request your own ride." |
| Pickup and drop-off both snap to Tahrir Square | rejected | "Pickup and drop-off are too close together." |

The pinned tests are in `tests/test_ai_constraints.py` (hand-made matrices) and
`tests/test_ai_constraints_vs_current.py` (the stored matrix).
