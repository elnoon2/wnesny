"""Configuration classes, selected by name in create_app()."""

import os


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

    # Failed-login limit per client IP and per email (in-memory, per process: see CLAUDE.md).
    LOGIN_RATE_LIMIT_ENABLED = True
    LOGIN_MAX_FAILURES = 5
    LOGIN_WINDOW_SECONDS = 15 * 60
    # "Ride now" instant mode (see CLAUDE.md, "Instant mode").
    INSTANT_OFFER_TTL_S = int(os.environ.get("INSTANT_OFFER_TTL_S", "30"))          # a driver has this long to answer
    INSTANT_LOCATION_FRESH_S = int(os.environ.get("INSTANT_LOCATION_FRESH_S", "60"))  # older positions = offline
    INSTANT_SEARCH_RADIUS_M = int(os.environ.get("INSTANT_SEARCH_RADIUS_M", "5000"))  # driver to pickup, straight line
    INSTANT_MAX_ATTEMPTS = int(os.environ.get("INSTANT_MAX_ATTEMPTS", "5"))           # drivers tried per search
    INSTANT_SEARCH_WINDOW_MIN = int(os.environ.get("INSTANT_SEARCH_WINDOW_MIN", "10"))
    INSTANT_STATE_KEEP_MIN = int(os.environ.get("INSTANT_STATE_KEEP_MIN", "180"))  # reload shows a finished ride this long
    INSTANT_RATE_LIMIT_ENABLED = True
    INSTANT_LOCATION_LIMIT = (1, 3)        # location updates: 1 per 3 seconds per user
    INSTANT_REQUEST_LIMIT = (6, 3600)      # "Ride now" requests: 6 per hour per user

    # Shown on the privacy page. Replace with a real address before real use.
    CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "privacy@wnesny.example")

    # Matching weights. They must sum to 1.0. When a factor is missing or
    # private it is dropped and the remaining weights are renormalised.
    MATCH_WEIGHTS = {
        "interests": 0.45,
        "route": 0.25,
        "education": 0.20,
        "conversation": 0.10,
    }
    # Route factor R = split * spatial + (1 - split) * time when both parts exist (design assumption, to be evaluated).
    MATCH_ROUTE_TIME_SPLIT = float(os.environ.get("MATCH_ROUTE_TIME_SPLIT", "0.75"))
    MATCH_MAX_DETOUR_M = int(os.environ.get("MATCH_MAX_DETOUR_M", "3000"))  # spatial score reaches 0 here
    MATCH_TIME_WINDOW_MIN = int(os.environ.get("MATCH_TIME_WINDOW_MIN", "120"))  # hard filter when a time is given
    MATCH_MAX_REASONS = int(os.environ.get("MATCH_MAX_REASONS", "3"))
    MATCH_LOW_SCORE = int(os.environ.get("MATCH_LOW_SCORE", "35"))
    MATCH_CHAT_MATRIX = {
        "same": 1.0,               # talkative+talkative, quiet+quiet, depends+depends
        "talkative_quiet": 0.2,
        "depends": 0.7,            # "depends" with talkative or quiet
    }

    # Maps (Leaflet + OpenStreetMap, no API keys). The public servers below are for development and light use
    # only (see CLAUDE.md, "Maps"); point these URLs at another provider or a self-hosted server without code changes.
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
