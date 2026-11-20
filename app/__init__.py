"""Wnesny application factory."""

from flask import Flask

from app.config import config_by_name
from app.extensions import db, login_manager, migrate


def create_app(config_name: str = "development") -> Flask:
    if config_name not in config_by_name:
        raise ValueError(f"Unknown config '{config_name}'. Use one of: {', '.join(config_by_name)}")

    app = Flask(__name__)
    app.config.from_object(config_by_name[config_name])

    if config_name == "production":
        missing = [key for key in ("SECRET_KEY", "SQLALCHEMY_DATABASE_URI") if not app.config.get(key)]
        if missing:
            raise RuntimeError(f"Production config needs these environment settings: {', '.join(missing)}")

    db.init_app(app)
    # Batch mode lets Alembic alter SQLite tables (copy-and-move) in later migrations.
    migrate.init_app(app, db, render_as_batch=True)
    login_manager.init_app(app)

    from app import models  # noqa: F401  (register every table with SQLAlchemy and Alembic)

    from app.routes.main import bp as main_bp

    app.register_blueprint(main_bp)

    @app.context_processor
    def inject_layout_settings():
        return {
            "lang": app.config["LANGUAGE"],
            "text_dir": app.config["TEXT_DIRECTION"],
        }

    return app
