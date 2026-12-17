# AI use log

One entry per use of an AI tool on this project: what it produced, how it was checked, and who reviewed it.

## 2026-11-28: AI audit and design document

- **Tool:** Claude Code (model Claude Opus 5.5).
- **What was generated:**
  - `docs/ai/AUDIT.md`: a read-only audit of the current matching engine, its constraints, the travel-time data,
    the data available for a Naive Bayes model, dependencies and bugs.
  - `docs/ai/AI_DESIGN.md`: the design of the CSP assignment (Backtracking, MRV, Forward Checking) and the Naive
    Bayes ranking, the validation, the data plan, the pre-registered evaluation protocol, the Responsible AI plan
    and the implementation plan.
  - `docs/ai/OPEN_QUESTIONS.md`: the decisions to take before implementation.
  - This log file.
- **Checks run:**
  - Read the source of `app/services/matching_service.py`, `request_service.py`, `ride_service.py`,
    `instant_service.py`, `gender_service.py`, `zone_service.py`, `pricing.py`, the models, `app/config.py`,
    `evaluation/matching/run_objectives.py`, `evaluation/synthetic.py`, `evaluation/methods.py`, the zone catalog
    and the stored route matrix.
  - Reproduced the "95.3%" objective offline with a read-only script outside the repository (it imports the
    evaluation module's own functions and writes no file): 947 of 994 matches, all 47 failures on the detour.
  - Counted the modules and tests that depend on the matching functions with `grep`.
  - Did not open the development database, use the network, install anything, or change any other file. The full
    test suite had passed the day before (1,218 passed, 2 skipped); it was not re-run because no code changed.
- **Not verified:** the M1 proposal file itself was not available; the audit relies on the description given in the
  request.
- **Reviewed and understood by:**

## 2026-11-28: Step B, travel-time model and hard constraints

- **Tool:** Claude Code (model Claude Opus 5.5).
- **What was generated:**
  - `app/ai/__init__.py`, `app/ai/travel_time.py` (snapping and directed lookups on the stored matrix),
    `app/ai/constraints.py` (11 constraint functions, `check_all`, `first_violation`). Standard library only, not
    wired into the Flask app.
  - `tests/test_ai_travel_time.py`, `tests/test_ai_constraints.py`, `tests/test_ai_constraints_vs_current.py`
    (111 tests).
  - `docs/ai/TRAVEL_TIME.md`, `docs/ai/CONSTRAINTS.md`, `docs/ai/CONSTRAINTS_VS_CURRENT.md`,
    `docs/ai/CONSTRAINTS_WALKTHROUGH.md`.
- **Checks run:**
  - Full test suite: 1,329 passed, 2 skipped (the 1,218 earlier tests still pass).
  - Statistics of the stored matrix computed by scripts outside the repository: 23 points, 506 pairs, no missing
    pair, no negative value, no triangle-rule violation; nearest-neighbour spacing; snap distances on a 4,080-point
    grid; free-flow speeds.
  - The old hard filter and the new constraints were both run on all 212,520 combinations of four stored points
    (no wanted time): 2,687 old-pass/new-refuse, 2,875 old-refuse/new-pass.
  - Every number in the worked examples was produced by running the code.
  - Did not change any existing file except this log, did not open the development database, use the network,
    install anything or commit.
- **Corrections to the earlier documents:** the stored matrix is NOT in Git (the whole `simulation/` folder is
  untracked), although `README.md` and `AI_DESIGN.md` section D say it is. `AI_DESIGN.md` section B.3 says the
  direction rule (U4) is implied by the detour rule; that is false (`CONSTRAINTS.md`, example 4).
- **Reviewed and understood by:**

## 2026-11-28: Step B2, more stored points (v2 travel-time matrix)

- **Tool:** Claude Code (model Claude Opus 5.5).
- **What was generated:**
  - `tools/__init__.py`, `tools/build_travel_matrix.py` (point selection, polite OSRM fetch with a disk cache,
    validation, atomic writes, `--dry-run`), `tools/.cache/.gitignore` (keeps the response cache out of Git).
  - `app/ai/data/travel_points_v2.json`, `travel_matrix_v2.json`, `travel_matrix_v2.meta.json`: produced by running
    the script once against `https://router.project-osrm.org` (66 points, 60 requests, 1.1 minutes).
  - Changes to step B code: `app/ai/travel_time.py` (v2 loader is the default, `from_v1_file` for the 23 points, no
    snap limit in the model), `app/ai/constraints.py` (`DEFAULT_MAX_SNAP_KM` moved here, new
    `pickup_dropoff_distinct`, rider busy interval `[min(wanted, arrival), arrival at C)`).
  - Tests: new `tests/test_ai_matrix_v2.py`; step B tests updated where they assumed 23 points, the old default or
    the model's own snap limit, plus new tests for the two constraint changes.
  - Docs: new `docs/ai/COVERAGE.md`; updated `TRAVEL_TIME.md`, `CONSTRAINTS.md`, `CONSTRAINTS_WALKTHROUGH.md`.
- **Checks run:**
  - OSRM usage rules read on 2026-11-28 (demo server wiki: at most 1 request per second; older policy page: an
    identifying User-Agent). No table size limit is documented; blocks of 20 x 20 (at most 40 coordinates) were used
    and no "TooBig" answer was received.
  - Validation of the fetched matrix: 4,290 ordered pairs, no missing or negative value, zeros on the diagonal,
    0 triangle violations over 5% (274,560 triples).
  - Coverage and snap error measured by scripts outside the repository (`COVERAGE.md`).
  - Full test suite run after the changes (result in the step report).
  - No existing file under `app/` (outside `app/ai/`), `migrations/`, `data/`, `simulation/` or `evaluation/` was
    changed; the development database was not opened; nothing was installed or committed.
- **Corrections to our own documents (Task 6):**
  - `README.md`, old: "The OSRM matrix and the zone catalog are in Git, so all of this works offline except
    `profile_boston`, which needs the Kaggle CSV." New: "The old OSRM matrix and the zone catalog (`simulation/`) have
    never been committed: they exist only in this working copy, and all of this works offline only while they are
    present (except `profile_boston`, which needs the Kaggle CSV). The AI travel-time files in `app/ai/data/`
    (66 points, small JSON files) are meant to be committed with the code."
  - `docs/ai/AI_DESIGN.md` section D, old: "exact, fast, reproducible, already in Git, verified". New: "exact, fast,
    reproducible, verified; the `simulation/` file was never committed, the v2 files in `app/ai/data/` are meant to
    be".
  - `docs/ai/AI_DESIGN.md` section B.3, old: "| U4 | Direction | implied by U2 for real travel times; checked
    explicitly only if T is missing |". New: "| U4 | Direction | a separate constraint: pickup before drop-off must
    not cost more detour than the reverse order. It does not follow from U2: in `CONSTRAINTS.md` example 4 the
    detour is 4.60 minutes (within the limit) but the reverse order costs 3.93 |".
- **Also corrected:** the step B error budget in `TRAVEL_TIME.md` (about 1.6 minutes per snapped end, from an
  average speed) was too optimistic; measured on the real matrix it is 1.8 minutes typically and up to 5.8 minutes
  for points under 1 km apart. A note was added; the old text was kept.
- **Reviewed and understood by:**

## 2026-11-28: Step C, simulated training data and the pre-registered evaluation protocol

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Environment:** `venv-analysis` was broken (created on another computer). With the user's approval it was rebuilt
  with Python 3.14 and the packages of `requirements.txt` and `evaluation/requirements-analysis.txt` (numpy 2.5.5,
  pandas 3.1.1, scipy 1.18.1, statsmodels 0.15.0). The broken folders were renamed `venv.broken-1` and
  `venv-analysis.broken-1`, which `.gitignore` already ignores.
- **What was generated:**
  - `ai_lab/`: `config.py`, `vocab.py`, `dictionary.py`, `world.py`, `candidates.py`, `outcome.py`,
    `generate.py`, `sanity.py`, `splits.py`, `protocol.py`; generated `data_dictionary.md` and `.csv`;
    `ai_lab/data/pairs.csv` (15,403 rows), `hidden_truth.csv`, `generation_summary.json`.
  - `docs/ai/DATA_GENERATING_MODEL.md`, `docs/ai/EVALUATION_PROTOCOL.md` (version 1),
    `docs/ai/protocol_freeze.json`, `docs/ai/DATA_WALKTHROUGH.md`.
  - Tests: `tests/test_ai_lab_generator.py`, `tests/test_ai_lab_protocol.py` (behind `pytest.importorskip`).
- **Checks run:** sanity report (positive rate 0.620, education control difference +0.020, p = 0.17); every
  exported pair re-checked with `check_all` (quick data); the full test suite in `venv` (no analysis packages)
  and in `venv-analysis` (results in the step report); protocol freeze verified.
- **Task 0, edits for the 1.5 km default (old text, then new text):**
  - `app/ai/constraints.py`: comment "... 1.0 km keeps the snap error small next to the 10- and 15-minute limits;
    docs/ai/COVERAGE.md measures 1.0, 1.5 and 2.0 km." and `DEFAULT_MAX_SNAP_KM = 1.0`, now "... 1.5 km covers
    about three quarters of the populated areas with the 66 points, with the same typical error as 1.0 km
    (docs/ai/COVERAGE.md)." and `DEFAULT_MAX_SNAP_KM = 1.5`.
  - `tests/test_ai_matrix_v2.py`: `... == c.DEFAULT_MAX_SNAP_KM == 1.0`, now `... == 1.5`.
  - `tests/test_ai_constraints.py`: new test `test_default_snap_limit_is_one_point_five_km`.
  - `docs/ai/CONSTRAINTS.md`: "`max_snap_km = 1.0`. `now` is passed in." now "`max_snap_km = 1.5` (1.0 before
    step C). `now` is passed in."; in two example reasons "the limit is 1.0 km." now "the limit is 1.5 km.".
  - `docs/ai/COVERAGE.md`: "The default stays 1.0 km until you decide" now "Decision taken in step C: the default
    is now 1.5 km".
  - `docs/ai/TRAVEL_TIME.md`: "(default still 1.0 km)" now "(default 1.5 km since step C)"; "**Default chosen:
    1.0 km** (`DEFAULT_MAX_SNAP_KM`). Reasons:" now "**Default chosen in step B: 1.0 km** (`DEFAULT_MAX_SNAP_KM`;
    changed to 1.5 km in step C with the 66 points, see `COVERAGE.md`). Reasons:".
  - `docs/ai/CONSTRAINTS_WALKTHROUGH.md`: "Snap to the nearest point within 1.0 km" now "within 1.5 km (1.0 km
    before step C)"; viva answer 3 "So with 1.0 km the arrival time is typically off by about 3.6 minutes and the
    detour by about 7 ... 1.0 km covers half of the populated areas (14% of the whole box)." now "So with the
    1.5 km limit the arrival time is typically off by about 3.7 minutes and the detour by about 7.4 ... 1.5 km
    covers three quarters of the populated areas (22% of the whole box).".
