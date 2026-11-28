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
