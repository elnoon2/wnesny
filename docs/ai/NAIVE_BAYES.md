# The Naive Bayes match model

Trained on 2026-11-28 on the TRAIN split of the simulated data, under protocol version 1.1. The test split has not
been opened. Code: `ai_lab/naive_bayes.py` (training), `app/ai/naive_bayes.py` (scoring, standard library only),
`app/ai/nb_explanations.py` (sentences). Parameters: `app/ai/data/nb_params_v1.json`.

## 1. What it computes

The match percentage is **the expected probability of a good trip (rating 4 or 5) according to the model**. It says
nothing else about the people or the trip.

```
log_odds    = log(P(good) / P(not good))
              + sum over the evidence that is PRESENT of log(P(bin | good) / P(bin | not good))
probability = 1 / (1 + exp(-log_odds))
```

- **Naive** means: the model treats the pieces of evidence as independent once we know whether the trip was good.
  That is why it can simply add one term per variable.
- **Log space:** multiplying many numbers below 1 underflows to 0; adding logarithms does not.
- **Missing evidence is skipped:** a hidden value adds exactly 0. In Naive Bayes this is the same as a model without
  that variable, so hiding never counts against anyone (checked exactly on every variable).

## 2. Evidence (protocol v1.1: one variable per concept)

| Variable | Bins (edges from the TRAIN split) | Why it is in |
|---|---|---|
| `shared_interest_count` | 0, 1, 2, 3 or more | chosen over `jaccard` by mutual information on train (0.0305 vs 0.0297 nats) |
| `detour_min` | below 2.4, 2.4-4.9, 4.9-6.9, 6.9-8.8, 8.8 and above | always in |
| `arrival_gap_abs_min` | below 3, 3-6, 6-9, 9-12, 12 and above | chosen over the signed gap (0.0130 vs 0.0123 nats) |
| `peak_flag` | 0, 1 | kept over `hour_of_day` (protocol v1.1) |
| `conversation_pair` | same, one_depends, talkative_quiet | always in |
| `education_match` | 0, 1 (missing unless both made it public) | the control variable |
| `ride_distance_km` | below 11.8, 11.8-13.2, 13.2-16.9, 16.9-20.2, 20.2 and above | always in |

Bins: quantiles at 20, 40, 60 and 80% of the training values, rounded to one decimal (protocol section 8). Never
evidence: gender, the same-gender preference, identifiers, the hidden truth, `hour_of_day`.

**Laplace smoothing:** `P(bin | class) = (count + alpha) / (rows of the class with the value present + alpha x
bins)`. It stops a bin that is rare in training from getting probability 0 (which would make a log infinite). A value
never seen in training gets the floor `alpha / (rows + alpha x bins)` of each class. **alpha = 0.5**, chosen on the
validation split by log loss from 0.5, 1 and 2 (0.58884, 0.58884, 0.58885: practically the same).

## 3. The learned contributions (log-odds per bin)

| Variable | Bin: contribution |
|---|---|
| shared interests | 0: -0.656, 1: -0.230, 2: +0.287, 3+: +0.846 |
| detour | b0: +0.668, b1: +0.235, b2: +0.005, b3: -0.344, b4: -0.459 |
| absolute arrival gap | b0: +0.519, b1: +0.230, b2: +0.045, b3: -0.198, b4: -0.460 |
| peak | 0: +0.223, 1: -0.117 |
| conversation | same: +0.608, one_depends: -0.070, talkative_quiet: -0.662 |
| education (control) | 0: -0.020, 1: +0.053 |
| ride distance | b0: +0.001, b1: -0.110, b2: -0.055, b3: +0.040, b4: +0.165 |

Prior: P(good) = 0.6255 on train, prior log-odds = log(0.6255 / 0.3745) = +0.513.

## 4. Worked example: validation pair R0034 | D0708-1

