# Walkthrough for the oral exam: the simulated data and the evaluation protocol (step C)

Read with the code open. The data is described in `DATA_GENERATING_MODEL.md`, the rules for the evaluation in
`EVALUATION_PROTOCOL.md`.

## 1. The modules

| Module | Purpose | Key functions |
|---|---|---|
| `ai_lab/config.py` | every setting in one frozen `Config`; the latent model's coefficients in ONE table, each an ASSUMPTION with a reason | `Config`, `Config.quick`, `COEFFICIENTS`, `coef` |
| `ai_lab/vocab.py` | the app's real vocabularies (interests, conversation, gender, education), copied so ai_lab needs no Flask; a test checks they equal the app's | constants only |
| `ai_lab/dictionary.py` | the single source of truth for every exported column: type, unit, missing meaning, role; writes `data_dictionary.md` and `.csv` | `COLUMNS`, `EVIDENCE_COLUMNS`, `write_dictionary` |
| `ai_lab/world.py` | people, splits, hubs and corridors, places, times, rides, requests: "who and where" | `make_people`, `assign_splits`, `choose_corridors`, `place_near`, `draw_time`, `make_rides`, `make_requests` |
| `ai_lab/candidates.py` | the feasible rides of each rider, with the app's real constraints | `time_window`, `find_candidates` |
| `ai_lab/outcome.py` | the latent satisfaction and the rating: "how good would the trip be" | `jaccard`, `conversation_pair`, `latent_without_intercept`, `calibrate_intercept`, `ratings` |
| `ai_lab/generate.py` | runs everything, masks, writes the two files | `generate`, `pair_rows`, `add_outcome`, `to_csv_text`, `write_outputs` |
| `ai_lab/sanity.py` | checks the data before any model: rates, correlations, the control | `report`, `education_control` |
| `ai_lab/splits.py` | loaders; the test split is locked unless `final=True` and every opening is logged | `load_train`, `load_validation`, `load_test` |
| `ai_lab/protocol.py` | freezes the protocol and config by SHA-256 and verifies them | `freeze`, `verify` |

## 2. Design decisions and rejected alternatives

| Decision | Rejected alternative | Why |
|---|---|---|
| Simulate | wait for real data | there is none, and real ratings with interests and gender are personal data |
| An independent latent model for the outcome | reuse the app's weighted score as the truth | the model would only learn our engine back (circular in the worst way); a test proves the labels ignore `MATCH_WEIGHTS` |
| Hidden community, driver and rider effects, noise | outcome = a formula of visible columns | the model must not be able to rediscover the formula exactly |
| An interaction (both talkative x Jaccard) | only additive terms | Naive Bayes cannot represent it, so we can measure what that costs |
| Education with coefficient exactly 0 | no control | a variable with no effect shows whether the model invents effects |
| Hide values (missing) | delete the rows, or put 0 | deleting changes who is in the data; 0 claims "no shared interests", which is false |
| Split people before searching candidates | split rows at random | a driver in train and test would leak their hidden quality into the test score |
| Only feasible pairs, from the real constraints | all pairs | the model will only rank feasible rides in the app |
| Corridors, waves and "demand follows supply" | uniform random places and times | almost no rider had 3 feasible rides (89% dropped in a first try) |
| b0 calibrated by a quantile | b0 chosen by hand | a closed form: one line, exact rate |
| Protocol frozen by hash before any model | write the rules after seeing results | pre-registration stops us from choosing the rules that make our model look good |
| Locked test loader with a log | trust ourselves | an accidental peek is impossible, and every opening is visible |

## 3. Changing a parameter and rerunning

1. Edit `ai_lab/config.py` (for example `noise_sd`).
2. `venv-analysis\Scripts\python -m ai_lab.generate` (about 100 seconds) and `python -m ai_lab.sanity`.
3. The protocol freeze now fails (`python -m ai_lab.protocol verify`): the config changed. Raise the version in
   `EVALUATION_PROTOCOL.md`, write the reason in its change log, and run `python -m ai_lab.protocol freeze <date>`.
   This is on purpose: every change of the data rules is visible.

## 4. Likely viva questions

1. **Why simulate?** No real compatibility data exists for this app, and real ratings with interests and gender are
   personal data. A simulation also tells us the truth, so we can check the model.
2. **Isn't that circular?** Yes, partly. We chose the effects, so the model will find them. The results show that the
   method works under our assumptions, not what real riders want.
3. **Why a control variable?** Education has a true effect of exactly 0. If the model gives it weight, it is finding
   effects that are not there. On the data, the association is +0.02 with p = 0.17: nothing.
4. **Why hide values instead of deleting them?** Deleting riders who hide interests changes who is in the data.
   Putting 0 would say "no shared interests", which is a lie. Missing is the honest value, and Naive Bayes can skip it.
5. **Why split by driver and rider, not by row?** A driver's hidden quality is in all of their rows. If the same
   driver were in train and test, the test score would be too optimistic.
6. **Why only feasible pairs?** The app never ranks an infeasible ride, so training on them would teach the wrong
   thing. Every exported pair is re-checked by `check_all` in a test.
7. **Why the interaction?** Two talkative people with shared interests enjoy the ride much more. Naive Bayes
   multiplies independent evidence and cannot see this; the error analysis will show how much it loses.
8. **Why was the protocol written before the model?** So the metrics, the baseline, the tests and the success bar
   could not be chosen after seeing which ones make Naive Bayes look good.
9. **What is the primary hypothesis?** Naive Bayes has a higher mean NDCG@3 than the route-and-time baseline on the
   test split, by at least 0.03, significant after Holm correction.
10. **Why 0.03?** On validation a random ranking scores 0.71 and a perfect one 1.00. 0.03 is about a tenth of that
    gap.
11. **What if the baseline wins?** It is reported and analysed. The protocol says so in writing.
12. **Why resample riders, not rows?** Rows of one rider share the rider and the request; they are not independent.
    Resampling rows would make the confidence intervals too narrow.
13. **Why are so many riders dropped?** 1,100 of 3,000 had fewer than 3 feasible rides (wrong direction, detour,
    time or the same-gender rule). A ranking of fewer than 3 is not a useful test of "the best three".
14. **Is gender used?** Only as an analysis-only column for the fairness check. It is not model evidence; a test
    checks the evidence list.

## 5. What you must read, run and rewrite yourself

**Read:** `ai_lab/config.py`, `ai_lab/outcome.py`, `ai_lab/candidates.py`, `ai_lab/generate.py` (`pair_rows`,
`add_outcome`), `ai_lab/splits.py`, `ai_lab/protocol.py`, `docs/ai/EVALUATION_PROTOCOL.md`.

**Run:**

```powershell
venv-analysis\Scripts\python -m ai_lab.generate --quick --out $env:TEMP\wnesny_quick
```

```powershell
venv-analysis\Scripts\python -m ai_lab.sanity
```

```powershell
venv-analysis\Scripts\python -m ai_lab.protocol verify
```

```powershell
venv-analysis\Scripts\python -m pytest tests\test_ai_lab_generator.py tests\test_ai_lab_protocol.py -v
```

**Compute by hand:** one row of `pairs.csv` with its row in `hidden_truth.csv`: add up u from the table in
`DATA_GENERATING_MODEL.md` section 4 and check the rating.

**Rewrite by hand, without any tool:**

1. `jaccard` and `conversation_pair`.
2. `calibrate_intercept` (why a quantile gives the exact positive rate).
3. `ratings` (cut-points to stars).
4. `assign_splits`.
5. The masking lines in `pair_rows` (hidden means missing, never 0).
