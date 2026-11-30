# Wnesny (ونسني)

An interest-based ride-sharing web app for Cairo and Giza, built with Flask, Jinja, SQLAlchemy, Leaflet,
OpenStreetMap and OSRM. The full specification is in `docs/PROJECT.md`, the working rules are in `docs/development-guide.md`, the
schema diagram is in `docs/diagrams/database-relationships.md` and the columns are in `docs/database-schema.md`.

> **Course project.** Payments are simulated (demo mode, no real money). Trip fares and the Egyptian dataset are
> **synthetic**, priced with documented local assumptions, not verified market prices.

## Setup (Windows, Python 3.12)

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env            # then set SECRET_KEY and MAP_USER_AGENT
venv\Scripts\flask --app run db upgrade        # fresh database, or upgrade from any earlier release
venv\Scripts\flask --app run load-zones        # Cairo/Giza zones and the stored OSRM road matrix (offline)
venv\Scripts\flask --app run seed-demo         # optional demo data (prints the accounts and the password)
venv\Scripts\flask --app run run --port 5050
```

After the first setup, double-click `start.bat` to run the site: it updates the database, starts the server on
http://127.0.0.1:5050 and opens it in the browser. Close its window to stop the site.

To give someone admin rights (there is no web form for this):
`venv\Scripts\flask --app run make-admin someone@example.com`. Use `--revoke` to remove them.

Tests: `venv\Scripts\python -m pytest`. The analysis-only tests run with `venv-analysis\Scripts\python -m pytest`.

## Milestones, team documents and history

- **M1 and M2** were delivered from this repository's `main` on 2026-11-15 (tag `M2`): the proposal
  (`docs/proposal/`, `docs/M1_Proposal_Updated_Wnesny.pdf`), the M2 report (`docs/M2_Report_Wnesny.pdf`), the first
  EDA notebook (`notebooks/01_eda.ipynb`, kept with its saved results) and a 10-model database.
- **M3** (tag `M3`) replaces that code with the full application built since: the web app, the AI matching (hard
  constraints, Naive Bayes, CSP) with its frozen evaluation (`docs/ai/FINAL_RESULTS.md`), and the statistics
  notebook `notebooks/m3_statistical_analysis.ipynb`. The schema and the data generator changed between M2 and M3
  (see `docs/database-schema.md` and `ai_lab/data_dictionary.md`); the M2 code stays in the Git history at tag `M2`.
- **To update before M4:** `docs/requirements.md`, `docs/diagrams/use-cases.md`, `docs/diagrams/class-diagram.md`
  and `docs/diagrams/architecture.md` still describe the M2 system. AI use is recorded in `docs/ai_use_statement.md`
  (team, M2) and `docs/AI_USE_LOG.md` (entry by entry, from M3).

## What's new in this release

| Area | Where |
|---|---|
| Synthetic Egyptian dataset from Boston patterns | `simulation/` (see its README); generated files in `data/raw/` and `data/cleaned/` |
| Pricing formula (EGP, configurable, versioned) | `app/services/pricing.py`, `app/config.py` `PRICING` |
| Pre-booking quotes (server-side, saved, expiring, confirmed in piasters, used by the demo payment) | `fare_service`, `routes/quotes.py`, `POST /api/quotes` |
| Best Value: lowest estimated contribution among eligible rides, ties by earlier pickup | `fare_service.mark_best_value`, Find a ride |
| Shortest path in the zone graph (Dijkstra, km) | `zone_service`, `/zones/shortest-path` |
| AI matching: 12 hard constraints, then Naive Bayes ranking (match = expected chance of a good trip) | `app/ai/`, `ai_matching`, `request_service.measure_detour` |
| Instant-ride race fix (one pending offer per passenger) | partial unique index and `instant_service.advance_dispatch` |
| Trip stages with a one-time pickup PIN | `trip_service`, `routes/trips.py`, ride page |
| Admin review of user reports | `admin_service`, `/admin/reports` |
| Interest questionnaire (English; answers in English, Egyptian Arabic or Franco), suggestions, confirmation | `onboarding_service`, `interest_ai`, `/welcome/interests` |
| Driver ride preferences (interests, conversation style) used by the matching | Offer a ride, `ai_matching.ride_interest_names` |
| AI demo page (fare models, interest suggestions) and the final matching results with "Try the model" | `/ai-demo`, `/matching-demo` |

## Demo guide (after `seed-demo`)

1. **Questionnaire:** log in as `hana@…` (no interests yet) and open `/welcome/interests`. Answer in English or Egyptian Arabic,
   see the suggestions with quotes from your answers, then keep, edit or remove them and add your own. New accounts
   land there right after registering.
2. **Compatible ride:** open Find a ride and choose the pickup and drop-off on the map (without both points the
   rides are listed with no percentage). Only rides that pass every rule are shown, best match first; the match uses
   confirmed interests, the route, the time and the conversation style.
3. **Quote and book:** open a ride, pick the pickup and drop-off on the map, and press **Get a quote first**. The
   quote shows a breakdown, the street route, the shared-ride contribution, and an instant-ride fare for comparison.
   Then **Request to join for … EGP**.
4. **Driver:** log in as `karim@…`. Incoming requests shows the private points, the measured detour and the quoted
   amount. Accept, then on the ride page use **I'm on my way**, then **I've arrived**.
5. **PIN:** the passenger's ride page shows a 4-digit PIN. The driver types it to **Start ride**. After 5 wrong PINs
   the start locks until the passenger makes a new PIN. Then **Complete ride**.
6. **Pay and review:** the passenger pays the confirmed amount (demo), and both people get a "rate your ..."
   notification.
7. **Admin:** log in as `admin@…` and open **Admin: reports** in the account menu to review the open report and
   close it with a note. Any other account gets a 403.
8. **Zone graph** and **AI demo** are in the account menu.

## Reproduce the data and models

```powershell
python -m venv venv-analysis
venv-analysis\Scripts\python -m pip install -r requirements.txt -r evaluation/requirements-analysis.txt
venv-analysis\Scripts\python -m simulation.profile_boston --csv C:\path\to\rideshare_kaggle.csv
venv-analysis\Scripts\python -m simulation.generate_egypt          # 12,000 trips plus 4 samples
venv-analysis\Scripts\python -m evaluation.pricing.run_pricing              # baseline, Linear, Gradient Boosting
venv-analysis\Scripts\python -m evaluation.interests.run_interests          # add --no-embedding without the optional model
venv-analysis\Scripts\python -m ai_lab.export_dashboard                     # copy the final matching results to the site
venv-analysis\Scripts\python -m ai_lab.generate                             # pairs.csv for the matching AI (not in Git)
venv-analysis\Scripts\python -m ai_lab.stats_analysis                       # re-run the M3 statistics notebook
```

**Statistical analysis (M3):** [`notebooks/m3_statistical_analysis.ipynb`](notebooks/m3_statistical_analysis.ipynb),
on the training split of the matching data only: EDA, a fitted distribution with a Q-Q plot, a binomial
goodness-of-fit test, confidence intervals, a paired t-test and a Wilcoxon test, chi-square tests, correlations and a
logistic regression with rider-clustered errors, each with its assumptions checked and read in plain words. The
functions are in `ai_lab/stats_analysis.py` (tests: `tests/test_stats_analysis.py`). Open the notebook in VS Code
or Jupyter with the `venv-analysis` interpreter; it is saved with its results.

The old OSRM matrix and the zone catalog (`simulation/`) are committed, so all of this works offline (except
`profile_boston`, which needs the Kaggle CSV). The AI travel-time files in `app/ai/data/` are committed too: v2 (66
points) for the frozen evaluation and v3 (231 points over Cairo and Giza, `tools/build_travel_matrix_v3.py`) for the
site. Re-fetch the zone catalog and the old matrix with `simulation.build_zones` and `simulation.routes` (network, 1
request per second). Generated data goes to `data/raw/` and `data/cleaned/`, experiment results to `evaluation/output/` (all git-ignored). The small summaries are copied to
`app/static/evaluation/` for the AI demo page. Results and limitations are in `evaluation/README.md` and
`simulation/README.md`.

## Docker (optional)

Builds the web application only (the analysis packages stay outside the image). The database lives in a volume, so
it survives restarts. On start the container upgrades the database, loads the interests and the zones, and with
`WNESNY_DEMO=1` also the demo accounts.

```powershell
docker build -t wnesny .
docker run --rm -p 5050:5000 -v wnesny-data:/data -e SECRET_KEY=change-me -e WNESNY_DEMO=1 wnesny
```

Then open http://127.0.0.1:5050. Environment variables: `SECRET_KEY` (set your own), `DATABASE_URL` (default
`sqlite:////data/wnesny.db`), `WNESNY_DEMO` (`1` loads the demo data), and the optional ones in `.env.example`.

## External services and what depends on them

- **OSRM demo server** (`ROUTING_URL`): street routes when offering a ride, pre-booking quotes, and the measured
  detour. Quotes need it. When it is down, the page says so and the request can still be sent without a quote.
  The detour is then stored as "unverified".
- **Nominatim** (`GEOCODER_URL`): place search on the map, and the zone catalog build.
- **OSM tiles, Bootstrap and Leaflet from the jsDelivr CDN**: the page styling and maps. Without them, pages work
  but look unstyled.
- **Optional** `sentence-transformers` model (about 470 MB) for the embedding comparison only. The app uses its local
  model by default and falls back to it.
- **Not available:** real Egyptian reference fares and real labelled user answers. Accuracy against real prices and
  real users is **not** established (see `simulation/README.md`, section 5).