| Evidence | Value | Bin | P(bin \| good) | P(bin \| not good) | log ratio |
|---|---|---|---:|---:|---:|
| prior | | | 0.6255 | 0.3745 | +0.5129 |
| shared interests | 0 | 0 | 0.1607 | 0.3096 | -0.6556 |
| conversation | same | same | 0.4024 | 0.2191 | +0.6082 |
| detour | 7.63 min | b3 (6.9 to 8.8) | 0.1878 | 0.2649 | -0.3441 |
| absolute gap | 5.84 min | b1 (3 to 6) | 0.2268 | 0.1803 | +0.2295 |
| ride distance | 31.70 km | b4 (20.2 and above) | 0.1839 | 0.1560 | +0.1648 |
| peak | 1 | 1 | 0.6170 | 0.6935 | -0.1170 |
| education | 0 | 0 | 0.7139 | 0.7285 | -0.0203 |
| **sum** | | | | | **+0.3785** |

`probability = 1 / (1 + e^-0.3785) = 0.594`, shown as **59%**. The simulated rating of this pair was 4 (good).
Reasons shown (|contribution| above 0.2, strongest first, at most three):
"You share no listed interests, which lowers the match." / "You both like the same amount of conversation." /
"The driver's detour is moderate, which lowers the match."

## 5. Explanation templates (`app/ai/nb_explanations.py`, for your review)

A helpful sentence is shown only when the contribution is above +0.2, the "lowers the match" form only below -0.2.

| Variable | Bin class: sentence |
|---|---|
| shared_interest_count | 0: "You share no listed interests." 1: "You share one interest." 2+: "You share several interests." |
| jaccard (not in the primary model) | low: "You share few interests." mid: "You share some interests." high: "You share many interests." |
| detour_min | low: "The driver's detour is short." mid: "...is moderate." high: "...is long." |
| arrival_gap_abs_min | low: "The pickup time matches closely." mid: "The pickup time is a few minutes off." high: "The pickup time is far from the wanted time." |
| arrival_gap_min (not in the primary model) | low: "The driver would arrive before the wanted time." mid: "...close to the wanted time." high: "...after the wanted time." |
| peak_flag | 1: "The trip is at a busy hour." 0: "The trip is outside the busy hours." |
| conversation_pair | same: "You both like the same amount of conversation." one_depends: "One of you is flexible about conversation." talkative_quiet: "One of you likes to talk and the other prefers quiet." |
| education_match | 1: "You have a similar study background." 0: "Your study backgrounds differ." |
| ride_distance_km | low: "The trip is short." mid: "The trip is of medium length." high: "The trip is long." |

A negative contribution turns the sentence into "..., which lowers the match.", so evidence that lowers the estimate
never sounds like a reason in favour.

## 6. The parameter file

`app/ai/data/nb_params_v1.json` (about 5 KB) holds the format name, protocol version 1.1 and its hash, the hash of
the training file, the seed, alpha, the evidence list, the bin edges, the prior, both likelihood tables per variable,
the Laplace floors, the explanation threshold, the mutual-information table and the training date. Its own checksum
is a 64-bit FNV-1a over the content written with sorted keys. `load_params` refuses a changed file, another format
or another protocol version. FNV-1a catches damage and hand edits; it is not a cryptographic signature.

## 7. Known weaknesses

- **Independence:** correlated evidence is counted as if it were separate. With all 10 v1 columns (the "naive full"
  diagnostic) the log-odds are too large: the Platt slope is 0.62 and the calibration error 0.069. With one
  variable per concept the slope is 1.02 and the error 0.029.
- **The interaction:** two talkative people with shared interests enjoy it more than the sum of the parts. Naive
  Bayes cannot represent this (`VALIDATION_RESULTS.md`, section 5).
- **Within-scenario blind spots:** `peak_flag` and `ride_distance_km` are almost the same for every candidate of one
  rider (same time, same trip), so they change the probability but hardly ever the order.
- **Simulated data:** the model learned the effects we wrote into the simulator (`DATA_GENERATING_MODEL.md`). Real
  riders may behave differently.
