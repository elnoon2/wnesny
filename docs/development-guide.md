# Wnesny (ونسني)

Interest-based ride-sharing web app. It matches drivers and passengers on compatible routes and times, then ranks rides by shared interests, optional education, and conversation preferences. The full spec is in `docs/PROJECT.md`.

## Stack

- Python 3.12, Flask 3 (Application Factory)
- Flask-SQLAlchemy (SQLAlchemy 2), Flask-Migrate (Alembic), Flask-Login
- Jinja2 templates, Bootstrap 5 (standard LTR build), plain JS/CSS
- UI language: English, left-to-right layout (`<html lang="en" dir="ltr">`). No translation library.
  All labels, flash messages, `BusinessRuleError` messages and error pages are written in clear English.
  The whole interface is English, including the interest questionnaire. Users may still TYPE answers in Egyptian
  Arabic or Franco: `interest_ai` understands them, and free-text boxes use `dir="auto"` so typed Arabic reads correctly.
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
- **Opening the chat PAGE marks it read:** `notification_service.mark_read_for_link(user, "new_message", link)` marks
  that user's own unread `new_message` notifications for exactly this chat link as read, in the same request.
  - It runs only after `get_chat` succeeds, so a non-participant gets a 404 and changes nothing.
  - The `/messages` polling endpoint never marks anything read.
  - A message that arrives while the page is open creates a new unread notification until the page is opened
    again. That is the existing de-duplication rule.
- **Unread on the chats list** comes from the user's own unread `new_message` notifications, matched exactly by
  chat link (`notification_service.unread_links`, one query). Messages have no read flag.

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
- **"No drivers" says why** (`no_driver_reason`, appended to `NO_DRIVERS_MESSAGE`): nobody online, online but stale,
  none within the radius, all busy or already asked, or heading another way. It reveals no driver details.
- **Dispatch** (`advance_dispatch`, called whenever the passenger checks the status, and idempotent): when the current
  offer expired, was rejected, or the driver went offline before answering, it offers the next candidate. It stops
  after `INSTANT_MAX_ATTEMPTS` instant requests within `INSTANT_SEARCH_WINDOW_MIN` minutes, or when no candidates are
  left. Then an expired offer stays pending-but-expired, and the status says `no_driver`.
  - `cancel_request` clears `offer_expires_at` on instant requests, which marks them "withdrawn by the passenger" so
    dispatch never resumes them.
  - **Race fixed:** the partial unique index `uq_ride_requests_one_pending_instant` allows at most ONE pending instant
    request per passenger. When two status checks dispatch at once, the second offer is refused by the database,
    `create_request` rolls back, and `advance_dispatch` returns the winner's offer, so only one driver is ever asked
    (regression test: `tests/test_instant_race.py`). `request_now` retires an old expired-but-pending offer in the
    same transaction.
- **Privacy:** the driver's live location is returned **only to the accepted passenger**, only while the request is
  accepted and the ride is open (`get_instant_status`). Pickup and drop-off still go only through `private_points()`.
- **Road time, not straight line:** the driver's live position and the pickup are snapped to the stored road matrix
  (`TravelTimeModel.for_site()`, v3) and compared in **model minutes** (`ai_matching.plan_for`, limit
  `INSTANT_MAX_PICKUP_MIN`). A point outside the supported area is refused instead of guessed. The matrix holds
  free-flow minutes, so real in-traffic time is longer.
- **Limits:** location updates 1 per 3 seconds per user, and Ride now requests 6 per hour per user (`rate_limit.py`,
  in memory, per process). Only Ride now requests that are created count: a try the app refuses (no driver near, a place
  outside the covered area) does not use up the limit. They are off in Testing, and the tests enable them.
- **Testing time:** always use `local_now()`. Tests control it with `app.models.base.set_clock()`, and nothing ever
  sleeps.
- **SQLite migrations:** `migrations/env.py` turns foreign keys off for the migration connection, because batch
  table rebuilds would otherwise fail on tables that other tables reference.

## Instant pages (`/instant/drive`, `/instant/ride`; `instant_pages.py`, `templates/instant/`)

- **Thin pages, live JavaScript.** The pages render static markup and a JSON config (URLs, offer TTL) through
  `|tojson`. Everything live goes through `/api/instant/*` with `fetch` and polling, and there is no framework.
  - `instant_common.js` holds `fetch` with `X-CSRFToken`, the error kinds (network, auth, rate, rule), loops that
    never overlap, the countdown and marker glide.
  - `instant_driver.js` and `instant_passenger.js` hold each page's logic.
  - Every timer and the geolocation watch stop on `beforeunload`/`pagehide` and when going offline.
- **A reload restores state** from two endpoints. Both are for the current user only and take no parameters.
  - `GET /api/instant/driver/state` returns `{ride, accepted}` (nulls when offline). The passenger's points go
    through `private_points()`.
  - `GET /api/instant/passenger/state` returns `{request: {request_id, status, points}}` or `{request: null}`.
    It may advance the dispatch. It returns null after the passenger withdrew. "No driver" is kept for the
    search window, and completed or cancelled rides for `INSTANT_STATE_KEEP_MIN`.
  - The status includes `location_age_s`, computed on the server, so "updated N seconds ago" never depends on the
    browser's clock.
