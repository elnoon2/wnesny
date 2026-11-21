# Wnesny (ونسني)

Interest-based ride-sharing web app. It matches drivers and passengers on compatible routes and times, then ranks rides by shared interests, optional education, and conversation preferences. The full spec is in `docs/PROJECT.md`.

## Stack

- Python 3.12, Flask 3 (Application Factory)
- Flask-SQLAlchemy (SQLAlchemy 2), Flask-Migrate (Alembic), Flask-Login
- Jinja2 templates, Bootstrap 5 (standard LTR build), plain JS/CSS
- UI language: English only, left-to-right layout (`<html lang="en" dir="ltr">`). No translation library.
  All labels, flash messages, `BusinessRuleError` messages and error pages are written in clear English.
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
- **Datetimes (MVP assumption)**: everything is stored and compared as *naive local time*. Get "now" only from
  `app.models.base.local_now()`, never `datetime.now()`/`utcnow()` directly. The columns are declared
  `DateTime(timezone=True)`, but SQLite ignores that. Before deploying to PostgreSQL, switch to UTC-aware datetimes
  in one place, inside `local_now()`.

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

Request details (in `request_service`):
- A passenger can send at most one request per ride, whatever its status. A cancelled or rejected request cannot be re-sent.
- If a passenger cancels an **accepted** request, the request becomes `cancelled` and the ride stays `open`, so it can
  accept a new passenger later. Competing requests that were auto-rejected when the first one was accepted **stay
  rejected**. They are not restored to `pending`.
- Notifications are created with `notification_service.create_notification()`, which only adds to the session. The
  calling service commits, in the same transaction as the change.

## Chat (in `chat_service`)

- A conversation **is the accepted `RideRequest` itself**. There is no conversations table, and messages belong to
  the request.
- A conversation exists when the request is `accepted`, or when it already has messages, so history stays readable
  after a cancellation. There is no `accepted_at` column, so "has messages" stands in for "was accepted once". A
  request that was never accepted has no chat.
- A chat is **active** only when the request is `accepted` **and** its ride is `open` (`is_chat_active()`, the one
  function routes and templates use). A cancelled request, a cancelled ride or a completed ride makes it inactive.
  The two participants can still read the history, but nobody can send. This covers business rules 6, 8 and 10.
- Only the ride's driver and the accepted passenger can read or send. Anyone else gets a **404**, so the page does
  not reveal that the chat exists (`ChatNotFound`).
- Messages are stripped, cannot be empty, and are at most 1000 characters. The page renders them with `textContent`
  only, never `innerHTML`.
- Sending notifies the other person (`new_message`), but not if they already have an unread `new_message`
  notification for the same chat.
- Notifications store a relative `link`, and the paths are defined in `app/services/links.py`. Opening a notification
  only follows links that pass `is_safe_next_url`.

## Reviews (in `review_service`)

- Reviews are allowed only when the ride is `completed`.
- Only the two real participants can review: the ride's driver and the passenger of the ride's **accepted** request.
  A passenger whose request was rejected or cancelled is not a participant.
- The **reviewee is always decided by the service**: the driver reviews the accepted passenger, and the passenger
  reviews the driver. It is never read from the form.
- No self-reviews, and one review per participant per ride. The unique `(ride, reviewer)` constraint also catches
  double submits, and the resulting `IntegrityError` becomes "You have already reviewed this ride."
- The rating is a whole number from 1 to 5. The comment is optional, stripped, and at most 500 characters. Templates
  render comments with normal Jinja escaping.
- Reviews cannot be edited or deleted, because they are platform history.
- `get_review_context()` holds every "may this user review?" rule. The ride page and the review form both use it.
- A rating is **"a rating from other riders"** about shared rides. It is **never a safety, trust or personality
  score**, and the UI must not present it as one. With no reviews, show "No reviews yet", never 0.

## Maps (Leaflet 1.9.4 + OpenStreetMap, no API keys)

- **Coordinates are always optional.** Text addresses stay required and remain the source of truth, so every flow
  works with no map, with JavaScript off, or when the map services are down.
- A point is either complete (text plus both coordinates valid) or has both coordinates missing. A single coordinate
  is rejected. Latitude must be in [-90, 90] and longitude in [-180, 180], and both are rounded to 5 decimals. The one
  shared validator is `validation.clean_point()`.
- **Privacy:** a passenger's pickup and drop-off (on `RideRequest`) are visible only to the ride's driver and that
  passenger, never on public pages. Every page that shows them goes through `request_service.private_points()`. The
  driver's origin, destination and route are public (`ride_service.map_data()`).