- **Reviewed and understood by:**

## 2026-11-28: Step D, the Naive Bayes model on train and validation (test split closed)

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Protocol amendment v1.1:** decided by the project owner before any model was trained. Version 1 kept as
  `docs/ai/EVALUATION_PROTOCOL_v1.md` and `docs/ai/protocol_freeze_v1.json`; `EVALUATION_PROTOCOL.md` is version 1.1
  with a "Changes from v1" section; the freeze was regenerated and verifies. `ai_lab/protocol.py` now reads dotted
  versions (whole numbers stay integers, so the step C tests are unchanged).
- **What was generated:**
  - App side (standard library only): `app/ai/naive_bayes.py`, `app/ai/nb_explanations.py`,
    `app/ai/data/nb_params_v1.json`.
  - Analysis: `ai_lab/model_config.py`, `naive_bayes.py`, `metrics.py`, `baselines.py`, `calibration.py`,
    `experiment.py`, `analysis_validation.py`; results in `ai_lab/results/`.
  - `ai_lab/dictionary.py`: `hour_of_day` is now analysis-only (protocol v1.1); the data dictionary files were
    regenerated.
  - Docs: `docs/ai/NAIVE_BAYES.md`, `VALIDATION_RESULTS.md`, `NB_WALKTHROUGH.md`, `NB_REWRITE_EXERCISE.md`.
  - Tests: `tests/test_ai_nb_app.py`, `tests/test_ai_nb_lab.py`, `tests/exercises/test_nb_exercise.py`.