- **Driver:**
  - The position comes from the browser's geolocation, or from a draggable marker (or a map click) that always
    works, for demos and when location is blocked.
  - Location is sent every 5 s, never closer than 3.2 s apart. An unchanged position is skipped unless 20 s have
    passed. A drag sends at once.
  - Offers are polled every 3 s, and the countdown re-syncs on every poll.
  - After accepting, the trip runs ON this screen, one step and one button at a time (Uber style): "I'm on my way",
    "I've arrived", the passenger's PIN with "Start ride", then "Complete ride". The buttons call the JSON trip
    actions (`/rides/<id>/trip/...`); the stage comes back in `driver_state()["accepted"]["trip"]`. The map shows the
    pickup before the start and the drop-off after it. Ride now shows the passenger the same steps, a line for the
    current one, and the PIN until the start (`get_instant_status()["trip"]`); at the end it offers payment and rating.
  - A stale position shows "You appear offline. Resume to receive requests." and the badge says Offline until the
    driver resumes (riders cannot be matched with a stale position).
  - The starting marker at the map centre is only a placeholder: Go online is refused until the driver uses their
    location or drags/clicks the marker to where they are (otherwise they would be matched at the default centre).
- **Passenger:**
  - The status is polled every 3 s, polling pauses while the tab is hidden, and it stops on a final state.
  - The screen is rendered from the server's `state` only. When `request_id` changes while waiting, the server
    moved on to another driver.
- **Failures:**
  - A 401 or a redirect to login stops everything and shows a login link.
  - A network error shows "Reconnecting…" and keeps trying.
  - A 429 on location updates slows down quietly.
  - Rule errors show the server's message.
- The `instant_request` notification links to `/instant/drive`.
- **Match and people cards (both sides):**
  - `ai_matching.score_existing(request, now)` scores the request with the SAME Naive Bayes model as Find a ride
    (no preferred time). Both sides see the same percentage and reasons.
  - `instant_service.match_for(request, viewer)` wraps it.
  - The passenger's status adds `driver` and `match` only in the `waiting` and `accepted` states, for the current
    offer.
  - The driver's offers and the accepted request in `driver/state` add `passenger` and `match`.
  - In the frontend, `components/person.html` renders `<template>`s, and `WnInstant.personSummary()`,
    `personName()` and `matchBadge()` fill them with `textContent`.
  - The match note appears once per screen, not per card. A response without a card still works with just the
    name.
- **People cards** (`people_service.person_card(viewer, other, include_vehicle=False)`) are plain dicts:
  - Fields: id, name, rating (`{average, count}`, or None with no reviews), shared interest names (sorted), the
    count of other interests, bio (at most 160 characters), education and profile_url.
  - Education is included only when `can_view_education` allows it.
  - A card never contains the email or anything private.
- **Vehicle details** (`User.vehicle_model`, `vehicle_color` and `vehicle_plate`, all optional and edited on the
  profile):
  - Validation: a plate may contain letters in any script, digits, spaces and hyphens. Values are stripped, runs of
    spaces are collapsed, and an empty value clears the field.
  - They are visible ONLY to the passenger whose request on that ride is accepted, while the ride is not cancelled,
    and never across a block. `people_service.vehicle_visible()` is the one rule. It feeds `include_vehicle` and
    `vehicle_for_ride_page()`.
  - They never appear on the public profile, in search, in a waiting offer, to other passengers, or to the driver
    in their own views.
  - With nothing filled in, the page shows "Car details not added".
- Pickers can be driven from other scripts: dispatch `wn:setpoint` (`{lat, lng}`) or `wn:resize` on a
  `[data-picker]` element.

## Matching (in `ai_matching`, built on `app/ai/`)

The old weighted engine is retired. The site never imports it; its pure scoring functions are archived in
`ai_lab/legacy_engine.py` only as an evaluation baseline, so the one-time final results stay reproducible.

- **Two steps: hard constraints, then ranking.** `ai_matching.check_pair` runs the 12 constraints of
  `app/ai/constraints.check_all` (docs/ai/CONSTRAINTS.md) on the ride A -> D and the passenger's B -> C, snapped to the
  supported points of the travel-time model (`app/ai/travel_time.py`, `app/ai/data/`). The site reads **v3** (231
  points: the 66 v2 points and their times unchanged, plus 41 more Cairo and Giza areas such as Shubra, El Matareya,
  Imbaba, Faisal, Helwan, El Rehab and Madinaty, listed in `EXTRA_AREAS` and built by
  `tools/build_travel_matrix_v3.py`); the frozen evaluation in `ai_lab/` keeps reading v2. Every map picker shades
  the covered area (`ai_matching.coverage()` in `map_config`) and warns at once when a point is outside it. A ride that breaks any of
  them is not shown and cannot be requested; the first broken rule's plain sentence is the reason.
  - Supported area: every point within **1.5 km** of a supported point. Detour **at most 10 model minutes**. Pickup
    time within **±15 minutes** of the passenger's preferred time (only when they gave one). Direction, seat,
    blocks, gender preference, own ride, and **no overlap** with the driver's or the passenger's other confirmed trips
    (half-open intervals, so back-to-back trips are fine). These limits come from the frozen protocol, not config.
  - The detour stored on a request (`request_service.measure_detour`) comes from the same matrix: offline,
    deterministic, never "unverified".
  - The overlap rule is checked again at accept time (`ai_matching.overlap_problem` in `accept_request`).