- The UI tells users to "Choose a public meeting point, not your home address."
- `geo_service` is the **only** module that talks to the network. It uses the standard library `urllib` with a
  5-second timeout and an in-memory TTL cache. A server-side limit allows at most **1 request per second per
  service**, across all users. Any network error, timeout or bad response becomes `BusinessRuleError(UNAVAILABLE_MESSAGE)`,
  never a 500. Routing is best effort: if it fails, the ride is still created, just without a route.
- **Frontend safety:** server data reaches JavaScript only through `<script type="application/json">` tags rendered
  with `|tojson`. Map labels, popups and search results are set with `textContent`, never `innerHTML`. There is no
  search-as-you-type; searches run only on a button click or Enter.
- **Providers (checked against their usage policies on 2026-11-21):**
  - **Nominatim** (geocoding): at most 1 request per second, an identifying User-Agent with contact details, caching
    of results, and no autocomplete or bulk queries. It is meant for light, user-triggered use.
  - **OSRM demo server** (routing): at most 1 request per second, for reasonable non-commercial use, with no uptime
    guarantee.
  - **OSM standard tiles**: requires the visible attribution "© OpenStreetMap contributors" and forbids bulk or
    offline downloading. It is best-effort, with no SLA.

  All three are **for development and light use only**. Before real traffic, switch `GEOCODER_URL`, `ROUTING_URL`
  and `MAP_TILE_URL` (in config or `.env`) to another provider or a self-hosted server. No code changes are needed.
  Set `MAP_USER_AGENT` to identify the app with a real contact.

## Instant mode ("Ride now", in `instant_service`; backend and JSON API under `/api/instant/`)

- **It reuses everything that exists:** requests, accept/reject, chat, reviews, matching, blocking, notifications
  and rate limiting. Keep request logic independent of how a ride was created.
  - **An instant ride** is a normal `Ride` with `mode="instant"`, `departure_time = now`, the driver's live position
    (`current_lat`, `current_lng`, `location_updated_at`) and a best-effort route. **Going offline is cancelling it**
    through `cancel_ride`, so pending requests close and an accepted passenger is notified.
  - **A passenger's "Ride now"** is a normal `RideRequest` with `is_instant=True` and
    `offer_expires_at = now + INSTANT_OFFER_TTL_S`, created through `request_service.create_request`.
- **Shared rules, each extended once:**
  - In `_check_can_request`, instant rides replace "departure in the future" with "the driver's location is fresh"
    (`ride_service.is_location_fresh`).
  - `accept_request` refuses an expired offer.
  - `search_rides` only returns `mode="scheduled"` rides, so instant rides never appear in scheduled search,
    ranking or Find a ride.
- **Drivers already tried are excluded automatically** by the one-request-per-passenger-per-ride rule (and by the
  drivers tried in the current search window).
- **Dispatch** (`advance_dispatch`, called whenever the passenger checks the status, and idempotent): when the current
  offer expired, was rejected, or the driver went offline before answering, it offers the next candidate. It stops
  after `INSTANT_MAX_ATTEMPTS` instant requests within `INSTANT_SEARCH_WINDOW_MIN` minutes, or when no candidates are
  left. Then an expired offer stays pending-but-expired, and the status says `no_driver`.
  - `cancel_request` clears `offer_expires_at` on instant requests, which marks them "withdrawn by the passenger" so
    dispatch never resumes them.
  - Known race: two simultaneous status checks could offer two different drivers. The unique (ride, passenger) rule
    prevents offering the same driver twice.
- **Privacy:** the driver's live location is returned **only to the accepted passenger**, only while the request is
  accepted and the ride is open (`get_instant_status`). Pickup and drop-off still go only through `private_points()`.
- **Known limitation:** the driver's current position is compared with the pickup by **straight-line distance
  only** (`INSTANT_SEARCH_RADIUS_M`), not along the route. Direction is checked with the existing wrong-direction
  filter, but only when the instant ride has a route.
- **Limits:** location updates 1 per 3 seconds per user, and Ride now requests 6 per hour per user (`rate_limit.py`,
  in memory, per process). They are off in Testing, and the tests enable them.
- **Testing time:** always use `local_now()`. Tests control it with `app.models.base.set_clock()`, and nothing ever
  sleeps.
- **SQLite migrations:** `migrations/env.py` turns foreign keys off for the migration connection, because batch
  table rebuilds would otherwise fail on tables that other tables reference.

## Planned features (design decisions)

- The Go online and Request now **pages and the live map** come next, on top of the `/api/instant/` endpoints.

