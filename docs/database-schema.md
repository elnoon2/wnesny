# Data dictionary

All times are stored as naive local time (Africa/Cairo in practice, see `docs/development-guide.md`). Money is **integer
piasters** (1 EGP = 100 piasters). The tables and columns below were added by migration `7192aa378266`. Earlier
tables are documented in `docs/development-guide.md`, and the diagram is in `diagrams/database-relationships.md`.

## New columns on existing tables

| Table.column | Type | Null | Meaning |
|---|---|---|---|
| `users.is_admin` | bool | no (false) | May open `/admin/reports`. Set only with `flask make-admin EMAIL`. |
| `users.onboarding_status` | string(20) | yes | null = questionnaire not answered yet; `skipped` or `completed`. |
| `interests.is_custom` | bool | no (false) | The name was added by a user, not the predefined list. |
| `rides.conversation_style` | string(20) | yes | The driver's choice for this ride (`talkative`, `quiet`, `depends`). Overrides the profile for compatibility. |
| `rides.preferred_field` | string(150) | yes | The driver's preferred field of study for this ride. It changes the ranking only, never who may request. |
| `rides.trip_stage` | string(20) | yes | null (accepted or no passenger), `en_route`, `arrived`, `started`, `completed`. |
| `rides.en_route_at` / `arrived_at` / `started_at` / `completed_at` | datetime | yes | When each stage happened. |
| `ride_requests.quote_id` | FK `fare_quotes.id` | yes, unique | The pre-booking quote this request confirmed. |
| `ride_requests.confirmed_amount_piasters` | int | yes (> 0) | The confirmed amount. The demo payment charges this. Requests from before quotes have null and keep the older suggested contribution. |
| `ride_requests.detour_s` | int | yes | Measured extra driving for the driver, in seconds (origin, pickup, drop-off, destination, minus origin to destination). |
| `ride_requests.detour_status` | string(20) | yes | `ok` (measured), `unverified` (routing unavailable), or null (no points, so it does not apply). |
| `ride_requests.pickup_pin` | string(8) | yes | One-time 4-digit PIN, shown only to the passenger. Cleared after it is verified. |
| `ride_requests.pin_attempts` | int | no (0) | Wrong PIN attempts. The start locks at `TRIP_PIN_MAX_ATTEMPTS`. |
| `ride_requests.pin_verified_at` | datetime | yes | When the driver entered the right PIN. |
| `reports.resolved_by_id` | FK `users.id` | yes | The admin who handled the report. |
| `reports.resolved_at` | datetime | yes | When it was handled. |
| `reports.resolution_note` | string(500) | yes | Internal note. Never shown to the reported user. |

## New tables

### `fare_quotes`: pre-booking quotes (`fare_service.create_quote`)
| Column | Type | Meaning |
|---|---|---|
| `id` | int PK | |
| `user_id` | FK users | The owner. Only the owner sees the quote (and its private points). |
| `ride_id` | FK rides, null | The ride quoted for. Null for a "Ride now" estimate from `/api/quotes`. |
| `ride_mode` | `shared` or `instant` | `shared` = shared-ride contribution, `instant` = instant-ride fare. |
| `pickup_*`, `dropoff_*` | text, lat, lng | The passenger's points. Confirmation must use the same points (rounded to 5 decimals). |
| `distance_m`, `duration_s` | int | Road distance and free-flow duration from OSRM for pickup to drop-off. |
| `route_geometry` | text JSON | The street route `[[lat, lng], ...]` shown on the map. |
| `breakdown_json` | text JSON | Base, distance and time parts, peak, minimum, rates, and the comparison with the other mode. |
| `total_piasters` | int > 0 | The quoted amount. |
| `pricing_version` | string | For example `eg-synthetic-2026.11`. |
| `status` | `active` or `confirmed` | Single use. |
| `created_at`, `expires_at`, `confirmed_at` | datetime | Valid for `QUOTE_TTL_MIN` minutes (default 10). |

### `onboarding_answers`
`id`, `user_id` (FK, cascade), `question_key` (`free_day`, `long_talk`, `last_activity`, `video`, `ride_chat`;
unique per user), `choice` (an option key), `text` (up to 300 characters), `created_at`. A new submission replaces
the user's answers.

### `interest_suggestions`
`id`, `user_id` (FK, cascade), `category` (one of 12 keys), `interest_name` (unique per user), `confidence` (0–1),
`snippet` (a short quote of the user's own answer), `model` (for example `local-lexicon-ngram-v1`), `status`
(`suggested`, `accepted`, `removed`), `created_at`, `decided_at`. Only accepted ones become `user_interests`, which
is what matching uses. Removed ones are not suggested again.

### `ride_preferred_interests`
`ride_id`, `interest_id` (composite PK, cascade). These are the driver's preferred interests for one ride (at most
8). For compatibility they are added to the driver's own interests.

### `zones` and `zone_routes` (loaded with `flask load-zones`)
- `zones`: `slug` (unique), `name_en`, `name_ar`, `governorate`, `point_name`, `lat`, `lng` (the zone's first public
  point) and `source` (the Nominatim query).
- `zone_routes`: `from_zone_id`, `to_zone_id` (unique pair, not equal), `distance_m`, `duration_s` (OSRM free-flow),
  `is_graph_edge` (part of the 3-nearest-neighbour zone graph), `verified` (false for test fixtures), `source`,
  `loaded_at`.

## Synthetic Egyptian dataset (`data/raw/egypt_trips_full.csv`, also described in `data/README.md`)

| Field | Unit / values | Meaning |
|---|---|---|
| `trip_id` | `EG-SYN-000001` … | Unique id. |
| `pickup_zone`, `dropoff_zone` | zone slug | From `zones_cairo_giza.json`. |
| `pickup_lat`, `pickup_lon`, `dropoff_lat`, `dropoff_lon` | degrees | Public points (OpenStreetMap). |
| `requested_at` | ISO 8601 with offset | Local Africa/Cairo time (+02:00 or +03:00). |
| `distance_km` | km | OSRM road distance of the pair. |
| `duration_min` | minutes | **Pre-booking** estimate: OSRM free-flow × traffic factor (peak 2.0, off-peak 1.5). |
| `ride_mode` | `shared`, `instant` | Shared-ride contribution or instant-ride fare. |
| `fare_egp` | EGP (0.50 steps) | Synthetic: formula × bounded noise (0.85–1.15), never below the minimum. |
| `pricing_version` | string | The formula version used. |
| `is_synthetic` | `True` | Always true. |
| `pickup_point`, `dropoff_point` | text | The point names. |
| `distance_band` | `short` (under 8 km), `medium` (8–20), `long` (20 or more) | |
| `time_period` | `morning_peak` (7–10), `midday` (10–16), `evening_peak` (16–20), `night` (20–7) | |