- **Checks run:** freeze verified at the start (v1) and after the amendment (v1.1); training twice gives
  byte-identical parameter files; the test-split access log was never created; a bug in the analysis helper (pandas
  turns a missing label into NaN, which was looked up as an unseen bin) was found by a sanity check and fixed before
  any number was reported; full test suites in both environments (results in the step report).
- **Not done as asked:** the step B/B2 tests could not be extended to allow `hashlib` and a fourth file in
  `app/ai/data/` (the edit was refused by the session's permission check as weakening existing tests). The scorer
  therefore uses a hand-written FNV-1a checksum instead of SHA-256, and one existing test
  (`test_data_folder_holds_only_json_files`) fails until the project owner decides.
- **Reviewed and understood by:**

## 2026-11-28: Step E, the CSP/COP batch-assignment solver (test split closed)

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Protocol amendment v1.2** (decided by the project owner before any assignment result existed and before the test
  split was opened): v1.1 kept as `docs/ai/EVALUATION_PROTOCOL_v1.1.md` and `docs/ai/protocol_freeze_v1.1.json`;
  `EVALUATION_PROTOCOL.md` is version 1.2 with a "Changes from v1.1" section; the freeze was regenerated and
  verifies. The four decisions: (1) no refitting for the final run, the frozen train-only models and the
  validation-fitted Platt, recorded in `docs/ai/model_freeze.json`; (2) the confirmatory assignment run on test
  only, a labelled development run on validation, nearest driver and independent top choice as descriptive
  comparisons outside the Holm family, 10 instances per size (v1.1 said 20); (3) raw Naive Bayes probabilities as
  weights, Platt as a diagnostic with a sensitivity rerun; (4) a node limit of 100,000 with greedy as the first
  incumbent.
- **What was generated:**
  - `app/ai/csp.py` (standard library only).
  - `ai_lab/assignment.py`, `ai_lab/assignment_experiment.py`, `ai_lab/frozen_models.py`, `ai_lab/final_run.py`
    (written, NOT executed for real); `ai_lab/protocol.py` gained `write_model_freeze` and `verify_model_freeze`.
  - `ai_lab/results/logistic_models_v1.json`, `docs/ai/model_freeze.json`, `ai_lab/results/assignment_validation*`.
  - Docs: `docs/ai/CSP_SOLVER.md`, `ASSIGNMENT_RESULTS.md`, `CSP_WALKTHROUGH.md`, `CSP_REWRITE_EXERCISE.md`.
  - Tests: `tests/test_ai_csp.py`, `tests/test_ai_final_run.py`, `tests/test_ai_nb_missing.py`,
    `tests/exercises/test_csp_exercise.py`.
- **Task 0:** `app/ai/naive_bayes.py` already treats a float NaN exactly like None (no edit was needed); tests added.
- **Checks run:** freeze verified at the start (v1.1) and after the amendment (v1.2); solver versus Hungarian on
  250 random instances (all equal) and versus brute force on 100 tiny instances with overlaps (all equal); a first
  bound hit the node limit on 2 of 300 dense instances and was tightened (rider and ride limits) before any data
  result; the final script's dry run on validation ran end to end into a temporary folder; the access log
  `ai_lab/data/test_access.log` was never created.
- **Not done as asked:** two existing tests conflict with this step and could not be changed under the rules
  (`test_the_protocol_freeze_still_verifies` expects version "1.1"; `test_ai_lab_never_opens_the_test_split` forbids
  `load_test` in every ai_lab module, which `final_run.py` must contain). They fail until the project owner decides.
- **Reviewed and understood by:**

## 2026-11-29: The site switches to the AI matching; the old weighted engine is retired

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Decisions (project owner):** nothing in the site may use the old engine and there is no fallback flag; the final
  run comes first (done 2026-11-28); old-engine tests are deleted and new ones written; Ride now starts at the driver's
  live position, now, and needs a pickup within 15 model minutes; search without both map points lists rides with
  no percentage and a message; new rides need supported start and destination points; the overlap rule is checked
  at accept time for driver and passenger; the CSP solver is for the demo and small batches only; `/matching-demo` is
  rebuilt as the final-results dashboard with "Try the model"; the old engine's pure scoring functions are archived
  as an evaluation baseline (`ai_lab/legacy_engine.py`, never imported by the site).
- **What was generated or changed:**
  - New `app/services/ai_matching.py` (constraints + Naive Bayes for search, the ride page, Ride now, requests and
    accept); `ride_service`, `request_service`, `instant_service`, `fare_service` and the rides routes use it.
  - Removed: `app/services/matching_service.py`, the old engine's evaluation (`evaluation/run_evaluation.py`,
    `methods.py`, `synthetic.py`, `sensitivity.py`, `stats.py`, `metrics.py`, `matching/`, `results/`,
    `config.json`, `SURVEY.md`), the old dashboard files in `app/static/evaluation/`, and the `MATCH_*` settings
    except `MATCH_LOW_SCORE` (and a display-only `MATCH_TIME_WINDOW_MIN = 15`).
  - New `ai_lab/legacy_engine.py`, `ai_lab/export_dashboard.py`; `ai_lab/baselines.py` reads the frozen settings from
    the archive (a test checks they equal the ones recorded in `validation_results.json`).
  - Dashboard: `evaluation_view.py`, `demo_service.try_model`, `routes/matching_demo.py`, `matching/demo.html`.
  - Demo data: "Smart Village" (4.2 km from the nearest supported point) replaced by "Hyper One, Sheikh Zayed".
  - Tests: deleted `test_matching_rank.py`, `test_matching_scores.py`, `test_matching_constraints.py`,
    `test_ai_constraints_vs_current.py`, `test_evaluation.py`; rewrote `test_matching_routes.py`,
    `test_matching_demo.py`; added `test_ai_matching_service.py`; moved the coordinates of the instant, fare,
    tracking and ride tests onto supported points.
