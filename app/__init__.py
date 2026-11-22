"""Wnesny application factory."""

import os
from datetime import timedelta

from flask import Flask, render_template, url_for
from werkzeug.exceptions import HTTPException

from app.config import config_by_name
from app.extensions import db, login_manager, migrate


def create_app(config_name: str = "development") -> Flask:
    if config_name not in config_by_name:
        raise ValueError(f"Unknown config '{config_name}'. Use one of: {', '.join(config_by_name)}")

    app = Flask(__name__)
    app.config.from_object(config_by_name[config_name])
    app.config["CONFIG_NAME"] = config_name  # the demo commands refuse to run under "production"
    # Written by `python -m evaluation.run_evaluation`; tests point this at a temporary file.
    app.config.setdefault("EVALUATION_SUMMARY_PATH", os.path.join(app.static_folder, "evaluation", "summary.json"))

    if config_name == "production":
        missing = [key for key in ("SECRET_KEY", "SQLALCHEMY_DATABASE_URI") if not app.config.get(key)]
        if missing:
            raise RuntimeError(f"Production config needs these environment settings: {', '.join(missing)}")

    db.init_app(app)
    # Batch mode lets Alembic alter SQLite tables (copy-and-move) in later migrations.
    migrate.init_app(app, db, render_as_batch=True)
    login_manager.init_app(app)

    from app import models  # noqa: F401  (register every table with SQLAlchemy and Alembic)
    from app.cli import register_cli
    from app.csrf import init_csrf
    from app.rate_limit import init_instant_limiters, init_login_guard
    from flask_login import current_user

    from app.routes.auth import bp as auth_bp
    from app.routes.chat import bp as chat_bp
    from app.routes.dashboard import bp as dashboard_bp
    from app.routes.geo import bp as geo_bp
    from app.routes.instant import bp as instant_bp
    from app.routes.instant_pages import bp as instant_pages_bp
    from app.routes.main import bp as main_bp
    from app.routes.matching_demo import bp as matching_demo_bp
    from app.routes.notifications import bp as notifications_bp
    from app.routes.profile import bp as profile_bp
    from app.routes.requests import bp as requests_bp
    from app.routes.reviews import bp as reviews_bp
    from app.routes.rides import bp as rides_bp
    from app.routes.safety import bp as safety_bp
    from app.routes.pages import bp as pages_bp
    from app.routes.users import bp as users_bp
    from app.services import notification_service, request_service

    init_csrf(app)
    init_login_guard(app)
    init_instant_limiters(app)
    register_cli(app)
    for blueprint in (main_bp, auth_bp, profile_bp, rides_bp, requests_bp, chat_bp, notifications_bp,
                      reviews_bp, users_bp, dashboard_bp, geo_bp, matching_demo_bp, safety_bp, pages_bp, instant_bp,
                      instant_pages_bp):
        app.register_blueprint(blueprint)

    @app.context_processor
    def inject_navigation_counts():
        if current_user.is_authenticated:
            return {"unread_notification_count": notification_service.count_unread(current_user),
                    "pending_incoming_count": request_service.count_pending_incoming(current_user)}
        return {"unread_notification_count": 0, "pending_incoming_count": 0}

    @app.context_processor
    def inject_map_config():
        # Passed to map.js through a JSON script tag (see templates/_map.html). Tile URL and attribution come
        # from config, never from users.
        return {"map_config": {
            "tileUrl": app.config["MAP_TILE_URL"],
            "attribution": app.config["MAP_ATTRIBUTION"],
            "center": list(app.config["DEFAULT_MAP_CENTER"]),
            "zoom": app.config["DEFAULT_MAP_ZOOM"],
            "geocodeUrl": url_for("geo.geocode"),
            "reverseUrl": url_for("geo.reverse"),
            "iconSprite": url_for("static", filename="icons/tabler-sprite.svg"),
        }}

    @app.template_filter("distance")
    def format_distance(meters):
        if meters is None:
            return ""
        return f"about {meters / 1000:.1f} km" if meters < 10_000 else f"about {round(meters / 1000)} km"

    @app.template_filter("duration")
    def format_duration(seconds):
        if seconds is None:
            return ""
        minutes = max(1, round(seconds / 60))
        if minutes < 60:
            return f"about {minutes} min"
        hours, minutes = divmod(minutes, 60)
        return f"about {hours} h {minutes} min" if minutes else f"about {hours} h"

    @app.template_filter("arrival")
    def arrival_time(ride):
        """Departure plus the route's duration, or None when the duration is unknown (display only)."""
        if ride is None or ride.duration_s is None or ride.departure_time is None:
            return None
        return ride.departure_time + timedelta(seconds=ride.duration_s)

    @app.template_filter("datetime")
    def format_datetime(value, fmt: str = "%a %d %b %Y, %H:%M"):
        return value.strftime(fmt) if value else ""

    @app.errorhandler(HTTPException)
    def render_http_error(error: HTTPException):
        return render_template("errors/error.html", code=error.code, description=error.description), error.code

    return app
