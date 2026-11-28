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