- **Bug found by the new tests:** a ride without map points crashed the constraint check; `check_pair` now returns a
  plain failed rule instead.
- **Checks run:** full suite in `venv` (1347 passed, 18 skipped) and in `venv-analysis` (1418 passed, 7 skipped).
- **Reviewed and understood by:**

## 2026-11-29: Travel-time matrix v3 for the site (El Matareya, Ain Shams) and the covered area on the maps

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Why:** testing with real places, El Matareya was 3.0 km from the nearest supported point, so rides there were
  refused. The project owner chose to show the covered area on the maps and to add the missing places.
- **What was generated:** `tools/build_travel_matrix_v3.py`; `app/ai/data/travel_points_v3.json`,
  `travel_matrix_v3.json`, `travel_matrix_v3.meta.json` (74 points: the 66 v2 points and every v2 time copied
  unchanged, 8 new points from El Matareya Square and Ain Shams station with the same spacing and road rules as v2);
  `TravelTimeModel.for_site()`; `ai_matching.coverage()`; the shaded area and the "outside" warning in `map.js`;
  `tests/test_ai_matrix_v3.py`. Form texts now say the map points are required.
- **Network:** 16 requests to the public OSRM server, one per 1.1 s (authorised by the project owner for this build).
- **Frozen results:** unchanged. `ai_lab` still reads v2, which is not modified; a test checks the v2 part of v3 is
  identical.