## Matching (in `matching_service`)

- The score is a **recommendation score from 0 to 100**: `M = wI·I + wE·E + wR·R + wP·P`. It is **not a safety,
  trust or personality score**, and the UI must never describe it that way. Every score shows the note "It is not a
  safety or trust rating."
- **Hard filters run first, then ranking.**
  - The base rules come from `ride_service.search_rides(..., exclude_driver=passenger, exclude_full=True)`: the ride
    is open, in the future, has no accepted passenger, and isn't the user's own.
  - `rank_rides` then removes rides outside `MATCH_TIME_WINDOW_MIN` (only when the passenger gave a time), and rides
    going the **wrong direction** (only when the ride has a route and the passenger gave both pickup and drop-off
    coordinates, and the pickup comes after the drop-off along the route).
- **Missing or private information is never a penalty.** A factor with no usable data is skipped, and the remaining
  weights are renormalised to sum to 1 (`combine()`).
- **Factors:**
  - **Interests:** Jaccard similarity of interest names.
  - **Conversation:** `MATCH_CHAT_MATRIX` (same preference 1.0, talkative with quiet 0.2, "depends" with anything
    else 0.7).
  - **Education:** used only when **both** users chose the `public` education setting and both have education info.
    Same institution and field 1.0, field only 0.7, institution only 0.5, level only 0.3, otherwise 0. A user whose
    education isn't public affects nobody's score or explanation, exactly as if they had no education info.
  - **Route:** `R = split·place + (1 − split)·time`, with `MATCH_ROUTE_TIME_SPLIT = 0.75`. *This split is a design
    assumption, to be evaluated later.* "Place" is the spatial score (distance from pickup/drop-off to the route,
    falling linearly to 0 at `MATCH_MAX_DETOUR_M`, using the lower of the two), or the text fallback (word overlap of
    the typed places) when there are no coordinates. "Time" falls linearly from 1 at the wanted time to 0 at the edge
    of the window.
- Weights and every threshold live in config (`MATCH_*`), never in code.
- **Explanations:** up to `MATCH_MAX_REASONS` plain sentences about the strongest factors only. Below
  `MATCH_LOW_SCORE`, or with no factor available, show one neutral sentence instead. It asks the passenger to
  complete their profile only when their own profile is missing interests or a conversation preference. Otherwise
  it says the ride is not a close match. Never mention safety, trust or personality.
- The scoring functions are **pure** (plain values in and out). Only `rank_rides` reads the database, in a fixed
  number of queries that doesn't grow with the number of rides.
- Visitors who aren't logged in see the plain search with no scores.

## Evaluation (`evaluation/`, see `evaluation/README.md`)

- All analysis code lives in the top-level `evaluation/` folder, with its own `evaluation/requirements-analysis.txt`
  (NumPy, pandas, SciPy, statsmodels, Matplotlib), installed in a separate `venv-analysis/`. **The app and
  `requirements.txt` must never import these.** The app must start, and its tests must pass, without them.
  `tests/test_evaluation.py` skips itself when they are missing.
- The evaluation **never reads or writes the database** and **never uses the network**. It works on plain in-memory
  objects and reuses the engine's **pure** functions (`hard_filter_reason`, `factor_scores`, `combine`,
  `route_score`, `ranking_key`, `score_ride`). Never copy scoring logic into `evaluation/`. If something is needed,
  make the engine function pure instead.
- Everything is reproducible: one seed in `evaluation/config.json`, recorded in `summary.json`.
- Ground truth comes from hidden synthetic variables (communities, corridors, time gaps) plus label noise, **never
  from the engine's score**. Results are supporting evidence only, and real-user feedback is needed
  (`evaluation/SURVEY.md`).
- Run it with `venv-analysis\Scripts\python -m evaluation.run_evaluation [--quick]`. That copies `summary.json` and
  the charts to `app/static/evaluation/`. The app's `/matching-demo` page reads that JSON with the standard `json`
  module only, and shows a friendly message if it is missing or malformed.

## Safety (light layer, in `safety_service`)

