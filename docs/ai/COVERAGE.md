# Coverage and snap error: 23 points (v1) versus 66 points (v2)

Measured on 2026-11-28 by running the code on the stored files. Nothing here is estimated by hand.

## How it was measured

**Test points.** The same grid as step B: 4,080 points every 0.005 degrees (about 500 m) over the box around the 23
original points (latitude 29.95 to 30.11, longitude 30.92 to 31.52). The box includes a lot of desert, so there is a
second set, **populated areas**: the 1,103 grid points within 3 km of one of the 14 zone centres (a centre is the mean
of the zone's original points, as in the zone catalog).

**Supported** means the nearest stored point is at most the snap limit away (straight line). The snap distances
below are over the supported points only.

**Snap error, from the real matrix.** A click is replaced by a stored point up to L km away. To see what that does
to a travel time, take every ordered pair of stored points p and n that are at most L apart (n plays the snapped
point, p the real click), and compare their stored times to and from every third point y: `|T(p,y) - T(n,y)|` and
`|T(y,p) - T(y,n)|`.

- **Typical error per snapped end** = the median over pairs of the median over y.
- **Worst error per snapped end** = the largest value over all pairs and all y.
- **Arrival time** `T(A,B)` has two snapped ends: error up to 2 × the per-end error.
- **Detour** `T(A,B) + T(B,C) + T(C,D) - T(A,D)`: B and C each appear in two legs, so the typical error is about
  4 × the typical per-end error (A and D appear once added and once subtracted, and mostly cancel). The worst case
  counts all four points in both of their legs: 8 × the worst per-end error. That bound is loose; real errors
  partly cancel.

The pairs are at least 0.6 km apart (the spacing rule), so a click much closer to its point errs less than this. The
old set has only 4, 12 and 16 such pairs at 1.0, 1.5 and 2.0 km, so its error numbers are rough.

## Results

### Whole box (4,080 test points)

| Points | Limit | Supported | Snap p50 (km) | p90 | max | Arrival error typical / worst (min) | Detour error typical / worst bound (min) |
|---|---:|---:|---:|---:|---:|---:|---:|
| v1, 23 | 1.0 | 6.0% | 0.69 | 0.94 | 1.00 | 10.6 / 10.7 | 21.3 / 42.7 |
| v1, 23 | 1.5 | 12.1% | 1.01 | 1.42 | 1.50 | 6.1 / 10.7 | 12.3 / 42.7 |
| v1, 23 | 2.0 | 19.6% | 1.32 | 1.89 | 2.00 | 4.9 / 10.7 | 9.8 / 42.7 |
| **v2, 66** | **1.0** | **14.1%** | 0.62 | 0.92 | 1.00 | 3.6 / 11.5 | 7.2 / 46.1 |
| v2, 66 | 1.5 | 21.6% | 0.83 | 1.34 | 1.50 | 3.7 / 17.3 | 7.4 / 69.0 |
| v2, 66 | 2.0 | 29.4% | 1.04 | 1.80 | 2.00 | 4.1 / 20.7 | 8.2 / 82.6 |

### Populated areas (1,103 test points within 3 km of a zone centre)

| Points | Limit | Supported | Snap p50 (km) | p90 | max |
|---|---:|---:|---:|---:|---:|
| v1, 23 | 1.0 | 20.5% | 0.69 | 0.94 | 1.00 |
| v1, 23 | 1.5 | 40.8% | 1.00 | 1.40 | 1.50 |
| v1, 23 | 2.0 | 64.7% | 1.30 | 1.86 | 2.00 |
| **v2, 66** | **1.0** | **50.3%** | 0.62 | 0.92 | 1.00 |
| v2, 66 | 1.5 | 76.0% | 0.82 | 1.33 | 1.50 |
| v2, 66 | 2.0 | 96.3% | 0.97 | 1.69 | 2.00 |

The error columns depend only on the point set and the limit, not on the area, so they are the same as in the box
table.

Without any limit, the snap distance over the populated areas is: v1 p50 1.70, p90 2.66, max 3.86 km; v2 p50 0.99,
p90 1.76, max 2.71 km.

## What this means

- **The new points more than double the coverage at the same limit**: at 1.0 km, from 20.5% to 50.3% of the
  populated areas (from 6.0% to 14.1% of the box).
- **The error is larger than step B estimated.** Step B assumed about 1.6 minutes per snapped end from an average
  speed. The real matrix shows that two points under 1 km apart can differ by up to 5.8 minutes to some destination
  (one-way streets, bridges, U-turns). The typical difference is 1.8 minutes.
- **So the 10-minute detour limit is coarse.** Typically the detour is off by about 7 minutes in either direction,
  and in rare worst cases by much more. The limits really are "model units".

## Recommendation

**Choose 1.5 km for the v2 points.** Compared with 1.0 km it covers three quarters of the populated areas instead of
half, and the typical error does not change (3.7 instead of 3.6 minutes on the arrival, 7.4 instead of 7.2 on the
detour). What grows is the rare worst case (17 instead of 12 minutes on the arrival). 2.0 km covers almost all
populated areas (96%), but the typical error starts to grow and the worst case reaches 21 minutes on the arrival.

**What it means for a user:** with 1.5 km, a pickup or drop-off up to 1.5 km from one of the 66 points is accepted,
and the rest is refused with "This location is X km from the nearest supported point". The trip is still door to
door: the rider does not walk to the stored point. The stored point is only used to look up the travel times, which
are free-flow model times with an error of a few minutes. Decision taken in step C: the default is now 1.5 km
(`app/ai/constraints.py`, `DEFAULT_MAX_SNAP_KM`).

## v3 for the site: 66 versus 231 points (2026-11-29)

Same method, on a wider box over Cairo and Giza (latitude 29.83 to 30.20, longitude 30.92 to 31.67, every 0.005
degrees: 11,325 grid points). **Populated areas** are the 3,109 grid points within 3 km of one of 55 centres: the 14
v2 zone centres (mean of each zone's v2 points) and the 41 area centres of `tools/build_travel_matrix_v3.py`. Snap
limit 1.5 km.

| Points | Populated points supported | Snap p50 (km) | p90 | max |
|---|---|---|---|---|
| v2, 66 | 843 of 3,109 = 27.1% | 0.81 | 1.34 | 1.50 |
| **v3, 231** | **2,521 of 3,109 = 81.1%** | 0.73 | 1.30 | 1.50 |

The 19% still outside are mostly the outer edge of each 3 km circle and the gaps between the new areas. The site
shades the covered area on every map and warns at once when a point is outside it. The frozen evaluation keeps the
v2 numbers above.
