# Development Progress

## Phase 1: Database foundation (complete)

- Flask application factory, configuration environments, extensions.
- 10 SQLAlchemy models with constraints, indexes and relationships.
- Initial Alembic migration `5ef329471ff1`.
- Database service layer with transactional business rules.
- Idempotent interest seed (32 interests, 8 categories).
- 42 automated tests passing.

## Repository migration: Nabd to Wnesny (complete)

The repository was originally created for **Nabd** (*Smart Hospital and Blood Donor Finder*). It now hosts **Wnesny (ونسني)** only:

- Removed the Nabd code (`src/smart_health/`), its tests, notebooks, Dockerfile and hospital data documentation. Everything is preserved in Git history and on the other team branches.
- Replaced the Nabd proposal with the Wnesny M1 proposal in `docs/proposal/`. The name "Rafeeq" in section 1 of the proposal PDF was corrected to "Wnesny" on 15 Nov 2026.
- Rewrote the README and added architecture, testing and progress documentation.
- Hardened configuration: `WNESNY_ENV`, production fails fast without `SECRET_KEY`/`DATABASE_URL`, `postgres://` normalization.
- The seed script no longer calls `db.create_all()`; the schema is owned by migrations.
- Fixed ORM cascades so that deleting a user cannot silently delete their rides or requests.
- Added migration tests.

## Review fixes against the project idea (complete)

- Only the ride's driver can accept or reject requests (`accept_ride_request` and `reject_ride_request` now take `driver_id`).
- New `start_ride` and `complete_ride` so a ride can reach `completed`, which is what opens reviews.
- Rides can be cancelled only while scheduled; pending passengers are notified on cancellation. An accepted passenger can cancel while the ride is scheduled, which reopens the ride for new requests.
- Input checks: valid e-mail, password of at least 8 characters, non-empty and different addresses, departure in the future, coordinates in pairs, graduation year range.
- Database conflicts on acceptance and duplicate requests become clear service errors.
- An unknown `WNESNY_ENV` value now raises an error instead of silently using the development configuration.
- Diagram files moved to `docs/diagrams/`, the missing `docs/architecture.md` written, broken README links fixed, BOM removed from two Python files.

## Phase 2: Synthetic data layer, M2 (complete)

- `simulation/` package: ~50 Cairo areas, seeded generator (`python -m simulation.generate`), hidden rating model, validator and database loader.
- Dataset: 600 users, 32 interests, 3,000 completed trips with ratings, written to `data/raw/` (reproducible from the seed, not committed).
- Data dictionary and simulation model in `data/README.md`; first exploratory notebook `notebooks/01_eda.ipynb`.
- 32 new tests for the data layer (and 32 regression tests for the review fixes above); 109 automated tests passing in total.
- Requirements document, use-case and class diagrams, optional Dockerfile, and a justification for simulated data. The AI component is not implemented (Cyber Security track; to be confirmed with the supervisor).
- Open items: area coordinates are hand-typed approximations (compared with OpenStreetMap: 32 of 50 within 3 km, see `data/README.md`); gender preference is recorded in the data but not modelled in the schema.

## Phase 3: Application, AI and evaluation, M3 (complete)

- Authentication with sessions, CSRF protection and a login rate limit; profile and interest questionnaire.
- Rides, requests, chat, notifications, reviews, safety (block, report), admin reports, simulated payments and quotes.
- "Ride now" instant rides with live tracking, trip stages and a pickup PIN.
- AI matching (`app/ai/`): 12 hard constraints, a stored road travel-time matrix (v3, most of Cairo and Giza), Naive Bayes
  ranking with explanations, and a CSP assignment solver. The weighted formula of the proposal was evaluated and retired.
- Frozen evaluation protocol and one final run on the held-out test split (hypothesis H1 supported); results dashboard and
  AI demo page; statistical analysis notebook.

## Phase 4: Hardening and delivery (Dec 2026, complete)

- Security headers (CSP and others), random development key kept in `instance/`, password length limit, 14-day sessions,
  1 MB request limit, `run.py` bound to localhost.
- The four M1 objectives listed on the Results page with honest statuses computed from the final-run file.
- `run_lan.py` and `lan.bat` to open the site on a phone on the same Wi-Fi.
- GitHub Actions workflow that runs the test suite and the migrations on every push and pull request.
- Documentation brought up to date (README, roadmap, requirements, development guide).

## Future work

See [roadmap.md](roadmap.md): more than one passenger per ride, real-time channels, a shared rate-limit store, ranking 200
requests with a timing, and testing with real users.