- **Ranking:** `app/ai/naive_bayes.predict` with the frozen parameters `app/ai/data/nb_params_v1.json` (checksum
  checked at load). Seven evidence variables: shared interests, detour, pickup-time gap, busy hour, conversation pair,
  education match, trip length. The percentage shown is `match_percentage` = the model's expected chance of a good
  trip (rated 4 or 5). It is **not** a rating of the person, and the UI never calls it one.
- **Missing or private information is skipped, never a penalty.** Education counts only when both people made it
  public. A ride's conversation style overrides the driver's profile; its preferred interests are added to the
  driver's interests (`ride_interest_names`).
- **Find a ride needs both map points.** Without a pickup and a drop-off, rides are listed soonest first with no
  percentage and the message `NEEDS_POINTS_MESSAGE`. New rides must have both a start and a destination inside the
  supported area (`ride_service.require_supported_points`).
- **Ride now:** the ride starts at the driver's live position, now. A driver is offered only if every constraint
  holds and they reach the pickup within **15 model minutes** (`INSTANT_MAX_PICKUP_MIN`).
- **Reasons:** at most three plain sentences from the strongest contributions (`naive_bayes.reasons_for`). Below
  `MATCH_LOW_SCORE` the card shows a neutral hint instead.
- **Batch assignment** (`app/ai/csp.py`, branch and bound with a node limit) is for the demo and small batches only.
- Visitors who aren't logged in see the plain search with no percentages.

## Evaluation (`ai_lab/`, docs in `docs/ai/`)

- All analysis code lives in `ai_lab/` (the matching AI) and `evaluation/pricing/`, `evaluation/interests/`, with
  their own `evaluation/requirements-analysis.txt`, installed in `venv-analysis/`. **The app and `requirements.txt`
  must never import these.** The app must start, and its tests must pass, without them.
- The protocol is frozen (`docs/ai/protocol_freeze.json`, v1.2) and the test split was opened **once** for the final
  run (`ai_lab/final_run.py`, 2026-11-28; `docs/ai/FINAL_RESULTS.md`). Never run it again.
- `venv-analysis\Scripts\python -m ai_lab.export_dashboard` copies the final numbers to
  `app/static/evaluation/final_summary.json` and the run-time chart. `/matching-demo` reads that JSON with the
  standard `json` module only, shows a friendly message if it is missing or malformed, and offers a "Try the model"
  form (`demo_service.try_model`) that scores a made-up pair with the site's Naive Bayes model.

## Trip stages and pickup PIN (in `trip_service`)

