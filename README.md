# Wnesny : Interest-Based Ride Matching

Wnesny (Egyptian Arabic for "keep me company") is a ride-sharing and social-matching web platform. It connects drivers and passengers who travel in similar directions and share interests, so the trip is also good company.

**Integrated Mega Project, Fall 2026** | AI 306, CS 312, CO 208 | School of Computing and Data Science, Badya University

> [!IMPORTANT]
> **Project status: M3 complete, working web application.** Accounts, rides and requests, chat, notifications (in the app), reviews, safety tools, simulated payments, "Ride now" instant rides with live tracking, an admin page, and the AI matching (hard constraints + Naive Bayes ranking + CSP solver) with its evaluation dashboard are implemented and tested (1,452 tests). See [Current implementation status](#current-implementation-status).

> [!TIP]
> **Open it on your phone (same Wi-Fi):** double-click `lan.bat` (or run `python run_lan.py`) and open the link it prints, for example `http://192.168.1.20:5050`. Phone GPS needs https; see [Phone on the same Wi-Fi](#phone-on-the-same-wi-fi).

## Table of contents

- [Project overview](#project-overview)
- [Problem statement](#problem-statement)
- [Proposed solution](#proposed-solution)
- [Objectives](#objectives)
- [Target users](#target-users)
- [Main features](#main-features)
- [Technical architecture](#technical-architecture)
- [Technology stack](#technology-stack)
- [Repository structure](#repository-structure)
- [Database schema overview](#database-schema-overview)
- [Installation](#installation)
- [Docker (optional)](#docker-optional)
- [Environment configuration](#environment-configuration)
- [Database migrations](#database-migrations)
- [Seed data](#seed-data)
- [Testing](#testing)
- [Phone on the same Wi-Fi](#phone-on-the-same-wi-fi)
- [Security summary](#security-summary)
- [Current implementation status](#current-implementation-status)
- [Development roadmap](#development-roadmap)
- [Team](#team)
- [Documentation](#documentation)
- [License](#license)

## Project overview

Wnesny lets one registered account act as a driver on one trip and a passenger on another; there are no separate account types. A driver publishes a ride, passengers request to join, and the driver accepts exactly one passenger. Once accepted, the two can chat inside the platform. After the ride is completed, they can review each other.

What makes Wnesny different from ordinary ride-hailing is compatibility-based matching: besides route and time, it considers shared interests, optional education background (only when the user chooses to share it), and conversation preferences.

## Problem statement

Many drivers dislike driving alone on long trips, and many riders would enjoy company during a ride. Existing ride-hailing apps assign drivers and riders by distance only, so the person in the car is effectively a random stranger.

## Proposed solution

Wnesny matches a driver and a rider whose routes, departure times and interests fit, and explains why a match was suggested (for example, shared interests and compatible routes). Privacy is built into the data model: education details have a visibility setting (`public`, `matches_only`, `private`), and the platform stores coarse addresses and optional coordinates only. There is no live GPS tracking.

## Objectives

The academic objectives are defined in the M1 proposal and quoted here verbatim:

1. Raise the mean simulated trip-compatibility rating (1–5) by at least 0.5 points compared with random matching, over at least 1,000 simulated requests.
2. Satisfy all hard constraints (pickup detour ≤ 10 minutes, departure within ±15 minutes, available seats) in at least 95% of matches produced.
3. Match at least 90% of feasible requests, and produce a ranked list for 200 requests in under 5 seconds.
4. Deliver a working web application with at least 4 pages, a results dashboard, and an AI demo page usable by a non-technical person.

> [!NOTE]
> The database supports one accepted passenger per ride, so "available seats" is always one. How each objective was measured, and which ones are only partly met, is shown on the Results page (`/matching-demo`) and in [docs/ai/FINAL_RESULTS.md](docs/ai/FINAL_RESULTS.md). See [docs/proposal/README.md](docs/proposal/README.md) for the known differences between the proposal and the implementation.

## Target users

- Drivers who travel regularly and would prefer company on the road.
- Passengers who want a ride with someone they are likely to get along with.
- The general public. The platform is not limited to university students.

## Main features

| Feature | Status |
|---------|--------|
| User accounts with hashed passwords and normalized emails (data layer) | ✅ Implemented |
| Optional user profile with education-visibility privacy setting | ✅ Implemented |
| Interest catalogue (32 interests, 8 categories) and user–interest assignment | ✅ Implemented |
| Ride publishing with coordinate validation and status lifecycle | ✅ Implemented |
| Ride requests with at most one accepted passenger per ride | ✅ Implemented |
| Transaction-safe acceptance that auto-rejects competing pending requests | ✅ Implemented |
| Conversation created only after acceptance; participant-only messaging | ✅ Implemented (service layer) |
| Ride cancellation that preserves history, freezes chat and notifies the passenger | ✅ Implemented (service layer) |
| Reviews (1–5) only after completion, only between participants, no self-reviews | ✅ Implemented (service layer) |
| Persistent in-app notifications | ✅ Implemented (data + service layer) |
| Synthetic dataset (600 users, 3,000 trips), validator and loader | ✅ Implemented |
| First exploratory analysis notebook | ✅ Implemented |
| Authentication pages, sessions, CSRF protection, login rate limit | ✅ Implemented |
| Security headers (CSP, frame, sniffing, referrer, permissions), random development key, password length limit | ✅ Implemented |
| HTTP routes / API and web pages (Bootstrap + Jinja2, phone-first design) | ✅ Implemented |
| AI matching: 12 hard constraints, Naive Bayes ranking with explanations, CSP assignment solver | ✅ Implemented |
| Results dashboard with the four M1 objectives, statistical analysis and AI demo page | ✅ Implemented |
| "Ride now" instant rides, live tracking, trip PIN, simulated payments, safety (block, report), admin reports | ✅ Implemented |
| More than one passenger per ride | ⏳ Future work (one accepted passenger per ride today) |
| Real-time chat and tracking over WebSocket/SSE (polling today), shared rate-limit store (Redis) | ⏳ Future work |

> [!NOTE]
> The database stores the information that the matching engine will need (interests, education with visibility, coordinates, departure times), but no matching algorithm is implemented yet.

## Technical architecture

Wnesny is a modular Flask application using the application factory pattern. Business rules live in a service layer, separate from the models; HTTP routes will call this layer once they are built.

- Architecture diagram: [docs/diagrams/architecture.md](docs/diagrams/architecture.md)
- Module responsibilities and design decisions: [docs/architecture.md](docs/architecture.md)

## Technology stack

| Layer | Technology |
|-------|------------|
| Language | Python 3.12+ |
| Web framework | Flask 3 |
| ORM | SQLAlchemy 2 via Flask-SQLAlchemy |
| Migrations | Flask-Migrate (Alembic) |
| Password hashing | Werkzeug security helpers |
| Configuration | python-dotenv + environment variables |
| Database | SQLite (development and tests), PostgreSQL-compatible schema |
| Testing | pytest |
| Planned frontend | HTML5, CSS3, JavaScript, Bootstrap 5, Jinja2 |
| Planned analysis | NumPy, pandas, SciPy, statsmodels, Matplotlib, seaborn (see `evaluation/requirements-analysis.txt`) |

## Repository structure

```text
wnesny/
├── app/
│   ├── __init__.py              # Application factory (create_app)
│   ├── config.py                # Development / Testing / Production configuration
│   ├── security.py              # Security headers (CSP...) and the random development key
│   ├── csrf.py, rate_limit.py   # CSRF tokens; in-memory sliding-window limits
│   ├── extensions.py, cli.py    # SQLAlchemy / Migrate / Login; demo and admin commands
│   ├── models/                  # One file per area: user, ride, payment, safety, zone, quote...
│   ├── services/                # Business rules and transactions (the only layer that commits)
│   │   ├── auth_service   # accounts
│   │   ├── ride_service, request_service, instant_service   # rides, requests, "Ride now"
│   │   └── ai_matching, fare_service, payment_service ...   # matching, pricing, simulated payments
│   ├── ai/                      # Constraints, Naive Bayes, CSP solver, travel-time matrix
│   ├── routes/                  # 23 thin blueprints that call one service each
│   ├── templates/, static/      # Jinja2 pages, CSS, JS, evaluation summaries and charts
├── ai_lab/                      # Frozen AI evaluation: simulated data, protocol, final run, results
├── simulation/, evaluation/     # Synthetic data generators and the pricing / interest experiments
├── migrations/                  # Alembic environment + 11 migrations
├── tests/                       # pytest suite (1,452 tests in 70 files)
├── docs/                        # architecture, requirements, schema, guide, AI documents, reports
├── video/                       # Demo video tooling (storyboard, narration, scripts)
├── run.py                       # Flask entry point (this computer only)
├── run_lan.py, lan.bat          # Serve the site to a phone on the same Wi-Fi
├── start.bat, share.ps1         # Start locally / temporary https link (tunnel)
├── Dockerfile, docker/          # Optional Docker image
├── .github/workflows/tests.yml  # CI: pytest on every push and pull request
├── requirements.txt, pytest.ini, .env.example
```

## Database schema overview

Ten tables, normalized to 3NF. Full data dictionary: [docs/database-schema.md](docs/database-schema.md). Relationship diagram: [docs/diagrams/database-relationships.md](docs/diagrams/database-relationships.md).

| Table | Purpose |
|-------|---------|
| `users` | Accounts (driver and passenger roles share one account) |
| `user_profiles` | Optional bio and education data plus `education_visibility` |
| `interests` | Predefined interest catalogue |
| `user_interests` | Many-to-many link between users and interests (composite PK) |
| `rides` | Rides published by drivers, with optional coordinates and a status |
| `ride_requests` | Passenger requests (pending, accepted, rejected, cancelled) |
| `conversations` | One chat per accepted request |
| `messages` | Chat messages (non-empty, read status) |
| `reviews` | Post-ride ratings (1–5) |
| `notifications` | Persistent in-app notifications |

**Key integrity rules enforced in the database:**

- Unique emails; unique interest names; composite PK on `user_interests`.
- `CHECK` constraints for statuses, education visibility, coordinate ranges, rating range, non-empty messages and no self-review.
- `UNIQUE (ride_id, passenger_id)`: one request per passenger per ride.
- Partial unique index `uq_accepted_request_per_ride ON ride_requests(ride_id) WHERE status = 'accepted'`: at most one accepted passenger per ride (SQLite ≥ 3.8 and PostgreSQL).
- `UNIQUE (ride_id, reviewer_id, reviewed_user_id)`: no duplicate reviews.
- Foreign keys enforced in SQLite via `PRAGMA foreign_keys=ON`; `RESTRICT` on driver/passenger/sender/reviewer keys, so history cannot be deleted by accident.

**Rules enforced in the service layer** (they need context across several tables): only the driver accepts, rejects, starts, completes or cancels a ride; no requesting your own ride; requests only on scheduled rides; rides can be cancelled only while scheduled; conversations only for accepted requests; messages only from the two participants in active conversations; reviews only after the ride is completed and only between participants. The ride lifecycle is `scheduled` → `in_progress` → `completed` (or `cancelled`); see [docs/architecture.md](docs/architecture.md).

## Installation

Prerequisites: Python 3.12+ and Git. On Windows, `start.bat` starts the site on this computer and `lan.bat` shares it with your phone.

```bash
git clone <repository-url> wnesny
cd wnesny

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
# Optional, for planned data analysis work:
# pip install -r evaluation/requirements-analysis.txt
```

## Docker (optional)

The image packages the application, its dependencies and the simulation package. It needs Docker only; no Python install.
The web pages are not built yet (milestone M4), so the container serves the Flask app (an empty site for now), creates the
database schema and loads the interest catalogue on every start.

```bash
# 1. Build the image (from the repository root)
docker build -t wnesny .

# 2. Run the application. Port 5000, database stored in the named volume "wnesny-db" (mounted at /data)
docker run --rm -p 5000:5000 -v wnesny-db:/data wnesny
# then open http://localhost:5000

# 3. Generate, validate and load the synthetic data into the same database (writes CSV files to ./data/raw)
docker run --rm -v wnesny-db:/data -v "$(pwd)/data/raw:/app/data/raw" wnesny \
    sh -c "python -m simulation.generate && python -m simulation.validate && python -m simulation.load"

# 4. Run the test suite
docker run --rm wnesny python -m pytest -q
```

On Windows PowerShell replace `$(pwd)` with `${PWD}`. Environment variables (defaults are set in the image): `WNESNY_ENV=development`,
`DATABASE_URL=sqlite:////data/wnesny.db`. To use another secret or database, add `-e SECRET_KEY=...` or `-e DATABASE_URL=...`.
Jupyter is not in the image; run the notebook locally.

> The Dockerfile steps (migrate, seed, generate, validate, load, serve) were run outside Docker, but the image itself has not been built yet. Run step 1 once and fix anything it reports before relying on this bonus.

## Environment configuration

```bash
# Windows (PowerShell)
Copy-Item .env.example .env
# macOS / Linux
cp .env.example .env
```

| Variable | Required | Description |
|----------|----------|-------------|
| `FLASK_CONFIG` | No | `development` (default), `testing` or `production` |
| `SECRET_KEY` | Production | Long random string. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"`. In development, if it is not set, a random key is created once in `instance/secret_key`. |
| `DATABASE_URL` | Production | SQLAlchemy URL. Defaults to `instance/wnesny_dev.db` in development. Relative SQLite paths resolve inside `instance/`. |
| `TEST_DATABASE_URL` | No | Overrides the test database (defaults to in-memory SQLite) |

The application refuses to start in production mode without `SECRET_KEY` and `DATABASE_URL`. Never commit `.env`.

PostgreSQL requires a driver (for example `pip install "psycopg[binary]"`). It is not included in `requirements.txt` because development uses SQLite.

## Database migrations

The schema is managed exclusively through Flask-Migrate (Alembic). The application never calls `db.create_all()` on real databases.

```bash
# Create or upgrade the database to the latest schema
flask --app run.py db upgrade

# Show the current revision
flask --app run.py db current

# After changing a model: generate, review, then apply a new migration
flask --app run.py db migrate -m "describe the change"
flask --app run.py db upgrade
```

## Seed data

```bash
python seed_interests.py
```

The script inserts 32 predefined interests across 8 categories (Technology, Business, Sports, Arts & Culture, Music, Lifestyle, Gaming & Hobbies, Social). It is idempotent: running it again inserts nothing new. It requires the schema to be migrated first and never creates tables itself.

To inspect the development database:

```bash
python -c "import sqlite3; c = sqlite3.connect('instance/wnesny_dev.db'); print([r[0] for r in c.execute(\"SELECT name FROM sqlite_master WHERE type='table'\")])"
```

## Synthetic data (M2)

All data is simulated. Generate, check and load it with:

```bash
python -m simulation.generate     # data/raw/*.csv (seed 42)
python -m simulation.validate     # integrity checks
python -m simulation.load         # users, rides, requests and reviews into the database
```

The data dictionary, the simulation model and the known simplifications are in [data/README.md](data/README.md). The first exploratory analysis is in [notebooks/01_eda.ipynb](notebooks/01_eda.ipynb) (needs `evaluation/requirements-analysis.txt`).

## Testing

```bash
python -m pytest            # whole suite
python -m pytest -v         # verbose
python -m pytest tests/test_constraints.py
```

Tests run against isolated SQLite databases (in-memory, or a temporary file for migration tests). They never touch `instance/wnesny_dev.db`. Details: [docs/testing.md](docs/testing.md).

The suite has 1,452 tests in 70 files. GitHub Actions runs it on every push and pull request (`.github/workflows/tests.yml`).

## Phone on the same Wi-Fi

1. Connect the computer and the phone to the same Wi-Fi (or turn on the phone's hotspot and connect the computer to it).
2. Double-click `lan.bat` (or run `python run_lan.py`). It prints a link such as `http://192.168.1.20:5050`.
3. Open that link in the phone's browser. If Windows asks about the firewall, allow Python on **private** networks.
4. Press Ctrl+C (or close the window) to stop.

The debugger is always off and the signing key is random, so this is safe on your own network. Do not use a public or university Wi-Fi. Browsers give the GPS position only to `https://` pages, so "Ride now" cannot read the phone's location on this plain `http://` link; use `share.ps1` (tunnel) when you need https.

## Security summary

Passwords are hashed and limited to 8 to 128 characters; forms use CSRF tokens; failed logins are rate limited; every page sends a Content-Security-Policy, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` and `Permissions-Policy`; signed-in pages are not cached; the development key is random and private; the production configuration refuses to start without `SECRET_KEY` and `DATABASE_URL`; admin pages check the admin flag on the server. Details and the known limits (in-memory rate limits, one process) are in [docs/development-guide.md](docs/development-guide.md#security-in-appsecuritypy-csrfpy-rate_limitpy).

## Current implementation status

| Area | Status |
|------|--------|
| Application factory, configuration, extensions, security headers | ✅ Done |
| Database: models, constraints, 11 Alembic migrations (tested on a fresh database) | ✅ Done |
| Service layer (rides, requests, chat, reviews, notifications, payments, safety, instant rides, tracking) | ✅ Done |
| Authentication, sessions, CSRF | ✅ Done |
| HTTP routes (23 blueprints) and web pages | ✅ Done |
| AI matching engine, frozen evaluation protocol, final run on the test split | ✅ Done (H1 supported; see the Results page) |
| Synthetic data (M2 and the AI lab), statistics notebook | ✅ Done |
| Automated tests (1,452) and CI | ✅ Passing |
| Multi-passenger rides, real-time channels, shared rate-limit store, real payments | ⏳ Future work |

## Development roadmap

All planned phases are done. What remains is future work: more than one passenger per ride, real-time channels instead of polling, a shared rate-limit store, and testing with real users.

See the full roadmap with a diagram in [docs/roadmap.md](docs/roadmap.md).

## Team

Team members and lead roles, as listed in the M1 proposal:

| Member | Lead role |
|--------|-----------|
| Youssef Essam | Project manager |
| Nour Elkassy | Data and statistics lead |
| Mohamed Osama | AI lead |
| Toqa Waleed | Database and web lead |
| Nada Moataz | Quality and documentation lead |

Individual contributions are recorded in the Git history.

## Documentation

- [Architecture](docs/architecture.md)
- [Requirements](docs/requirements.md)
- [Use-case diagram](docs/diagrams/use-cases.md)
- [Class diagram](docs/diagrams/class-diagram.md)
- [Architecture diagram](docs/diagrams/architecture.md)
- [Database schema and ERD](docs/database-schema.md)
- [Database relationships diagram](docs/diagrams/database-relationships.md)
- [Data dictionary and simulation model](data/README.md)
- [Testing](docs/testing.md)
- [Development guide (security, phone link, every feature)](docs/development-guide.md)
- [AI documents](docs/ai/FINAL_RESULTS.md)
- [Weekly progress log](docs/progress_log.md)
- [Development progress](docs/development-progress.md)
- [Development roadmap](docs/roadmap.md)
- [Project proposal (M1)](docs/proposal/README.md)
- [Updated M1 proposal (PDF)](docs/M1_Proposal_Updated_Wnesny.pdf)
- [M2 submission report (PDF)](docs/M2_Report_Wnesny.pdf)
- [AI-use statement](docs/ai_use_statement.md)

## License

No license has been selected yet. Until one is added, all rights are reserved by the project team.
