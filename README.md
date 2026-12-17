# Wnesny : Interest-Based Ride Matching

Wnesny (Egyptian Arabic for "keep me company") is a ride-sharing web platform for Cairo and Giza. It connects drivers
and passengers who travel in the same direction and are likely to get along, so the trip is also good company.

**Integrated Mega Project, Fall 2026** | AI 306, CS 312, CO 208 | School of Computing and Data Science, Badya University

> [!IMPORTANT]
> **Project status: M3 complete.** The full web application, the AI matching (hard constraints, then a Naive Bayes
> estimate with reasons), its pre-registered evaluation (hypothesis H1 supported) and the M3 statistical analysis are
> implemented and tested. M1 and M2 are kept at tag `M2`. See [Current implementation status](#current-implementation-status).

> **Course project.** Payments are simulated (no real money). Trips, fares and the matching data are **synthetic**;
> accuracy with real users and real Egyptian prices is not established.

> [!TIP]
> **Open it on your phone (same Wi-Fi):** double-click `lan.bat` (or run `python run_lan.py`) and open the link it prints, for example `http://192.168.1.20:5050`. Phone GPS needs https; see [Phone on the same Wi-Fi](#phone-on-the-same-wi-fi).

## Table of contents

- [Project overview](#project-overview)
- [Problem statement](#problem-statement)
- [Proposed solution](#proposed-solution)
- [Objectives](#objectives)
- [Target users](#target-users)
- [Main features](#main-features)
- [How the matching works](#how-the-matching-works)
- [Results (M3)](#results-m3)
- [Technology stack](#technology-stack)
- [Repository structure](#repository-structure)
- [Installation and running](#installation-and-running)
- [Phone on the same Wi-Fi](#phone-on-the-same-wi-fi)
- [Security summary](#security-summary)
- [Docker (optional)](#docker-optional)
- [Environment configuration](#environment-configuration)
- [Testing](#testing)
- [Reproduce the data and models](#reproduce-the-data-and-models)
- [External services](#external-services)
- [Current implementation status](#current-implementation-status)
- [Milestones](#milestones)
- [Team](#team)
- [Documentation](#documentation)
- [License](#license)

## Project overview

One registered account can be a driver on one trip and a passenger on another. Wnesny has two ways to share a ride:

- **Scheduled rides.** A driver offers a ride (start, destination and time picked on the map). A passenger marks a
  pickup and a drop-off, sees only the rides that fit, best match first, with the price of their part, and sends a
  request. The driver accepts one passenger. The trip then moves step by step (on the way, arrived, started with the
  passenger's 4-digit PIN, completed), followed by a demo payment and ratings in both directions.
- **Ride now / Drive now.** A driver goes online with a destination; a passenger asks for a ride now. The best-matching
  driver who can reach the pickup within 15 minutes gets the offer with a countdown; if nobody answers, the request
  moves to the next driver. The trip runs live on both screens.

The two people can chat inside the app. Users can block or report each other, and an admin reviews the reports.

## Problem statement

Many drivers dislike driving alone, and many riders would enjoy company during a ride. Ride-hailing apps assign a
driver by distance only, so the person in the car is effectively a random stranger.

## Proposed solution

Wnesny first keeps only the rides that are actually possible (direction, detour, time, blocks, gender preference,
overlapping trips), then ranks them by a model's estimate that the trip will be rated 4 or 5 stars, and shows the
reasons in plain words. Privacy is part of the design: education has a visibility setting (private by default),
gender is never shown to other users, a passenger's pickup and drop-off are visible only to them and their driver,
and missing or hidden information is never counted against anyone.

## Objectives

The academic objectives are defined in the M1 proposal and quoted here verbatim:

1. Raise the mean simulated trip-compatibility rating (1–5) by at least 0.5 points compared with random matching, over at least 1,000 simulated requests.
2. Satisfy all hard constraints (pickup detour ≤ 10 minutes, departure within ±15 minutes, available seats) in at least 95% of matches produced.
3. Match at least 90% of feasible requests, and produce a ranked list for 200 requests in under 5 seconds.
4. Deliver a working web application with at least 4 pages, a results dashboard, and an AI demo page usable by a non-technical person.

> [!NOTE]
> Each ride takes one passenger, so "available seats" is always one. How the final evaluation measured these
> objectives is in [docs/ai/FINAL_RESULTS.md](docs/ai/FINAL_RESULTS.md).

## Target users

- Drivers who travel regularly and would prefer company on the road.
- Passengers who want a ride with someone they are likely to get along with.
- The general public. The platform is not limited to university students.

## Main features

| Feature | Status |
|---------|--------|
| Accounts, sessions, CSRF protection, rate limits | ✅ Implemented |
| Profile with interests, conversation style and optional education (visibility setting) | ✅ Implemented |
| Interest questionnaire with suggestions (Egyptian Arabic, English, Franco-Arabic); nothing is used until the user keeps it | ✅ Implemented |
| Offer a ride on the map (Leaflet, OpenStreetMap), street routes from OSRM | ✅ Implemented |
| Find a ride: only feasible rides, ranked by the AI match with reasons | ✅ Implemented |
| Pre-booking price (EGP, documented pricing formula) and "Best value" | ✅ Implemented |
| Requests, acceptance of one passenger, in-app chat | ✅ Implemented |
| Trip stages with a one-time pickup PIN, demo payment, ratings in both directions | ✅ Implemented |
| Ride now / Drive now with live location, offers with a countdown and automatic hand-over | ✅ Implemented |
| Block, report, admin review of reports | ✅ Implemented |
| Notifications | ✅ Implemented |
| AI results page with "Try the model", and an AI demo page (fare and interest experiments) | ✅ Implemented |
| Coverage of most of Cairo and Giza (231 map points) | ✅ Implemented |
| Responsive pages for phones | ✅ Implemented |

## How the matching works

1. **Hard constraints** (`app/ai/constraints.py`): a ride is shown only if it passes all 12 rules: open and in the
   future, seat free, not your own ride, no block between you, gender preference, supported places, distinct pickup
   and drop-off, right direction, driver's detour at most 10 minutes, pickup within 15 minutes of the wanted time, and
   no overlapping trip for either person. Travel times come from a stored road matrix (OSRM, fetched once), so the
   answer is the same every time and needs no network.
2. **Naive Bayes** (`app/ai/naive_bayes.py`): the remaining rides are ranked by P(good trip | evidence), where a good
   trip is one rated 4 or 5. The evidence: shared interests, detour, pickup-time difference, busy hour, conversation
   styles, study background and trip length. Missing evidence is skipped, never counted against anyone. The three
   strongest factors are shown as reasons. The percentage describes the trip, not the person.
3. **Ride now** uses the same two steps plus a 15-minute limit to reach the pickup.

The model was trained by hand (bins, counts, Laplace smoothing) on the training split of simulated rider–ride pairs
(`ai_lab/`). The simulated ratings come from an independent hidden model, not from the matching itself. Batch
assignment as a constraint optimisation problem (`app/ai/csp.py`) was evaluated in `ai_lab` and is not used live.

## Results (M3)

The pre-registered hypothesis **H1** ("the Naive Bayes ranking beats ranking by route and time only") was tested once
on the held-out test split (271 scenarios):

| Method | NDCG@3 (95% CI) |
|---|---|
| Random | 0.691 (0.657–0.724) |
| Nearest driver | 0.712 (0.677–0.747) |
| Route and time | 0.726 (0.691–0.759) |
| Weighted engine (adapted) | 0.799 (0.770–0.827) |
| **Naive Bayes** | **0.846 (0.818–0.873)** |

Naive Bayes vs route and time: +0.120 (95% CI 0.090–0.152), Holm-corrected p < 0.001. **H1 supported.** Full
results, limits and the protocol: [docs/ai/FINAL_RESULTS.md](docs/ai/FINAL_RESULTS.md).

The M3 statistical analysis is in [notebooks/m3_statistical_analysis.ipynb](notebooks/m3_statistical_analysis.ipynb)
(training split only): EDA, a fitted distribution with a Q-Q plot, a goodness-of-fit test, confidence intervals, a
paired t-test and a Wilcoxon test, chi-square tests, correlations and a logistic regression, each with its
assumptions checked.

## Technology stack

| Layer | Technology |
|-------|------------|
| Language | Python 3.12+ |
| Web | Flask 3, Jinja2, Bootstrap 5 |
| Database | SQLAlchemy 2 (Flask-SQLAlchemy), Flask-Migrate (Alembic), SQLite |
| Maps and routes | Leaflet, OpenStreetMap tiles, OSRM, Nominatim |
| AI | Hard constraints, Naive Bayes (standard library only), CSP solver (evaluation) |
| Analysis | NumPy, pandas, SciPy, statsmodels, scikit-learn, Matplotlib (`evaluation/requirements-analysis.txt`) |
| Testing | pytest |
| Demo video | Playwright and ffmpeg (`requirements-video.txt`, see `video/README.md`) |

## Repository structure

```text
wnesny/
├── app/
│   ├── ai/                  # Constraints, Naive Bayes, travel-time model, CSP; data/ holds the model and road matrices
│   ├── models/              # SQLAlchemy models
│   ├── routes/              # Pages and JSON endpoints
│   ├── services/            # Business rules (matching, requests, trips, instant rides, pricing, payments, ...)
│   ├── templates/, static/  # Jinja pages, CSS, JavaScript
│   ├── cli.py               # flask commands: seed-interests, load-zones, seed-demo, make-admin, ...
│   └── config.py
├── ai_lab/                  # Simulated matching data, training, frozen evaluation, statistics
├── simulation/              # Synthetic Cairo/Giza trips and fares (from Boston patterns), zones
├── evaluation/              # Fare and interest experiments
├── tools/                   # Builders of the road matrices
├── migrations/              # Alembic migrations
├── notebooks/               # 01_eda.ipynb (M2), m3_statistical_analysis.ipynb (M3)
├── tests/                   # pytest suite
├── video/                   # Scripted demo video (storyboard, narration script)
├── docs/                    # Specification, reports, AI documents, diagrams
├── run.py, start.bat        # Entry point; double-click start.bat to run locally
├── Dockerfile, docker/      # Optional container
└── requirements.txt
```

## Installation and running

Prerequisites: Python 3.12+ and Git (Windows commands shown).

```powershell
git clone https://github.com/elnoon2/wnesny.git
cd wnesny
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env                         # then set SECRET_KEY and MAP_USER_AGENT
venv\Scripts\flask --app run db upgrade
venv\Scripts\flask --app run seed-interests
venv\Scripts\flask --app run load-zones        # Cairo/Giza zones and the stored road matrix (offline)
venv\Scripts\flask --app run seed-demo         # optional demo accounts (prints them and the password)
venv\Scripts\flask --app run run --port 5050
```

Then open http://127.0.0.1:5050. After the first setup, double-click `start.bat`: it updates the database, starts the
site and opens it in the browser.

Give someone admin rights: `venv\Scripts\flask --app run make-admin someone@example.com` (`--revoke` removes them).
A step-by-step demo is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Phone on the same Wi-Fi

1. Connect the computer and the phone to the same Wi-Fi (or turn on the phone's hotspot and connect the computer to it).
2. Double-click `lan.bat` (or run `python run_lan.py`). It prints a link such as `http://192.168.1.20:5050`.
3. Open that link in the phone's browser. If Windows asks about the firewall, allow Python on **private** networks.
4. Press Ctrl+C (or close the window) to stop.

The debugger is always off and the signing key is random, so this is safe on your own network. Do not use a public or university Wi-Fi. Browsers give the GPS position only to `https://` pages, so "Ride now" cannot read the phone's location on this plain `http://` link; use `share.ps1` (tunnel) when you need https.

## Security summary

Passwords are hashed and limited to 8 to 128 characters; forms use CSRF tokens; failed logins are rate limited; every page sends a Content-Security-Policy, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` and `Permissions-Policy`; signed-in pages are not cached; the development key is random and private; the production configuration refuses to start without `SECRET_KEY` and `DATABASE_URL`; admin pages check the admin flag on the server. Details and the known limits (in-memory rate limits, one process) are in [docs/development-guide.md](docs/development-guide.md#security-in-appsecuritypy-csrfpy-rate_limitpy).

## Docker (optional)

Builds the web application only. The database lives in a volume. On start the container upgrades the database, loads
the interests and the zones, and with `WNESNY_DEMO=1` also the demo accounts.

```powershell
docker build -t wnesny .
docker run --rm -p 5050:5000 -v wnesny-data:/data -e SECRET_KEY=change-me -e WNESNY_DEMO=1 wnesny
```

Then open http://127.0.0.1:5050.

## Environment configuration

Copy `.env.example` to `.env`. The main variables:

| Variable | Description |
|----------|-------------|
| `FLASK_CONFIG` | `development` (default), `testing` or `production` |
| `SECRET_KEY` | Long random string (`python -c "import secrets; print(secrets.token_hex(32))"`) |
| `DATABASE_URL` | SQLAlchemy URL; defaults to SQLite in `instance/` |
| `MAP_USER_AGENT` | Required by the Nominatim usage policy: the app's name and a contact |
| `ROUTING_URL`, `GEOCODER_URL`, `MAP_TILE_URL` | Map services (public OSM/OSRM servers by default) |

The other optional settings (Ride now timings, fares, quotes, interest suggestions) are documented in `.env.example`.
Never commit `.env`.

## Testing

```powershell
venv\Scripts\python -m pytest
```

Tests use their own temporary databases and never touch `instance/`. The analysis tests need the analysis
environment: `venv-analysis\Scripts\python -m pytest`. GitHub Actions runs the suite on every push and pull request (`.github/workflows/tests.yml`). Details: [docs/testing.md](docs/testing.md).

## Reproduce the data and models

```powershell
python -m venv venv-analysis
venv-analysis\Scripts\python -m pip install -r requirements.txt -r evaluation/requirements-analysis.txt
venv-analysis\Scripts\python -m simulation.generate_egypt      # 12,000 synthetic trips and 4 samples
venv-analysis\Scripts\python -m evaluation.pricing.run_pricing  # fare experiment
venv-analysis\Scripts\python -m ai_lab.generate                 # simulated matching pairs (not in Git)
venv-analysis\Scripts\python -m ai_lab.export_dashboard         # copy the final results to the site
```

The road matrices and the zone catalog are committed, so this works offline. Details: `simulation/README.md`,
`evaluation/README.md` and `ai_lab/data_dictionary.md`.

## External services

- **OSRM** (`ROUTING_URL`): street routes, quotes and the measured detour. When it is down, the page says so.
- **Nominatim** (`GEOCODER_URL`): place search on the map.
- **OpenStreetMap tiles, Bootstrap and Leaflet (CDN)**: maps and styling.
- The matching itself works offline (stored road matrix).

## Current implementation status

| Area | Status |
|------|--------|
| Web application (accounts, rides, requests, chat, trips, payments, ratings, notifications, admin) | ✅ Done |
| Ride now / Drive now with live trip screens | ✅ Done |
| AI matching (12 hard constraints + Naive Bayes with reasons) used by the site | ✅ Done |
| Pre-registered evaluation on the test split (H1 supported) | ✅ Done |
| M3 statistical analysis notebook | ✅ Done |
| Synthetic trips and fares, fare and interest experiments | ✅ Done |
| Automated tests | ✅ Passing |
| Demo video tooling | ✅ Done |
| Testing with real users and real Egyptian prices | ⏳ Not done |

## Milestones

- **M1 and M2** (tag `M2`): the proposal, the M2 report, the first EDA notebook and the 10-model database.
- **M3**: the full application, the AI matching and its evaluation, and the statistics notebook. The schema and the
  data generator changed after M2 (see [docs/database-schema.md](docs/database-schema.md)); the M2 code stays in the
  Git history at tag `M2`.
- **Before M4:** `docs/requirements.md` and the use-case, class and architecture diagrams still describe the M2 system.

## Team

Team members and lead roles, as listed in the M1 proposal:

| Member | Lead role |
|--------|-----------|
| Youssef Essam | Project manager |
| Nour Elkassy | Data and statistics lead |
| Mohamed Osama | AI lead |
| Toqa Waleed | Database and web lead |
| Nada Moataz | Quality and documentation lead |

## Documentation

- [Project specification](docs/PROJECT.md)
- [AI design](docs/ai/AI_DESIGN.md) and [final results](docs/ai/FINAL_RESULTS.md)
- [Hard constraints](docs/ai/CONSTRAINTS.md) and [map coverage](docs/ai/COVERAGE.md)
- [Database schema and ERD](docs/database-schema.md) and [relationships diagram](docs/diagrams/database-relationships.md)
- [Architecture](docs/architecture.md)
- [Development guide](docs/development-guide.md) and [design system](docs/design-system.md)
- [Testing](docs/testing.md)
- [Demo script](docs/DEMO_SCRIPT.md)
- [Project proposal (M1)](docs/proposal/README.md), [updated M1 proposal (PDF)](docs/M1_Proposal_Updated_Wnesny.pdf), [M2 report (PDF)](docs/M2_Report_Wnesny.pdf)
- [AI-use statement](docs/ai_use_statement.md) and [AI use log](docs/AI_USE_LOG.md)

## License

No license has been selected yet. Until one is added, all rights are reserved by the project team.