- **Reviewed and understood by:**

## 2026-11-29: Matrix v3 extended to most of Cairo and Giza

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Why:** the project owner asked for most areas of Cairo and Giza to be covered, not only the original zones.
- **What was generated:** 39 more areas in `EXTRA_AREAS` of `tools/build_travel_matrix_v3.py` (Cairo: Shubra, Rod El
  Farag, Shubra El Kheima, Ramses, Bulaq, El Sayeda Zeinab, El Manial, Old Cairo, El Khalifa, El Azhar, Hadayek El
  Qobba, El Zawya El Hamra, El Zeitoun, Ezbet El Nakhl, El Marg, El Salam City, El Nozha, Nasr City 10th District, El
  Katameya, El Rehab, Madinaty, El Shorouk, Dar El Salam, El Basatin, Zahraa El Maadi, Tora, El Maasara, Helwan, 15th
  of May; Giza: El Agouza, Imbaba, El Warraq, Bulaq El Dakrour, Faisal, El Omraneya, El Mounib, El Hawamdeya, Hadayek
  El Ahram, Smart Village). Their centres are approximate district centres, not surveyed points. The builder gained
  `drop_unreachable`, which removes a new point OSRM cannot route to or from (one point, `shubra_el_kheima:W`). The
  v3 files now hold 231 points (165 new; the 66 v2 points and every v2 time still copied unchanged).
  `tests/test_ai_matrix_v3.py` checks that every listed area centre is within the 1.5 km snap limit.
