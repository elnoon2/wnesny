# Architecture Diagram

Wnesny is a modular Flask application built with the application factory pattern. Routes only parse the request and
render the answer; business rules live in the service layer; the AI is pure Python in `app/ai/` with frozen parameters
in `app/ai/data/`. The same AI modules are used offline by `ai_lab/` for training and evaluation.

```mermaid
flowchart TD
    Browser["Browser<br/>Bootstrap 5, Jinja2 templates, Leaflet maps"]
    Routes["HTTP routes and JSON API<br/>app/routes/ (Flask blueprints)"]
    Auth["Login, sessions (Flask-Login), CSRF, rate limits"]
    Services["Service layer<br/>app/services/ (rides, requests, Ride now, trips,<br/>fares, payments, chat, reviews, blocks and reports)"]
    Matching["AI matching service<br/>app/services/ai_matching.py"]
    AI["Pure AI modules app/ai/<br/>constraints, travel_time, naive_bayes,<br/>nb_explanations, csp (lab only)"]
    Params[("Frozen AI data app/ai/data/<br/>NB parameters with checksum,<br/>231-point travel-time matrix")]
    Models["SQLAlchemy models<br/>app/models/ (17 tables)"]
    DB[("SQLite (dev and tests)<br/>PostgreSQL-compatible schema,<br/>Alembic migrations")]
    Ext["External services<br/>OpenStreetMap tiles, Nominatim (search),<br/>OSRM (street routes)"]
    Lab["Offline: ai_lab/, simulation/, evaluation/, notebooks/<br/>data generation, training, evaluation, statistics"]

    Browser --> Routes
    Routes --> Auth
    Routes --> Services
    Services --> Matching
    Matching --> AI
    AI --> Params
    Services --> Models
    Models --> DB
    Services --> Ext
    Browser --> Ext
    Lab --> AI
    Lab --> Params
```

## Layer responsibilities

| Layer | Responsibility |
|-------|----------------|
| Browser / templates | User-facing pages, maps, live updates of the trip and Ride now screens |
| HTTP routes | Parse requests, check the login, call a service, render a page or return JSON |
| Authentication and protection | Login and sessions, CSRF token on every unsafe request, rate limits on Ride now, admin check on the server |
| Service layer | Transactional business rules: ride and request life cycle, Ride now dispatch, trip steps with PIN, fares, simulated payments, chat, reviews, blocks, reports, notifications |
| AI matching service | Turns database rows into constraint inputs and Naive Bayes evidence, ranks rides and drivers, returns reasons |
| AI modules | 12 hard constraints, travel-time model on 231 points, Naive Bayes, CSP batch solver; no Flask and no database |
| Models and migrations | Tables, constraints, indexes, relationships; schema changes through Alembic |
| Offline lab | Simulated data, train/validation/test splits, baselines, the one-time test run, the statistics notebook |

See [architecture.md](../architecture.md) for module responsibilities and design decisions.
