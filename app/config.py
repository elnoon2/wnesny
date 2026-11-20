"""Configuration classes, selected by name in create_app()."""

import os


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Interface language and direction (Arabic, right-to-left by default).
    LANGUAGE = os.environ.get("LANGUAGE", "ar")
    TEXT_DIRECTION = os.environ.get("TEXT_DIRECTION", "rtl")

    # Matching weights. They must sum to 1.0. When a factor is missing or
    # private it is dropped and the remaining weights are renormalised.
    MATCH_WEIGHTS = {
        "interests": 0.45,
        "route": 0.25,
        "education": 0.20,
        "conversation": 0.10,
    }


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///wnesny_dev.db")


class TestingConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "testing-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


class ProductionConfig(BaseConfig):
    DEBUG = False
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")


config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