- **Network:** about 330 requests to the public OSRM server (144 table blocks plus nearest-road lookups), one per
  1.1 s, authorised by the project owner. A second run used only the disk cache (0 requests).
- **Frozen results:** unchanged; `ai_lab` still reads v2.
- **Reviewed and understood by:**

## 2026-11-29: End-to-end check, v3 coverage numbers, and the Ride now limit (commit 2692c2a)

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Why:** the project owner asked for the AI part to be "100% ready", and had been locked out of Ride now by
  refused attempts.
- **What was generated:**
  - `docs/ai/TRAVEL_TIME.md` and `docs/ai/COVERAGE.md`: v3 sections. Coverage of populated Cairo and Giza measured
    by running the code (3,109 grid points, snap limit 1.5 km): 27.1% with v2, 81.1% with v3. README data note fixed.
  - `app/routes/instant.py`: `rate_limited(count_refused=False)` for Ride now requests, so only created requests use
    up the 6-per-hour limit. The old limit test was replaced by two tests, with the owner's approval.
  - `app/services/request_service.py`: when Ride now passes an offer to the next driver, the previous offer is
    retired before the new request is built (a flush in between raised an SQLAlchemy warning and skipped a link).
  - `tests/test_trip_service.py`: the PIN check ignores the public map settings (775 of 10,000 PINs occurred inside
    the coverage coordinates, so the test failed about once in 13 runs).
- **Checks run:** an end-to-end run on a separate copy (throwaway database, port 5055, external services off):
  offer, search with and without points, opposite direction hidden, request, accept, Ride now, the AI dashboard.
  Both test suites passed (venv 1397, venv-analysis 1468).
- **Not changed:** the development database, the frozen evaluation, `ai_lab`.
- **Reviewed and understood by:**

## 2026-11-29: Full-system test of every service

- **Tool:** Claude Code (model Claude Opus 5.5).
- **What was done:** a scripted test of the whole site on a separate copy (throwaway database, port 5055) with a
  local stand-in for the routing and place-search services, so no request left the machine. 94 checks: accounts,
  onboarding interests, offer a ride, find a ride with and without points, requests with a quoted price, accept and
  reject, cancellations, chat, notifications, trip stages with the PIN, live location, demo card and cash payments,
  reviews, reports, blocks, admin, Drive now and Ride now end to end, the AI pages, and 128 page loads for 4 roles.
  All 94 passed after the script's own mistakes were fixed; the run found the SQLAlchemy warning above (fixed in
  2692c2a). Pages were also opened in the browser with no JavaScript errors.
- **Not covered:** the real public routing server (a local stand-in was used), real phones and GPS.
- **The test script is not part of the repository** (it lived in a temporary folder).
- **Reviewed and understood by:**

## 2026-11-30: The trip step by step on the live screens, Uber style (commit d12e84e)

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Why:** the project owner found that after acceptance nothing guided the trip: the stages existed only on the
  ride page, behind a link.
- **What was generated:** the trip panels on Drive now (one button for the current step: on my way, arrived, PIN and
  start, complete) and Ride now (the current step, the PIN until the start, payment and rating at the end); JSON
  answers for the trip actions, `GET /rides/<id>/trip` and `POST /rides/<id>/trip/complete`; the "Trip in progress"
  banner and `static/js/trip_watch.js` on the ride page; `tests/test_trip_flow_live.py` (9 tests). The trip rules
  themselves (`trip_service`) were not changed.
- **Checks run:** both suites (venv 1406, venv-analysis 1477). The existing bad-input test caught a server error in
  the new error path (a missing ride), which was fixed. The whole trip was run in the browser with a driver and a
  passenger on a separate test copy, including a wrong PIN and the scheduled ride page updating itself.
- **Known limit:** live tracking still stops when the passenger is picked up (a deliberate privacy rule with tests).
- **Reviewed and understood by:**

