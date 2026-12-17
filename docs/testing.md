# Testing

## Running the tests

```bash
python -m pytest          # whole suite (configured in pytest.ini)
python -m pytest -v       # verbose
python -m pytest tests/test_migrations.py
```

## Isolation

- `tests/conftest.py` builds the app with `TestingConfig`, which uses **in-memory SQLite**. Each test gets a freshly created schema that is dropped afterwards.
- `tests/test_migrations.py` runs the real Alembic migrations against a **temporary SQLite file** (pytest `tmp_path`).
- No test touches the development database `instance/wnesny_dev.db`.

## Test suites

The suite has 70 files and 1,452 tests. They are grouped by area; each file name says what it covers.

| Area | Files |
|---|---|
| Accounts and security | `test_auth`, `test_authorization`, `test_security_hardening`, `test_rate_limit`, `test_bad_input`, `test_run_lan` |
| Rides, requests, chat, reviews | `test_ride_service`, `test_rides_routes`, `test_request_service`, `test_requests_routes`, `test_chat_service`, `test_chat_routes`, `test_review_service`, `test_review_routes`, `test_history_service`, `test_full_workflow` |
| Ride now and tracking | `test_instant_service`, `test_instant_routes`, `test_instant_pages`, `test_instant_people`, `test_instant_race`, `test_live_tracking`, `test_trip_service`, `test_trip_flow_live` |
| Money | `test_pricing`, `test_quotes`, `test_fare_before_commit`, `test_payments` |
| Safety, admin, notifications | `test_safety_service`, `test_safety_routes`, `test_admin_reports`, `test_notifications`, `test_same_gender` |
| AI and evaluation | `test_ai_constraints`, `test_ai_csp`, `test_ai_nb_app`, `test_ai_nb_lab`, `test_ai_matching_service`, `test_ai_travel_time`, `test_ai_matrix_v2`, `test_ai_matrix_v3`, `test_ai_lab_generator`, `test_ai_lab_protocol`, `test_ai_final_run`, `test_matching_demo`, `test_ai_nb_missing`, `test_matching_routes`, `test_matching_regression`, `test_objectives`, `test_stats_analysis`, `test_zone_graph` |
| Maps, profile, onboarding | `test_geo_service`, `test_geo_routes`, `test_profile`, `test_onboarding`, `test_untested_paths` |
| Pages and design | `test_page_sweep` (every page, every demo account), `test_design_system`, `test_restyle_*`, `test_home`, `test_dashboard`, `test_smoke` |
| Data and schema | `test_models`, `test_migrations_upgrade`, `test_demo_seed`, `test_datasets`, `test_video_tooling` |

## Running them faster

```bash
pip install pytest-xdist
python -m pytest -n 2        # two processes; the page sweep and the AI tests take the longest
```

## Continuous integration

`.github/workflows/tests.yml` installs `requirements.txt`, runs `python -m pytest -q` and applies the migrations to a fresh
database on every push to `main` and on every pull request. A red check means a rule or a migration is broken.

> The tests that need NumPy, SciPy or other analysis libraries skip themselves when those are not installed (11 skips
> with only `requirements.txt`). Install `evaluation/requirements-analysis.txt` to run them.
