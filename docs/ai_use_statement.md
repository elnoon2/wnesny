# AI-use statement

Which AI tools the team used, for what, and how the output was checked. Final version for M5. The detailed record of
each use, with the files produced and the checks run, is in [AI_USE_LOG.md](AI_USE_LOG.md) (M3 and M4) and in the
M2 rows below.

The course rules (Guidelines A6) were followed: AI tools were used to explain, draft, debug and review; every output was
read, run and tested before it was kept; no result was invented or "cleaned up"; no AI tool will be used during the viva.

## Tools

| Tool | Who used it | Main uses |
| --- | --- | --- |
| Claude (Anthropic), through Claude Code | Youssef Essam; M2 rows: the members who submitted M2 *(to confirm)* | Code drafts, reviews, debugging, test writing, document drafts (details below) |
| *(other tool, e.g. ChatGPT)* | *(member to fill)* | *(member to fill)* |

## M2: data layer and database

These files belong to the M2 submission (pull request #7, commit `e3bdca6`). In M3 the data layer was replaced by the
current `simulation/` and `ai_lab/` code, so some of the files named here are no longer in `main`.

| Used for | How the output was checked |
| --- | --- |
| Writing the synthetic data layer in `simulation/` (area list, seeded generator, hidden rating model, validator, database loader), its 32 tests in `tests/test_simulation.py`, the first EDA notebook `notebooks/01_eda.ipynb`, and the data dictionary in `data/README.md` | The generator, validator and loader were run; the full suite passed (109 tests at the time); the loader was run on a freshly migrated SQLite database (600 users, 3,000 rides, requests and reviews, no foreign-key errors); the notebook was executed end to end and every number in `data/README.md` was compared with the generated files and notebook output |
| Reviewing the existing code and docs against the project idea, fixing the problems found (driver-only accept/reject, ride lifecycle, input validation, configuration check, misplaced and missing docs) and writing 32 regression tests in `tests/test_review_fixes.py` | Each problem was first reproduced with a small script on the original code, then fixed and covered by a test; the 42 original tests were kept (only their calls were adapted) and all tests passed |
| Drafting the M2 requirements document, the use-case and class diagrams, the optional Dockerfile and its README section, the M2 report and the updated proposal, and the justification text for simulated data | Diagrams were checked against the models; tests were run; the Docker commands were to be run by a team member |

## M3 and M4: AI component, analysis and integrated system

| Used for | How the output was checked |
| --- | --- |
| An audit of the old weighted matching engine and the design of the new AI (`docs/ai/AUDIT.md`, `docs/ai/AI_DESIGN.md`) | The old engine's reported objective was reproduced offline before any change; the design was compared with the course techniques (CSP, Bayesian reasoning) |
| The travel-time model on stored points and the 12 hard constraints (`app/ai/travel_time.py`, `app/ai/constraints.py`, `tools/build_travel_matrix.py`) | Unit tests for every constraint, including the edge cases at each limit; the point matrices were built from the public OSRM server with a disk cache and carry checksums |
| The simulated AI dataset and the pre-registered evaluation protocol (`ai_lab/`, `docs/ai/DATA_GENERATING_MODEL.md`, `docs/ai/EVALUATION_PROTOCOL*.md`) | A sanity report on the generated data (outcome rate, a control variable with no true effect); the protocol and the split were frozen with checksums before any model was trained |
| The Naive Bayes model and the CSP batch solver (`app/ai/naive_bayes.py`, `app/ai/csp.py`) | Trained and tuned on train and validation only; trained twice to check it is deterministic; the solver was compared with an exact method on small cases; the test split was opened once, after the freeze (`docs/ai/FINAL_RESULTS.md`) |
| Switching the site to the AI matcher, Ride now dispatch, the step-by-step trip with PIN, live tracking until pickup, simulated payments, the results dashboard and other site features | The full test suite was run after each change (on 14 Dec 2026: 1,416 passed, 22 skipped); the whole trip was run in the browser with a driver and a passenger on a separate test copy of the database |
| The M3 statistics notebook and its analysis functions (`notebooks/m3_statistical_analysis.ipynb`, `ai_lab/stats_analysis.py`, `tests/test_stats_analysis.py`) | Train split only; every number written in the notebook text was compared with the printed output and corrected where it differed; the figures were checked one by one; a bug found in the goodness-of-fit function was fixed |
| The demo video tooling (`video/`) and the defense demo script (`docs/DEMO_SCRIPT.md`) | The tooling tests; every scene of the video was checked frame by frame; every screen in the video is the real app with demo accounts |
| Drafting the M5 documents: README, requirements, diagrams and this statement | Each statement was checked against the code (models, routes, services, configuration) and the Git history; links were checked to exist |

## What AI was not used for

- No dataset or result was produced by an AI tool. The data is produced by the project's own seeded simulators, whose
  generating models are documented; every figure in the documents comes from running the project's code.
- The decisions (project idea, which techniques, the hypothesis, the limits such as a 10-minute detour) were the team's.

## Team confirmation

Each member confirms that they read the parts they present, ran them, and can explain them at the viva without AI help.

| Member | Confirmation |
| --- | --- |
| Youssef Essam | *(to confirm)* |
| Toqa Waleed | *(to confirm)* |
| Nour Elkassy | *(to confirm)* |
| *(member)* | *(to confirm)* |

## M5: hardening, final documents and submission checks

| Used for | How the output was checked |
| --- | --- |
| Security headers and Content-Security-Policy (`app/security.py`), random development key, request-size and password-length limits, LAN launcher (`run_lan.py`, `lan.bat`), CI workflow, the objectives page, redirect to "Find a ride" after saving onboarding or profile data | New tests (`tests/test_security_hardening.py`, `tests/test_run_lan.py`, `tests/test_objectives.py`); the full suite was run in a Linux environment in chunks (1,438 passed, 14 skipped of 1,452); the site was started on the owner's PC and opened on a phone |
| An e-mail verification feature, **built and then removed at the owner's request** (migration `a7c3d9e1b5f2` drops its column) | Tests and docs updated; the migration test checks the new head revision |
| The viva guide (`docs/Wnesny_Viva_Guide.html`), the final report draft (`docs/report/`), this section and the peer-evaluation template | Figures copied from `docs/ai/FINAL_RESULTS.md` and the generated files; the guide was rendered in a headless browser |

**Not checked by a team member yet:** the suite on a Windows PC, `flake8`, and the Docker build. Do not claim these until
someone has run them.

## Team confirmation (each member, before submission)

I read the parts I am responsible for, I can explain them at the viva, and this list is accurate.

| Member | Parts they can explain | Confirmed (name, date) |
| --- | --- | --- |
| | | |
| | | |
| | | |
| | | |
| | | |
