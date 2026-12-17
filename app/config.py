"""Configuration classes, selected by name in create_app()."""

import os
from datetime import timedelta


def _env_center(name: str, default: tuple[float, float]) -> tuple[float, float]:
    """Read "lat,lng" from the environment, falling back to the default if missing or malformed."""
    try:
        lat, lng = (float(part) for part in os.environ[name].split(","))
        return lat, lng
    except (KeyError, ValueError):
        return default


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(days=14)   # a stolen cookie stops working after this long
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024               # no uploads exist; refuse big request bodies (DoS)

    # Failed-login limit per client IP and per email (in-memory, per process: see docs/development-guide.md).
    LOGIN_RATE_LIMIT_ENABLED = True
    LOGIN_MAX_FAILURES = 5
    LOGIN_WINDOW_SECONDS = 15 * 60
    # "Ride now" instant mode (see docs/development-guide.md, "Instant mode").
    INSTANT_OFFER_TTL_S = int(os.environ.get("INSTANT_OFFER_TTL_S", "30"))          # a driver has this long to answer
    INSTANT_LOCATION_FRESH_S = int(os.environ.get("INSTANT_LOCATION_FRESH_S", "60"))  # older positions = offline
    INSTANT_MAX_ATTEMPTS = int(os.environ.get("INSTANT_MAX_ATTEMPTS", "5"))           # drivers tried per search
    INSTANT_SEARCH_WINDOW_MIN = int(os.environ.get("INSTANT_SEARCH_WINDOW_MIN", "10"))
    INSTANT_STATE_KEEP_MIN = int(os.environ.get("INSTANT_STATE_KEEP_MIN", "180"))  # reload shows a finished ride this long
    INSTANT_RATE_LIMIT_ENABLED = True
    INSTANT_LOCATION_LIMIT = (1, 3)        # location updates: 1 per 3 seconds per user
    INSTANT_REQUEST_LIMIT = (6, 3600)      # "Ride now" requests: 6 created per hour per user (refused tries do not count)

    # Simulated payments (a course project: no real money). The suggested contribution is
    # distance_km * FARE_COST_PER_KM_EGP / FARE_SHARE_COUNT, rounded to FARE_ROUND_TO_EGP, never below FARE_MIN_EGP.
    # FARE_COST_PER_KM_EGP is a rough running cost (fuel plus wear) and MUST be adjusted to current fuel prices.
    FARE_COST_PER_KM_EGP = float(os.environ.get("FARE_COST_PER_KM_EGP", "3.0"))
    FARE_SHARE_COUNT = int(os.environ.get("FARE_SHARE_COUNT", "2"))       # driver and one passenger share the cost
    FARE_ROUND_TO_EGP = int(os.environ.get("FARE_ROUND_TO_EGP", "5"))
    FARE_MIN_EGP = int(os.environ.get("FARE_MIN_EGP", "10"))
    FARE_DETOUR_FACTOR = float(os.environ.get("FARE_DETOUR_FACTOR", "1.3"))  # only for straight-line distances
    # Egyptian pricing (pre-booking quotes and the synthetic dataset; see app/services/pricing.py and
    # simulation/README.md). ALL money values are LOCAL ASSUMPTIONS in EGP, not verified market prices.
    # Only the RELATIVE shape comes from the Boston profile (shared vs standard ratios, surge size), never a USD
    # conversion. Calibrate with real Egyptian reference quotes before any real use.
    PRICING = {
        "version": "eg-synthetic-2026.11",
        "currency": "EGP",
        "round_to_piasters": 50,                      # totals are rounded to 0.50 EGP, halves up
        "modes": {
            # A driver going your way anyway: the passenger's share of the trip cost (the Wnesny "contribution").
            # Base, per km and minimum are the instant values times the Boston shared/standard ratios
            # (intercept 0.814, per km 0.775, price at 3 km 0.802; data/cleaned/boston_profile.json).
            "shared": {"label": "Shared ride contribution", "base_egp": 10.0, "per_km_egp": 3.10,
                       "per_min_egp": 0.60, "minimum_egp": 24.0, "peak_applies": False},
            # A driver who comes to you now: an instant-ride fare. Local assumption (base, per km, per min, minimum).
            "instant": {"label": "Instant ride fare", "base_egp": 12.0, "per_km_egp": 4.00,
                        "per_min_egp": 0.75, "minimum_egp": 30.0, "peak_applies": True},
        },
        # Peak hours on Egyptian working days (Sunday to Thursday). Boston shows no hour pattern in surge, so the
        # hours are a local assumption; the size is bounded by Boston's median surge multiplier (1.25).
        "peak": {"multiplier": 1.20, "max_multiplier": 1.25, "workdays_python": [6, 0, 1, 2, 3],
                 "hours": [[7, 10], [16, 20]]},
        # OSRM durations are free-flow. Expected in-traffic minutes = OSRM minutes x this factor (local assumption).
        "traffic_factor": {"off_peak": 1.5, "peak": 2.0},
    }
    QUOTE_TTL_MIN = int(os.environ.get("QUOTE_TTL_MIN", "10"))    # a pre-booking quote is valid this long
    # Live driver tracking for the accepted passenger (tracking_service). The pickup ETA (driver -> pickup, OSRM) is
    # refreshed at most every MIN_INTERVAL s and only after MIN_MOVE m of movement, at least every MAX_AGE s, and a
    # failed route is retried after RETRY s. A GPS heading counts only above HEADING_MIN_SPEED m/s; otherwise the
    # bearing of a movement of at least HEADING_MIN_MOVE m; otherwise the previous direction is kept.
    TRACKING_ROUTE_ETA = True             # off in Testing; the tracking tests switch it on and mock the route
    TRACKING_ETA_MIN_INTERVAL_S = int(os.environ.get("TRACKING_ETA_MIN_INTERVAL_S", "10"))
    TRACKING_ETA_MAX_AGE_S = int(os.environ.get("TRACKING_ETA_MAX_AGE_S", "60"))
    TRACKING_ETA_MIN_MOVE_M = int(os.environ.get("TRACKING_ETA_MIN_MOVE_M", "75"))
    TRACKING_ETA_RETRY_S = int(os.environ.get("TRACKING_ETA_RETRY_S", "20"))
    TRACKING_HEADING_MIN_SPEED_MS = float(os.environ.get("TRACKING_HEADING_MIN_SPEED_MS", "1.5"))
    TRACKING_HEADING_MIN_MOVE_M = float(os.environ.get("TRACKING_HEADING_MIN_MOVE_M", "8"))
    TRIP_PIN_MAX_ATTEMPTS =int(os.environ.get("TRIP_PIN_MAX_ATTEMPTS", "5"))
    # Interest suggestions from the questionnaire (interest_ai). "local" = keyword + character n-gram model in the app
    # (no extra library). "embedding" uses an optional multilingual sentence-embedding model when it is installed,
    # and falls back to "local" when it is not. The threshold was tuned on the validation split (evaluation/interests).
    INTEREST_MODEL = os.environ.get("INTEREST_MODEL", "local")
    INTEREST_EMBEDDING_MODEL_NAME = os.environ.get(
        "INTEREST_EMBEDDING_MODEL_NAME", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    INTEREST_SUGGEST_THRESHOLD = float(os.environ.get("INTEREST_SUGGEST_THRESHOLD", "0.70"))  # tuned on validation (F0.5)
    PAYMENT_RATE_LIMIT_ENABLED = True
    PAYMENT_LIMIT = (10, 3600)             # pay attempts: 10 per hour per user
    # Each quote calls the routing service (one shared call per second) and stores a row, so it is limited per user.
    QUOTE_RATE_LIMIT_ENABLED = True
    QUOTE_LIMIT = (30, 600)                # price quotes: 30 per 10 minutes per user

    # Shown on the privacy page. Replace with a real address before real use.
    CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "privacy@wnesny.example")

    # Matching is the Naive Bayes model + hard constraints in app/ai (app/services/ai_matching.py); its limits
    # (10 min detour, +-15 min pickup time, 1.5 km to a supported point) are part of the frozen protocol, not settings.
    # Below this match percentage the card shows a neutral hint instead of reasons.
    MATCH_LOW_SCORE = int(os.environ.get("MATCH_LOW_SCORE", "35"))
    # Shown on the search page: the pickup-time window of the arrival_time_ok constraint (display only).
    MATCH_TIME_WINDOW_MIN = 15

    # Maps (Leaflet + OpenStreetMap, no API keys). The public servers below are for development and light use
    # only (see docs/development-guide.md, "Maps"); point these URLs at another provider or a self-hosted server without code changes.
    GEOCODER_URL = os.environ.get("GEOCODER_URL", "https://nominatim.openstreetmap.org")
    GEOCODER_COUNTRY_CODES = os.environ.get("GEOCODER_COUNTRY_CODES", "eg")  # bias results to Egypt; "" = worldwide
    ROUTING_URL = os.environ.get("ROUTING_URL", "https://router.project-osrm.org")
    MAP_TILE_URL = os.environ.get("MAP_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    MAP_ATTRIBUTION = os.environ.get(
        "MAP_ATTRIBUTION",
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    )
    # Nominatim requires an identifying User-Agent with contact details. Set your own in .env.
    MAP_USER_AGENT = os.environ.get("MAP_USER_AGENT", "Wnesny/1.0 (student project; set MAP_USER_AGENT in .env)")
    DEFAULT_MAP_CENTER = _env_center("DEFAULT_MAP_CENTER", (30.0444, 31.2357))  # Cairo, Egypt
    DEFAULT_MAP_ZOOM = int(os.environ.get("DEFAULT_MAP_ZOOM", "11"))
    GEO_TIMEOUT_SECONDS = 5
    GEO_CACHE_TTL_SECONDS = 3600
    GEO_MIN_INTERVAL_SECONDS = 1.0  # at most 1 request per second to each map service (their usage policies)


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///wnesny_dev.db")


class TestingConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "testing-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    LOGIN_RATE_LIMIT_ENABLED = False  # the rate-limit tests switch it on
    INSTANT_RATE_LIMIT_ENABLED = False
    PAYMENT_RATE_LIMIT_ENABLED = False  # the payment rate-limit test switches it on
    QUOTE_RATE_LIMIT_ENABLED = False    # the quote rate-limit test switches it on
    TRACKING_ROUTE_ETA = False          # tests that check the pickup ETA switch it on and mock the routing call


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")


config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