## 2026-11-30: M3 statistical analysis notebook

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Why:** checked against the course rubric (M3 and the B2 minimums), the project had intervals, a Wilcoxon test, a
  chi-square test and correlations, but no parametric test with its assumptions checked, no fitted distribution with
  a check, and no EDA notebook with plots.
- **What was generated:** `ai_lab/stats_analysis.py` (the analysis functions), `tests/test_stats_analysis.py`
  (10 tests on made-up data), and `notebooks/m3_statistical_analysis.ipynb`, run and saved with its results. TRAIN
  split only. Contents: summary statistics and 6 figures; a lognormal fit of ride distance compared by AIC with
  gamma, Weibull and normal, with a Q-Q plot and a KS statistic; a binomial model of good options per rider with a
  chi-square goodness-of-fit test (rejected, overdispersion 1.76); Wilson and t intervals; a paired t-test and a
  Wilcoxon test on one detour difference per rider (normality checked with Shapiro-Wilk, a Q-Q plot and skewness);
  chi-square tests with expected counts and Cramer's V; point-biserial and Spearman correlations; a logistic
  regression with rider-clustered standard errors, odds ratios and VIFs; a limitations section.
- **Checks run:** the tests pass; every number written in the notebook's text was compared with the printed output
  and corrected where it differed (three statements and two observations were fixed this way); the figures were
  looked at one by one. A bin-merging bug in the goodness-of-fit function was found and fixed.
- **Packages:** nbformat, nbclient and ipykernel installed into `venv-analysis` with the owner's approval.
- **Not changed:** the test split, the frozen results, the app.
- **Reviewed and understood by:**

## 2026-12-01: Demo video tooling (video/)

- **Tool:** Claude Code (model Claude Opus 5.5).
- **Why:** the team needed a demo video of the whole system for the defense, recorded from the real app.
- **What was generated:** the `video/` folder: `make_video.py` (command line with `--list` and `--scene`),
  `storyboard.py` (scenes, captions, narration), `scratch_app.py` (a throwaway copy of the app on port 5098 with its
  own temporary database), `browser.py` and `scenes/` (Playwright recorders for eight scenes), `cards.py` (title,
  closing and caption band), `editing.py` (ffmpeg editing), `srt.py`; `storyboard.md`, `narration_script.md`,
  `README.md`, `config.json` (team names left as placeholders); `requirements-video.txt`; `tests/test_video_tooling.py`
  (13 tests); three lines in `.gitignore`. The app, its templates, data and existing tests were not changed.
- **Result:** `video/out/wnesny_demo.mp4`, 4:58, 1920x1080, 30 fps, captions burned in and as `.srt`, a silent track
  for the team's own voice. Every screen is the real app with demo accounts.
- **Checks run:** the tooling tests; ffmpeg probe and a full decode of the final file; frames of every scene and the
  contact sheet looked at one by one (fixed: hidden headings, a result shown off screen, captions that said more than
  the screen showed).
- **Network:** packages into the new `venv-video`, the map tiles and the public OSRM routing server (approved by the
  owner); no geocoding searches.
- **App issue found, not fixed:** the pickup and drop-off from a search are not carried into the request form on the
  ride page, so the rider marks them again (`templates/rides/detail.html` prefills only from a saved quote).
- **Reviewed and understood by:**

## 2026-12-17: Hardening, objectives page, removal of email verification, viva guide, submission checklist

- **Tool:** Claude (Anthropic), working on the owner's PC through the desktop app.
- **What was generated:**
  - Security headers and Content-Security-Policy (`app/security.py`), random development secret key, request size and
    password length limits, LAN launcher (`run_lan.py`, `lan.bat`), `setup_venv.bat`, CI workflow, the objectives page.
  - An email-verification feature, later **removed at the owner's request** (migration `a7c3d9e1b5f2` drops the column).
  - Redirect to "Find a ride" after saving onboarding or profile data, with the two affected tests updated.
  - `docs/Wnesny_Viva_Guide.html`, the final-report draft in `docs/report/`, the peer-evaluation template and this statement.
- **Checks run:** the full suite was run in a Linux environment in chunks (1,438 passed, 14 skipped, 1,452 collected);
  the pages and the viva guide were opened in a headless browser. **Not run:** the suite on the Windows PC, flake8.
- **Reviewed and understood by:**
