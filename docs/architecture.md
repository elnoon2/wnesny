# Architecture

Wnesny is a modular Flask application built with the application factory pattern. This page explains the modules and the
design decisions behind them. The diagram is in [diagrams/architecture.md](diagrams/architecture.md).

## Modules

| Module | Responsibility |
|--------|----------------|
| `app/__init__.py` | `create_app()` application factory. Picks the configuration, fails fast on an unknown environment name or a production start without `SECRET_KEY` / `DATABASE_URL`, and registers the blueprints. |
| `app/config.py` | `DevelopmentConfig` (SQLite), `TestingConfig` (in-memory SQLite) and `ProductionConfig`, plus the pricing, Ride now, tracking and external-service settings. Values come from environment variables or a local `.env` file. |
| `app/extensions.py` | The shared `SQLAlchemy`, `Migrate` and `LoginManager` objects. Turns on `PRAGMA foreign_keys=ON` for every SQLite connection so foreign keys are really enforced. |
| `app/csrf.py`, `app/rate_limit.py` | One CSRF token per session, checked on every unsafe request; rate limits on Ride now requests and driver location updates. |
| `app/models/` | 17 tables (15 model classes and 2 link tables): columns, `CHECK` constraints, indexes, relationships. |
| `app/routes/` | Flask blueprints. They parse the request, call a service and render a page or return JSON; they never change rows directly. |
| `app/services/` | The business rules, one module per area (rides, requests, Ride now, trips, fares, payments, chat, reviews, blocks and reports, notifications, onboarding) and `ai_matching.py`, which connects the database to the AI. |
| `app/ai/` | Pure Python, no Flask and no database: the 12 hard constraints, the travel-time model on 231 stored points, Naive Bayes with its explanations, and the CSP batch solver used only in the lab. Frozen parameters and matrices are in `app/ai/data/`. |
| `app/cli.py` | `flask` commands: `seed-interests`, `load-zones`, `seed-demo`, `refresh-demo`, `clear-demo`, `make-admin`. Demo commands refuse to run under the production configuration. |
| `migrations/` | Alembic. The schema is changed only through migrations, never with `db.create_all()` on a real database. |
| `ai_lab/`, `simulation/`, `evaluation/`, `notebooks/` | Offline work: simulated data, training and the one-time test evaluation, the fare and interest experiments, and the statistical analysis. |

## Rules and where they are enforced

| Rule | Database | Service layer |
|------|----------|---------------|
| One account can drive one trip and ride in another (no separate account types) | one `users` table | no role checks |
| A ride has one driver and at most one accepted passenger | partial unique index `uq_ride_requests_one_accepted_per_ride` | `request_service.accept_request` refuses a second one; a database conflict becomes a clear error |
| A passenger has at most one pending Ride now offer, so a trip is never offered to two drivers at once | partial unique index `uq_ride_requests_one_pending_instant` | `instant_service.advance_dispatch` |
| A passenger cannot join their own ride or ask twice | `UNIQUE (ride_id, passenger_id)` | `request_service.create_request`; the matching also checks `not_own_ride` |
| Only the driver answers requests and runs the trip | none | `accept_request`, `reject_request`, `trip_service` and `ride_service` check the driver |
| The trip starts only with the passenger's one-time PIN, and is completed only after it started | `pin_attempts >= 0`, `trip_stage` check | `trip_service.start_trip`, `check_can_complete` |
| Only the two people of an accepted request can chat, pay and review | messages belong to a request | `chat_service`, `payment_service`, `review_service` |
| Reviews once per ride and reviewer, rating 1 to 5, no self-review | `CHECK` and `UNIQUE (ride_id, reviewer_id)` | `review_service` |
| A blocked member is never matched; no self-block or self-report | `UNIQUE (blocker_id, blocked_id)`, `CHECK` | constraint `not_blocked`, `safety_service` |
| Payments are simulated, allowed once the request is accepted, refunded if the driver cancels; no card number is stored | `CHECK` on amount, method and status; one payment per request | `payment_service`, `payment_gateway` |
| Live location is shared only with the accepted passenger and only until pickup | none | `tracking_service.update_ride_location` |

## Ride lifecycle

`status` says whether a ride is still open; `trip_stage` follows the trip once a passenger is accepted.

```mermaid
stateDiagram-v2
    [*] --> open: create_ride or go_online (Ride now)
    open --> cancelled: cancel_ride (driver, before the start)
    state open {
        [*] --> no_passenger
        no_passenger --> en_route: accept_request, mark_en_route
        en_route --> arrived: mark_arrived
        arrived --> started: start_trip (needs the PIN)
        en_route --> no_passenger: the passenger withdraws
        arrived --> no_passenger: the passenger withdraws
    }
    open --> completed: complete_ride (only after started)
    completed --> [*]: both people can now review
    cancelled --> [*]
```

A request goes `pending` to `accepted`, `rejected` or `cancelled`. An accepted passenger can withdraw until the trip
starts, which reopens the ride. When a ride is cancelled, its pending requests are cancelled and those passengers are
notified.

## Design decisions

- **Service layer, not logic in models or routes.** Rules such as "accept one request and reject the others" must run in one
  transaction. Keeping them in modules makes them testable without HTTP.
- **Constraints in the database as the last line of defence.** The service layer gives friendly errors; the database stops
  anything that slips through, for example two drivers accepting at the same moment.
- **AI as pure modules with frozen parameters.** The site and the offline lab use the same constraint and Naive Bayes code,
  so the numbers in the evaluation describe what the site really does. The parameter file is refused if its checksum
  does not match.
- **Hard constraints before the model.** A ride that is not feasible is never shown, whatever its score; the model only
  ranks the feasible ones.
- **SQLite for development, PostgreSQL-compatible schema.** The partial unique indexes and `CHECK` constraints work on both.
