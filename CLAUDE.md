# Wnesny (ونسني)

Interest-based ride-sharing web app. It matches drivers and passengers on compatible routes and times, then ranks rides by shared interests, optional education, and conversation preferences. The full spec is in `docs/PROJECT.md`.

## Stack

- Python 3.12, Flask 3 (Application Factory)
- Flask-SQLAlchemy (SQLAlchemy 2), Flask-Migrate (Alembic), Flask-Login
- Jinja2 templates, Bootstrap 5, plain JS/CSS
- SQLite for dev and test. Keep the schema PostgreSQL-compatible.
- pytest

## Architecture

- **Application Factory**: `create_app(config)`. Extensions are initialised in one place.
- **Models**: tables, columns, relationships and DB constraints only. No business logic.
- **Services**: all business rules and all transactions. This is the only layer that commits.
- **Routes**: thin. Parse input, call one service, render or redirect.
- **Templates**: display only. No logic beyond loops and conditionals for display.
- **Errors**: services raise `BusinessRuleError(message)`. Routes catch it and `flash()` the message. Never duplicate a rule check in a route or template.
- Never rebuild the database. Schema changes go through new migrations. Keep the migration history intact.
- Turn on SQLite foreign-key enforcement (`PRAGMA foreign_keys=ON`).

## Business rules (enforce in services, back with DB constraints where possible)

1. A user cannot request their own ride.
2. A cancelled or completed ride cannot receive new requests.
3. A ride has at most one accepted passenger (MVP capacity = 1). Use a partial unique index on `ride_requests(ride_id) WHERE status='accepted'`.
4. Accepting a request automatically rejects all other pending requests for that ride.
5. Acceptance runs in a single transaction.
6. A conversation exists only for an accepted request.
7. Only the driver and the accepted passenger can access a conversation.
8. Messages cannot be sent in an inactive conversation.
9. Cancelling a ride preserves its history. Use a status change, never a delete.
10. Cancelling a ride deactivates its conversation and notifies the accepted passenger.
11. Reviews are allowed only after the ride is completed.
12. Reviews must be between the actual ride participants (driver and accepted passenger).
13. Users cannot review themselves. Ratings are integers from 1 to 5.

One account can act as both driver and passenger.

## Matching

- Score: `M = wI·I + wE·E + wR·R + wP·P`, expressed as 0–100.
- Weights live in config, never hard-coded. Defaults: interests 0.45, education 0.20, route 0.25, conversation preference 0.10.
- Missing or private data is not penalised. Drop that factor and renormalise the remaining weights so they sum to 1.
- Hard constraints are filters, not score terms: departure within ±15 min, pickup detour ≤ 10 min, a seat is available.
- Every recommendation is explainable, for example "3 shared interests" or "departure times are close".
- The score is a recommendation score only. Never present it as a safety, trust, or personality score.

## Privacy

- Store passwords as hashes and never send them to the frontend. Normalise emails (lowercase, trimmed).
- Education is optional, with visibility `public` / `matches` / `private`. Coordinates are optional. No live GPS.
- Protect authenticated routes. Use CSRF on all forms. Keep secrets in environment variables (`.env`, never committed).

## Working rules

- Keep it simple. No microservices, no complex ML, no payments, no native mobile app.
- Don't add a new library without asking first.
- Write pytest tests for every business rule, covering both the allowed and the rejected case.
- Run `pytest` after every change and report the real result.
