# Requirements

Short requirements document for Wnesny (ونسني). It lists what the system must do, who uses it, and which milestone
delivered each part. "Done" means it exists in the repository today and is covered by automated tests
(full `pytest` suite on 14 Dec 2026: 1,416 passed, 22 skipped).

## Users (actors)

| Actor | Description |
|-------|-------------|
| Member | A registered user. One account can be a **driver** (offers rides) and a **passenger** (asks to join rides); there are no separate account types. |
| Driver | A member acting on a ride they published, or a member who is online for **Ride now**. |
| Passenger | A member asking to join someone else's ride, or asking for a **Ride now** trip. |
| Admin | A member with the server-side `is_admin` flag. Reviews user reports. Set with `flask make-admin`. |
| AI matching engine | The part of the system that filters and ranks rides for a passenger (hard constraints, then Naive Bayes). |
| Simulator | Generates the synthetic data used for analysis, training and evaluation. |

## Functional requirements

### Accounts and profile

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-01 | A person can register with name, e-mail (unique) and password (stored only as a hash) and must accept the terms. | M2 | Done |
| FR-02 | A member keeps a profile: bio, conversation preference (talkative, quiet, depends), education and its visibility, optional gender, optional car details. | M2, M4 | Done |
| FR-03 | A member chooses interests from a catalogue or adds their own. | M2 | Done |
| FR-04 | After registration, a member can answer a few short questions (Egyptian Arabic, English or Franco-Arabic); the system suggests interests with a short quote from the answer, and the member accepts or rejects each one. | M3 | Done |
| FR-05 | A member can choose to be matched only with people of the same gender. | M4 | Done |

### Scheduled rides

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-06 | A driver publishes a ride with origin and destination picked on a map (OpenStreetMap), a future departure time, an optional conversation style and preferred interests. The street route, distance and duration come from OSRM. | M2, M4 | Done |
| FR-07 | A passenger searches for a ride by pickup, drop-off and time. Results come only from the AI matching engine (FR-16): only feasible rides are shown, ranked, with up to three reasons each. | M3 | Done |
| FR-08 | A passenger gets a fare quote before requesting. The fare follows one documented formula (`app/services/pricing.py`) and the confirmed amount is stored with the request. | M4 | Done |
| FR-09 | A passenger requests to join a ride, but not their own ride and not twice. Only the driver can accept or reject. A ride has at most one accepted passenger. | M2 | Done |
| FR-10 | Driver and accepted passenger can chat; nobody else can read or write. | M2 | Done |
| FR-11 | The trip runs step by step: driver on the way, arrived, start (only with the passenger's one-time pickup PIN), completed. Either side can cancel while the ride is still scheduled. | M2, M4 | Done |
| FR-12 | The accepted passenger sees the driver's car live on the map until pickup; tracking stops at pickup. | M4 | Done |

### Ride now (instant)

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-13 | A driver can go online and share a location. A passenger asks for a ride now; the engine ranks online drivers (same constraints plus a pickup within 15 minutes) and offers the request to one driver at a time with a countdown; on reject or time-out it moves to the next driver. | M4 | Done |

### After the trip

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-14 | The passenger pays by demo card, demo wallet or cash. Payments are simulated (no real money); no card number is stored. | M4 | Done |
| FR-15 | After completion, driver and passenger can review each other once (rating 1 to 5). | M2 | Done |

### AI

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-16 | **AI matching.** For each passenger and ride, 12 hard constraints are checked first (open and future ride, free seat, not own ride, not blocked, gender preference, supported places, distinct points, direction, detour at most 10 minutes, arrival gap at most 15 minutes, no time overlap for the driver, no time overlap for the passenger). The rides that pass are ranked by a Naive Bayes model (7 evidence variables) and shown with their reasons. | M3 | Done |
| FR-17 | **Evaluation.** The model is trained and tuned on train and validation only, then evaluated once on a held-out test split against five baselines with NDCG@3, bootstrap confidence intervals and Holm-corrected tests (`docs/ai/FINAL_RESULTS.md`). | M3 | Done |
| FR-18 | **Batch assignment (lab only).** A CSP / constraint optimisation solver (MRV, forward checking, node limit) assigns many passengers at once and is compared with greedy assignment. It is not used by the live site. | M3 | Done |
| FR-19 | **Try the AI.** The results dashboard (`/matching-demo`) shows the final test results with a chart and lets a user try the model on their own inputs. The AI demo page (`/ai-demo`) shows the fare and interest-suggestion results. The zone page (`/zones/shortest-path`) finds the shortest path between zones with Dijkstra. | M3, M4 | Done |

### Data and analysis

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-20 | The M2 trip data is generated by a seeded simulator, checked by a validator and loaded into the database; it has a data dictionary (`data/README.md`). | M2 | Done |
| FR-21 | The AI data (900 drivers, 3,000 riders, 15,403 feasible pairs) is generated by a documented model (`docs/ai/DATA_GENERATING_MODEL.md`) and split by person into train, validation and test. | M3 | Done |
| FR-22 | Statistical analysis: EDA, fitted distributions with checks, confidence intervals, a parametric and a non-parametric test, chi-square tests, correlation and logistic regression (`notebooks/m3_statistical_analysis.ipynb`, train split only). | M3 | Done |

### Members and admin

| ID | Requirement | Milestone | Status |
|----|-------------|-----------|--------|
| FR-23 | A member can block another member (they are then never matched) and report a member. An admin reviews and resolves reports. | M4 | Done |
| FR-24 | Members get notifications about requests, acceptance, Ride now offers, cancellation, completion and payments. | M2, M4 | Done |
| FR-25 | Each member has a dashboard with what needs their action now and their ride history. | M4 | Done |

## Non-functional requirements

| ID | Requirement |
|----|-------------|
| NFR-01 | Data integrity is enforced by the database (foreign keys, CHECK constraints, unique indexes), not only by Python code. The schema has 15 tables in third normal form, managed by Alembic migrations. |
| NFR-02 | Privacy: all evaluation data is synthetic; live location is shared only with the accepted passenger and only until pickup; education is shown only as the member allows; gender is optional and used only for the member's own preference; no card number is stored. |
| NFR-03 | Reproducibility: the same seed produces the same data; the AI data files carry checksums; the evaluation protocol and the model were frozen before the test split was opened (`docs/ai/protocol_freeze.json`, `docs/ai/model_freeze.json`); the project runs from a clean machine by following the README or with Docker. |
| NFR-04 | Quality: Python 3.10 or later; code in modules (`app/`, `ai_lab/`, `simulation/`), not notebooks; automated tests with pytest; Git with pull requests. |
| NFR-05 | Security: passwords are hashed; CSRF protection on every form; rate limits on Ride now requests and location updates; admin rights checked on the server; no secrets in Git; the production configuration refuses to start without `SECRET_KEY` and `DATABASE_URL`. |
| NFR-06 | Explainability: every match shows the reasons behind its rank, and a ride that is not shown fails a named hard constraint. |
| NFR-07 | Browser hardening: every response has a Content-Security-Policy, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` and `Permissions-Policy`; signed-in pages are not cached; the development key is random and never the public default. |

## Diagrams

* Use cases: [diagrams/use-cases.md](diagrams/use-cases.md)
* Classes: [diagrams/class-diagram.md](diagrams/class-diagram.md)
* Database (ER): [diagrams/database-relationships.md](diagrams/database-relationships.md)
* Architecture: [diagrams/architecture.md](diagrams/architecture.md)
