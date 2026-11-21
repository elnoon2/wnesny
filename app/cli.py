"""Flask CLI commands (run with: flask --app run <command>)."""

import click
from flask import Flask

from app.services.interest_service import DEFAULT_INTERESTS, seed_interests


def register_cli(app: Flask) -> None:
    @app.cli.command("seed-interests")
    def seed_interests_command():
        """Add the default interests (safe to run more than once)."""
        added = seed_interests()
        click.echo(f"Added {added} interest(s); {len(DEFAULT_INTERESTS) - added} already existed.")