- After acceptance the DRIVER moves the trip forward one stage at a time: `en_route` → `arrived` → `started` (needs
  the passenger's 4-digit PIN) → `completed` (`ride_service.complete_ride`, which now REQUIRES `started`).
- The PIN is created at acceptance (or lazily for requests accepted before this release), shown only to the
  passenger (`trip_panel`), compared with `hmac.compare_digest`, and cleared once verified (one-time). Wrong PINs
  count; at `TRIP_PIN_MAX_ATTEMPTS` (5) the start locks until the passenger makes a new PIN (`reset_pin`).
- Every stage notifies the passenger (`trip_en_route`, `trip_arrived`, `trip_started`); completing notifies BOTH
  people with a link to the review form (`ride_completed`, link `links.review`).
- A started ride cannot be cancelled by the driver, and its accepted passenger cannot withdraw. A withdrawal before
  the start resets the stage to null so the ride can take a new passenger.
- Tests reach "started" with `tests/factories.start_trip(ride_id, driver)`, which runs the real services.
- Every action also answers JSON (`Accept: application/json`): `{"message", "trip"}`, or `{"error", "trip"}` with
  400. `GET /rides/<id>/trip` returns `trip_panel` for the viewer (null for anyone but the driver and the accepted
  passenger), and `POST /rides/<id>/trip/complete` completes with the same rule as `/rides/<id>/complete`.
- The ride page shows a "Trip in progress" banner at the top and reloads itself at `#trip` when the stage changes
  (`static/js/trip_watch.js`, every 5 s, never while the driver is typing a PIN). Tests: `tests/test_trip_flow_live.py`.

## Pricing, quotes and Best Value (`pricing`, `fare_service`)

- `app/services/pricing.py` is the ONE documented formula (pure): base + per km + per minute × expected minutes
  (OSRM minutes × traffic factor), × the peak multiplier (instant fare only, Sun–Thu peak hours, capped), never below
  the minimum, rounded to 0.50 EGP. Every number is in `config["PRICING"]` (version `eg-synthetic-2026.11`): local
  ASSUMPTIONS in EGP, with only the shared/instant ratios informed by the Boston profile. The synthetic dataset
  generator calls the same function.
- **Quotes:** `fare_service.create_quote` prices the passenger's own trip on the server from the OSRM route
  (pickup → drop-off), saves a `FareQuote` (breakdown, street route, the other mode for comparison) valid for
  `QUOTE_TTL_MIN`. The client never sends an amount. A routing failure saves nothing and says the request can still
  be sent without a quote.
- **Confirmation** (`create_request(..., quote_id=)` → `claim_quote`): the owner only (someone else's quote looks
  missing), not expired, not used, same ride, same pickup and drop-off; then the request stores
  `confirmed_amount_piasters` and the quote becomes `confirmed` (the unique `quote_id` stops double use).
- **Payment:** `fare_service.amount_for_request` = the confirmed amount, else the older `suggest_contribution`
  (requests from before quotes keep working).
- Display: a "shared-ride contribution" is always labelled differently from an "instant-ride fare", and every quote
  says it is a demo estimate with the pricing version.
- **Best Value** (`mark_best_value`, Find a ride): among the eligible rides of the same search (same trip, time
  window, shared service), the lowest ESTIMATED contribution (`estimate_offer`, from the passenger's segment of the
  route; no network); ties go to the earlier estimated pickup, then the ride id. The page says why.

## Zone graph (`zone_service`, `/zones/shortest-path`)

- `flask load-zones` loads the 14 Cairo/Giza zones and the stored OSRM matrix (`simulation/`). Each zone
  connects to its 3 nearest zones by road (plus reverse edges); weight = road km. `dijkstra()` is pure.
- The page is labelled "Shortest path in the zone graph" and compares with the direct route. It is NOT a street
  route; street routes for real points come from OSRM in the booking flow. Unverified fixtures are labelled.

## Admin (`admin_service`, `/admin/reports`)

- `User.is_admin`, granted only with `flask make-admin EMAIL` (`--revoke`). Every service call checks it on the
  server; routes answer 403 to anyone else.
- An admin marks a report `reviewed` or `closed` with an optional note; who and when are stored. It never changes
  ratings, hides or bans anyone, and the reported user is never notified (the reporter gets a neutral note).

## Interest questionnaire and suggestions (`onboarding_service`, `interest_ai`)

- Offered right after registration (skippable) and from the profile. Five indirect questions in English,
  choices plus short free text. The conversation question is an EXPLICIT choice that sets the preference.
- `interest_ai.LocalSuggester` (default, no extra library): lexicon (Egyptian Arabic, English, Franco), Arabic
  normalisation, prefix stripping, negation ("مش", "مبحبش", ma-…-sh), choice mapping, character 3-grams. It ABSTAINS
  below `INTEREST_SUGGEST_THRESHOLD` (0.70, tuned on validation). Each suggestion quotes the user's own words.
- `INTEREST_MODEL="embedding"` tries an optional multilingual sentence-embedding model (`sentence-transformers`,
  NOT an app requirement, imported only inside `get_suggester`) and falls back to the local model when it is missing.
- Only ACCEPTED (or self-added) interests are written to `user_interests`, the only interests matching reads.
  Removed suggestions are remembered and not suggested again. The field of study can be confirmed with its
  visibility (the existing education visibility).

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

## Design system (Direction A, "Line map"; rules in `docs/design-system.md`)

- Read `docs/design-system.md` before touching any template, CSS, front-end JS or interface text.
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
- **Logo:** the "W route" is the letter W drawn as a road, from a pickup ring to a drop-off stop. It replaces the
  W, so the wordmark reads "Wnesny".
  - The header renders it inline with `components/logo.html` (`wordmark()`), coloured by theme tokens, as one
    image named "Wnesny".
  - Files for use outside the app are in `app/static/brand/`: the full logo with the font embedded, the mark, and
    the favicon. Their rules are in `app/static/brand/README.md`.
  - Never recolour, stretch or add effects, and never use amber in the logo.
- **Components** in `app/templates/components/`:
  - `icon`
  - `field` (a labelled form field)
  - `status_badge` (always an icon plus text, never colour alone)
  - `route_strip` (the brand line, used on ride cards and ride detail only)
  - `empty_state` (invites the next action)
  - `notice` and `flash_messages`
  - Ride cards and the match note are in `rides/_macros.html`.
- **Form components** (added with restyle batch 1):
  - `forms.html` has `field`, `textarea_field` and `password_field` (with a Show/Hide button). Extra attributes are
    passed as a dict (`attrs={'maxlength': 120}`) and rendered with `|xmlattr`, never as a raw string.
  - `choices.html` has `segmented` (radios with a one-line description each), `interest_chips` (checkboxes with a
    live "N selected" count) and `tag` (a read-only interest; shared ones get a check icon).
  - `notice.html` has `form_summary`: flashed messages shown inside the form, used by pages that override
    `{% block flashes %}`.
  - `_people.html` has `rating_stars`, which shows five star icons plus the number, or "No reviews yet".
  - `js/forms.js` handles the password toggles, the inline checks on `form[data-check]` (only the rules the inputs
    declare; messages tied with `aria-describedby` and listed in the summary) and the selected counts.
  - `js/ride_preview.js` builds the live route preview on Offer a ride.
  - The selected state of chips and segments never relies on colour alone: it adds a check icon and a heavier
    border.
  - Invalid fields show a red border and a message, without Bootstrap's "!" icon.
  - The shared error page (`errors/error.html`) shows a plain heading, one sentence and one action (Go to home, or
    Log in for 401 or 403 when signed out). Werkzeug's generic texts are replaced. Custom 400 and 429 descriptions
    are kept.
- **List components** (added with restyle batch 2):
  - Lists are **rows, not cards**: `.wn-rows` / `.wn-row`, separated by Rule lines and spacing. Past or cancelled
    rows use `.wn-row--quiet`.
  - `rows.html` has:
    - `section_heading`: a heading with an optional count, shown as text.
    - `ride_route`: the date line plus the route strip, timed or untimed for instant rides. Its link covers only
      the route, so the row's buttons stay clickable.
    - `post_button`: a POST form with CSRF and an optional `data-confirm`.
    - `interest_tags`: shared interests first, then the rest.
  - `badges.html` has `instant_badge`: amber only while the request is live (pending).
  - `empty_state` takes an optional second action.
  - **Confirmations:** the question is a `data-confirm` attribute with normal Jinja escaping, and `js/confirm.js`
    (loaded on every page) asks it. Never build JavaScript strings from user data. No template uses `onsubmit`
    any more (the Block menu and the ride page moved over in the last batch), and a test checks this.
  - Row buttons carry no icons; icons stay where they carry meaning (status badges, pickup and drop-off).
  - Signed out on phones (420 px or narrower), the header links wrap onto a second line so "Create an account"
    fits.
  - The register action is called "Create an account" everywhere: the header, the Log in link, and the page and
    its button.
- **Read-only data added for batch 2.** Nothing writes, and no rule, route, form field or column changed. The
  query count is fixed and never grows per row; tests check this.
  - `request_service.pending_counts_by_ride(driver)` runs one grouped query for My rides.
  - My rides also gets `online_ids`: open instant rides with `ride_service.is_location_fresh`.
  - `list_incoming_requests` and `list_my_requests` eager-load the ride, driver and passenger.
  - `people_service.person_cards(viewer, others)` builds many cards with a fixed number of queries: interests,
    ratings, and at most one for education.
  - `person_card` also carries `other_interests` (names).
  - `profile_service.education_visible_ids(owners, viewer)` holds the one education rule, in set form.
    `can_view_education` calls it.
  - My requests gets `ratings` (`get_rating_summaries`) and `to_rate` (ride ids from `list_pending_reviews`).
  - `get_dashboard` adds `live_ride` (`instant_service.open_instant_ride`) and `instant_request`
    (`instant_service.active_instant_request`). That is a plain lookup: the dashboard never writes and never
    advances the dispatch.
  - `RideEntry.given_rating` is the stars that user gave, from their own review only.
- **Read-only data added for batch 3.** No rule, route, form field, JSON key or column changed. The only
  behaviour change is the chat-page mark-read described under Chat.
  - `chat.detail` passes `other_rating` (`review_service.get_rating_summary`) and `can_report`
    (`safety_service.can_report`, the existing rule) for the header's More menu.
  - `chat.index` passes `unread_links`.
  - `notifications.index` passes `today = local_now().date()`. The template only compares dates (Today and
    Earlier).
  - `chat_service.list_my_chats` now runs a fixed number of queries. The block flag comes from
    `blocked_between_clause` in the same query, and `is_chat_active` and the list share `_is_active()`.
- **Chat page** (`chat/detail.html`, `js/chat.js`):
  - **Messages:** a flat list built the same way by Jinja and by the JavaScript. A date separator appears when
    the day changes, then a sender line ("You" or the other person's name, plus the time) when a group starts.
    A group is the same sender, the same day, at most 10 minutes apart. Then the bubble.
  - **Whitespace:** `pre-wrap` is on `.wn-msg__text` only.
  - **Composer:** at the bottom of a `100dvh` column, clear of the tab bar and `env(safe-area-inset-bottom)`.
    The viewport meta has `interactive-widget=resizes-content`, and the footer is hidden on phones.
  - **Sending:** Enter sends and Shift+Enter adds a new line. A counter appears from 900 characters. Errors show in
    a notice above the composer, and the typed text is kept, including text typed while a message is sending.
  - **Scrolling:** auto-scroll only near the bottom. Otherwise a "New messages" button appears.
  - **Polling:** every 3 s. It pauses while the tab is hidden, stops on `pagehide`/`beforeunload`, and stops for
    good once the chat is closed.
- **Badges and the bell:** `status_badge` adds `active` and `closed` for chats. Unread uses a text label (or
  hidden "Unread:" text) plus a heavier weight and a dot. The bell link reads "Notifications, 3 unread
  notifications", with no badge at zero.
- **Notification icons:** an icon appears only where it encodes the type: request (inbox), chat (message),
  review (star) or ride (route). Unknown types get none.
- **Restyled pages:**
  - Batch 1: home, Find a ride, ride detail, the instant pages, Register, Log in, Edit profile, Public profile,
    Offer a ride and the error pages.
  - Batch 2: My rides, Incoming requests, My requests, Dashboard and History.
  - Batch 3: the chats list, the chat page, Notifications and the bell.
  - Last batch: the review form, the report form, Blocked users, Terms, Privacy, Safety tips and Matching Results.
    The `_people.html` interest pills and stars were also restyled.
  - **The design system now covers every page.** Nothing is left to restyle. New pages start from the shared
    components and `theme.css`.
  - The dashboard shows a "Needs your attention" list first, with only the items that exist and never a zero
    count. When there is nothing at all, it shows one empty state with two actions.
- **Last-batch components:**
  - `choices.html` has:
    - `star_input`: five real radios, 1 to 5, in order so the arrow keys work. Each has a visible word (Poor,
      Fair, Good, Very good, Excellent). Stars fill up to the chosen one through `:has`, and the chosen one gets a
      border and bold text.
    - `radio_list`: a plain radio group with a filled dot and a heavier border when chosen.
    - `name_chips`: chips for plain names.
  - `textarea_field(count_from=…)` shows "N characters left" near `maxlength`.
  - `forms.js` checks `fieldset[data-required-group]` and links the message to the fieldset with
    `aria-describedby`.
  - `.wn-column` is the narrow form column. `.wn-prose` is the reading layout for Terms, Privacy and Safety. The
    draft notice is `pages/_draft.html`.
  - `.wn-report`, `.wn-table` and `.wn-figure` lay out Matching Results. Charts get descriptive alt text.
  - The rating-star colour is the token `--wn-star`.
- **Still needs Python (the sweep found these):** three texts built in Python join places with "→":
  - `request_service._route()`, used in request notifications.
  - The `review_received` notification text in `review_service`.
  - `ChatSummary.route` in `chat_service`. No template shows it any more.

  Templates can't change them. Use "Origin to Destination" when that Python is next touched.
- **Maps:** `map-theme.css` plus the marker factories in `map.js` (`WnesnyMap.markers`: stop, pickup, dropoff,
  driver, picker). They are built with DOM calls and `textContent` only, and there are no default Leaflet pins.
- **Navigation:**
  - Find a ride, Ride now, My rides and Chats appear in the top bar on desktop and in the tab bar on phones.
  - The bell stays visible, and the account menu holds everything else.
  - My rides shows the pending incoming count.
  - "Ride now" goes to `/instant/ride`. "Drive now" is in the account menu and on the home page.
- **Instant (live) rules:**
  - Amber appears only on live and instant things: the driver marker, online and waiting badges, the offer's
    left edge, the countdown bar and the Ride now button.
  - The countdown is a bar that empties over the offer time, with "N s left" as text.
  - The passenger's live screen is the map plus `.wn-sheet`, the only element with a shadow. It is a bottom sheet
    on phones and floats bottom-left on desktop.
  - With reduced motion, the sheet appears instead of sliding and the driver marker jumps instead of gliding.
  - Server text gets into the DOM only through templates cloned from Jinja components (badges, route strip) and
    filled with `textContent`.
- **Rules:**
  - The match note "It is not a safety or trust rating." is visible as text, once on the list and on ride detail.
  - Focus stays visible (3 px teal outline).
  - Motion respects `prefers-reduced-motion`.
  - No hover effects on cards.
  - Never join meta strings with middle dots, and never add arrows to buttons.
  - Check every change at 375 px and 1280 px.

## Payments (simulated; course project, no real money)

- **No real money, no provider, no network.** Every payment screen shows "Demo payment. No real money is charged
  and no card details are stored." It is a plain sentence. The interface says "contribution", never "price" or
  "fare". The currency is EGP.
- **Money is always integer piasters** (`Payment.amount_piasters`, checked > 0). Display goes through the `egp`
  filter or `fare_service.egp_label`.
- **Card details are NEVER stored or logged**, not even partly:
  - The number, expiry and CVV go from the form to `payment_gateway.validate_card`, are used once for the fake
    charge, and are dropped.
  - Only the method and a masked label ("Demo card") are saved.
  - After an error, the form keeps the method and the expiry, never the number or the CVV.
  - A test dumps the database, the logs and the pages and searches for the test card numbers and the CVV.
- **Model:** `Payment` has `request_id` (unique: one payment per request), payer, payee, amount, currency,
  method (`cash`, `demo_card`, `demo_wallet`), `method_label`, status (`pending`, `paid`, `failed`,
  `refunded`), `failure_reason`, a unique `reference` (`WN-XXXXXX`), `created_at`, `paid_at` and
  `refunded_at`. The migration is `c4e1a9d27b30`.
- **`fare_service.suggest_contribution(ride, request=None)`:**
  - The distance is the ride's route distance. For an instant request with no route, it is the straight
    line from pickup to drop-off times `FARE_DETOUR_FACTOR`. Otherwise there is none.
  - The amount is km × `FARE_COST_PER_KM_EGP` / `FARE_SHARE_COUNT`, rounded to the nearest `FARE_ROUND_TO_EGP`
    (halves up) and never below `FARE_MIN_EGP`.
  - No distance means `None`: the page says "Agree on the contribution in the chat", shows no Pay button and
    creates no payment.
  - The client never sends an amount.
  - **`FARE_COST_PER_KM_EGP` (default 3.0, about fuel plus wear) must be adjusted to current fuel prices.**
- **`payment_gateway.FakeGateway`** is deterministic and offline:
  - Card numbers must pass the Luhn check, the expiry must not be in the past, and the CVV must be 3 digits.
  - `4000 0000 0000 0002` is always "Card declined". Any other valid test card succeeds.
  - The demo wallet always succeeds. Cash never goes through the gateway.
- **`payment_service`** holds every rule:
  - Only the passenger of an **accepted** request can pay, on a ride that is not cancelled and with no block
    between the two (the one blocking rule).
  - A second attempt returns the existing payment and never charges again. A failed card is retried on the
    same row.
  - Cash stays `pending` until the driver (payee) runs `confirm_cash`. Confirming twice does nothing extra.
  - Card and wallet become `paid` or `failed`.
  - Notification types: `payment_cash_pending`, `payment_received`, `payment_confirmed`, `payment_refunded`.
    Links go to the ride page or the receipt.
- **Refunds:** `refund_on_cancel(request)` is hooked **once** each into `cancel_ride` (so `go_offline` too) and
  `cancel_request`, inside their transactions.
  - A paid card or wallet payment becomes `refunded`, and the passenger is notified.
  - A pending or failed payment becomes `failed` with no money movement.
  - A paid cash payment stays paid.
  - The existing cancel behaviour and notifications are unchanged.
- **Who sees payments:** only the payer and the payee (`get_payment`, `get_payment_for_request` and
  `payment_box`). Anyone else gets a 404.
  - `list_payments` and the row badges (`payments_by_request`, `payments_by_ride`) run a fixed number of
    queries.
  - Reviews, chat and completing a ride never depend on payment.
- **Routes** (`routes/payments.py`, thin): `POST /requests/<id>/pay` is rate limited (10 per hour per user, in
  memory), `POST /payments/<id>/confirm-cash`, `GET /payments/<id>` (the receipt) and `GET /payments`. The two POSTs
  answer JSON when the client asks for it.
  - The instant status and the driver state add a `payment` key (status, badge, amount, method, receipt,
    pay and confirm URLs, and the notice) without changing any existing key.
- **Interface:**
  - `components/payment.html` has `contribution_section`, `pay_form`, `payment_badge`, `demo_notice` and
    `payment_templates`. The instant pages clone the templates through `WnInstant.paymentBox`, filled with
    `textContent` only.
  - `js/payment.js` shows the card fields only for Demo card and switches the button between "Pay 45 EGP" and
    "Choose cash".
  - Status badges: `pay_pending` "Pending cash", `pay_paid`, `pay_failed` and `pay_refunded`.
- **Terms and Privacy** say that payments are simulated for a course project and that card details are never
  stored.

## Demo data (`app/services/demo_seed.py`, commands in `app/cli.py`)

- **Commands:**
  - `flask --app run seed-demo [--password TEXT]` removes the old demo data, then creates it again. Running it
    twice never duplicates anything. It also makes sure the interest list exists.
  - `flask --app run refresh-demo` makes the two instant drivers' `location_updated_at` fresh, keeping their
    positions. A driver who went offline goes online again. Run it just before a presentation, because a
    position counts as fresh only for `INSTANT_LOCATION_FRESH_S`. It fails with a clear message when there is no
    demo data.
  - `flask --app run clear-demo` removes every demo user and everything that belongs to the demo, then prints the
    counts. It is safe to run when there is no demo data.
- **What gets created:**
  - 12 users, including the main passenger (`mariam@…`), the main driver (`karim@…`), two instant drivers
    (`omar@…`, `nour@…`) and a user with no interests (`hana@…`).
  - 14 open scheduled rides over the next 7 days, including one in the opposite direction to show the
    wrong-direction filter.
  - Pending, accepted and rejected requests, one with private points, and an active chat.
  - Two completed rides with reviews in both directions, and one cancelled ride.
  - Two drivers online for Ride now.
  - Simulated payments: one paid demo-card payment on a completed ride, and one pending cash payment on the
    accepted request. `clear-demo` deletes payments involving demo users or demo requests.
  - Notifications, all made by the services themselves.
  - The command prints the accounts, the password, a Ride now trip to try and a five-step guide.
- **Safety rules:**
  - Demo users are recognised **only** by the email domain `@demo.wnesny.test`. `clear_demo` deletes, in
    foreign-key order:
    - messages in demo requests or sent by demo users
    - reviews on demo rides or involving demo users
    - reports and blocks involving demo users
    - demo users' notifications
    - requests by demo users or on demo rides
    - demo rides, then the demo users' interest links, then the demo users
  - It never touches anything else, and a test proves it with real users, rides, requests, messages, reviews,
    notifications and blocks present.
  - The commands refuse to run when `CONFIG_NAME` is `production` (`create_app` sets it) and print why.
  - Every row goes through the normal services, so every rule applies. Exceptions:
    - The two completed rides are created for tomorrow, completed and reviewed through the services, and only
      then have their departure moved into the past (a commented direct write, demo rows only).
    - `refresh-demo` writes the fresh timestamp directly.
  - **No network:** while seeding, `_offline_routes()` swaps `geo_service.get_route` for `offline_route()`, a
    straight line with a slight bend, a distance from the points and about 30 km/h. The real function is restored
    afterwards. Never call the seed inside the running web process.
- **The demo password** (`DEMO_PASSWORD`, printed by the command) is public and hashed like any other password.
  **Never use it, or any demo account, on a real deployment.** Always run `clear-demo` before real users join.

## Sharing a temporary link (`share.ps1`, Cloudflare quick tunnel; not hosting)

- **Start the app:** `powershell -ExecutionPolicy Bypass -File .\share.ps1` activates `venv` and starts the
  existing app factory (through `run.py`) on `127.0.0.1:5000` with the **debugger and reloader off**. It adds no
  library and never starts the tunnel.
  - It refuses to run when `FLASK_CONFIG` is `production`. It checks again after `.env` is loaded.
  - It refuses when port 5000 is busy.
  - When `.env` sets no `SECRET_KEY`, it uses a random key for that run only, so the public development key never
    reaches the internet.
- **Before sharing:** run `venv\Scripts\flask --app run refresh-demo`.
- **Start the tunnel** in a second window:
  `cloudflared tunnel --url http://localhost:5000 --allowed-mail <friend email>`. Protected quick tunnels need
  cloudflared 2026.9.3 or later.
- **Warnings:**
  - Without `--allowed-mail`, **anyone with the link can reach the app**.
  - Demo accounts share a **public** password, so never put real personal data in a shared copy.
  - All tunnel visitors share one address (`127.0.0.1`) for the failed-login limit.
  - The link dies when either window closes. That is intended.

## Security (in `app/security.py`, `csrf.py`, `rate_limit.py`)

- **Headers on every response** (one `after_request` hook): `Content-Security-Policy` (scripts only from this site and
  `cdn.jsdelivr.net`; images from this site, data URIs, the CDN and the tile server named in `MAP_TILE_URL`; no objects,
  no framing, forms only to this site), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy`, `Permissions-Policy` (geolocation only for this site), and `Strict-Transport-Security` when the
  session cookie is secure. Signed-in pages also get `Cache-Control: no-store`.
  - Adding a script or style from another host needs a change in `content_security_policy()` and a test in
    `tests/test_security_hardening.py`. Do not add inline `<script>` code or `onclick=` attributes; put code in `static/js/`.
- **Secret key:** production refuses to start without `SECRET_KEY`. In development, when `SECRET_KEY` is not set, the app
  creates a random key once and keeps it in `instance/secret_key` (ignored by Git), so a phone or a tunnel can never
  see the public default key (`load_dev_secret_key`).
- **Passwords:** 8 to 128 characters (a longer one is refused before hashing, so a huge password cannot burn CPU).
  Failed logins are limited per address and per email (`LOGIN_MAX_FAILURES` in 15 minutes).
- **Sessions:** the cookie is `HttpOnly` and `SameSite=Lax` (and `Secure` in production); a session lasts 14 days
  (`PERMANENT_SESSION_LIFETIME`). Request bodies over 1 MB are refused (`MAX_CONTENT_LENGTH`; there are no uploads).
- **Debugger:** `run.py` binds to `127.0.0.1`. `run_lan.py` binds to the network with the debugger always off.
- **Still true, and by design:** limits are in memory per process (use Redis before running several workers);
  registration says "an account with this email already exists" (a usability choice that reveals which emails are
  registered); the simulated card gateway never stores card data.

## Phone on the same Wi-Fi (`run_lan.py`, `lan.bat`)

- Double-click `lan.bat` (or `python run_lan.py`): it updates the database, starts the site on `0.0.0.0:5050` and prints
  the link for the phone, for example `http://192.168.1.20:5050`. Phone and computer must be on the same network.
- It refuses `FLASK_CONFIG=production`, keeps the debugger off and uses the random key in `instance/secret_key`.
- Use your own Wi-Fi or hotspot, not a public or university network (everyone there can reach the site, and the demo
  accounts share a public password). Windows may ask to allow Python through the firewall: allow it on private networks.
- **GPS:** browsers give the location only to `https://` pages or `localhost`, so "Ride now" cannot read a phone's
  position over a plain `http://` link. For https on a phone use `share.ps1` (tunnel). Everything else works.

## Privacy

- Store passwords as hashes and never send them to the frontend. Normalise emails (lowercase, trimmed).
- Education is optional, with visibility `public` / `matches` / `private`. Coordinates are optional. No live GPS.
- Protect authenticated routes. Use CSRF on all forms. Keep secrets in environment variables (`.env`, never committed).
  Details of headers, keys and the phone link are in the Security and Phone sections above.

## Working rules

- Keep it simple. No microservices, no complex ML, no payments, no native mobile app.
- Don't add a new library without asking first. (scikit-learn, tzdata and the optional sentence-transformers were
  added to `evaluation/requirements-analysis.txt` only, for the requested fare and interest experiments.)
- Write pytest tests for every business rule, covering both the allowed and the rejected case.
- Run `pytest` after every change and report the real result.