- **Blocking is silent.** The blocked user is never notified, and everything they see uses generic wording ("You
  can't send a request for this ride.", "This conversation is closed.").
- The one definition of "blocked" is a block **in either direction**: `blocked_between_clause()` (SQL) and
  `is_blocked_between()` (one pair). It is used by `request_service._check_can_request` (so no request button and
  a generic message), by `ride_service.search_rides` (each other's rides are hidden from search and therefore from
  ranking), and by `chat_service.is_chat_active` (the chat becomes inactive and its history stays readable). Never
  re-implement it.
- `block_user` runs in one transaction and cancels pending requests between the two users in both directions,
  without notifications. Accepted requests stay as they are. You can't block yourself or block someone twice.
- **Reports** are stored for human review only. The reason must be one of `REPORT_REASONS`, details are at most 500
  characters, and you can only report someone you shared a request with (any status, one as driver and the other as
  passenger). One open report per reporter and reported user. A report never changes ratings, never hides or bans
  anyone, and the reported user is never notified.
- Registration requires "I am 18 or older and I agree to the Terms and Privacy Policy". It is stored as
  `User.terms_accepted_at`. `/terms`, `/privacy` and `/safety` are public **drafts** that a legal professional must
  review before real use.
- **Failed-login limit:** 5 per 15 minutes per client IP **and** per normalised email (`app/rate_limit.py`, a
  sliding window), answered with a 429 page. It uses `request.remote_addr` only, never `X-Forwarded-For`. It is off
  in the Testing config, and the dedicated tests switch it on with a fake clock.
  **Limits are in memory and per process:** each worker process has its own counters, and a restart clears them. Use
  a shared store (for example Redis) before running several processes.

## Design system (Direction A, "Line map"; rules in `.claude/skills/wnesny-design`)

- Read the `wnesny-design` skill before touching any template, CSS, front-end JS or interface text.
- **Tokens** live once, in `app/static/css/theme.css` (`--wn-*`, which also override Bootstrap's `--bs-*`). Never
  hard-code a colour in a template.
  - Paper `#F4F7F6`, Surface `#FFFFFF`, Ink `#102A43`, Muted `#4F5F6B`, Rule `#D5DEDC`.
  - Teal `#0A6E69` is the one action and route colour.
  - Amber `#F2A900` is reserved for live and instant states. Use it as a fill under Ink, never as text on Paper.
  - Error `#B3261E`. Each colour has a tint.
- **Type:** Overpass 600/800 for headings and display, Atkinson Hyperlegible Next 400/700 for body text. They are
  self-hosted woff2 files in `app/static/fonts` (latin subset, `font-display: swap`, OFL licences included). Never
  request Google Fonts. The scale is 13/16/20/25/31/39 px.
- **Shape:** radius 4 px on controls and 8 px on panels. There is **one shadow**, `--wn-shadow-sheet`, for the live
  bottom sheet only. Dropdowns and modals use a 1 px border, and Bootstrap's `.shadow*` classes are neutralised.
- **Icons:** only `components/icon.html`, which uses the Tabler sprite `app/static/icons/tabler-sprite.svg` (MIT,
  only the icons in use). To add an icon, add its `<symbol>` to the sprite. No emoji, and no ★ or similar glyphs as
  icons. A test checks this.
- **Components** in `app/templates/components/`:
  - `icon`
  - `field` (a labelled form field)
  - `status_badge` (always an icon plus text, never colour alone)
  - `route_strip` (the brand line, used on ride cards and ride detail only)
  - `empty_state` (invites the next action)
  - `notice` and `flash_messages`
  - Ride cards and the match note are in `rides/_macros.html`.
- **Maps:** `map-theme.css` plus the marker factories in `map.js` (`WnesnyMap.markers`: stop, pickup, dropoff,
  driver, picker). They are built with DOM calls and `textContent` only, and there are no default Leaflet pins.
- **Navigation:**
  - Find a ride, Ride now, My rides and Chats appear in the top bar on desktop and in the tab bar on phones.
  - The bell stays visible, and the account menu holds everything else.
  - My rides shows the pending incoming count.
  - "Ride now" is a disabled placeholder with a "Soon" chip until the instant pages exist.
- **Rules:**
  - The match note "It is not a safety or trust rating." is visible as text, once on the list and on ride detail.
  - Focus stays visible (3 px teal outline).
  - Motion respects `prefers-reduced-motion`.
  - No hover effects on cards.
  - Never join meta strings with middle dots, and never add arrows to buttons.
  - Check every change at 375 px and 1280 px.

## Privacy

- Store passwords as hashes and never send them to the frontend. Normalise emails (lowercase, trimmed).
- Education is optional, with visibility `public` / `matches` / `private`. Coordinates are optional. No live GPS.
- Protect authenticated routes. Use CSRF on all forms. Keep secrets in environment variables (`.env`, never committed).

## Working rules

- Keep it simple. No microservices, no complex ML, no payments, no native mobile app.
- Don't add a new library without asking first.
- Write pytest tests for every business rule, covering both the allowed and the rejected case.
- Run `pytest` after every change and report the real result.
