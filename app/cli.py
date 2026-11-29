"""Flask CLI commands (run with: flask --app run <command>)."""

import click
from flask import Flask, current_app

from app.services.interest_service import DEFAULT_INTERESTS, seed_interests

PRODUCTION_REFUSAL = "Refusing to run: demo data commands never run under the Production config."


def _refuse_in_production() -> None:
    """Checked before anything touches the database."""
    if current_app.config.get("CONFIG_NAME") == "production":
        raise click.ClickException(PRODUCTION_REFUSAL)


def _print_try_trip(result_pickup, result_dropoff) -> None:
    click.echo("Ride now trip to try (matches the two online demo drivers):")
    click.echo(f"  Pickup:   {result_pickup[0]} ({result_pickup[1]}, {result_pickup[2]})")
    click.echo(f"  Drop-off: {result_dropoff[0]} ({result_dropoff[1]}, {result_dropoff[2]})")


def register_cli(app: Flask) -> None:
    @app.cli.command("seed-interests")
    def seed_interests_command():
        """Add the default interests (safe to run more than once)."""
        added = seed_interests()
        click.echo(f"Added {added} interest(s); {len(DEFAULT_INTERESTS) - added} already existed.")

    @app.cli.command("seed-demo")
    @click.option("--password", default=None, help="Password for every demo account (default: the fixed demo value).")
    def seed_demo_command(password):
        """Replace the demo data (users @demo.wnesny.test, their rides and everything around them)."""
        _refuse_in_production()
        from app.services import demo_seed
        result = demo_seed.seed_demo(password or demo_seed.DEMO_PASSWORD)
        c = result.counts
        click.echo("Demo data created (any old demo data was removed first):")
        click.echo(f"  {c['users']} users, {c['scheduled_open']} open scheduled rides, {c['completed']} completed, "
                   f"{c['cancelled']} cancelled, {c['instant_open']} drivers online for Ride now")
        click.echo(f"  {c['pending']} pending, {c['accepted']} accepted and {c['rejected']} rejected requests, "
                   f"{c['messages']} messages, {c['reviews']} reviews, {c['unread_notifications']} unread notifications")
        click.echo(f"  {c['payments_paid']} paid demo-card payment, {c['payments_pending']} pending cash payment "
                   "(simulated: no real money)")
        click.echo("")
        click.echo("Accounts (all use the same password):")
        for email, name, role in result.accounts:
            click.echo(f"  {email:<34} {name:<17} {role}")
        click.echo(f"Password: {result.password}")
        click.echo("This password is for local demos only. Never use it for a real account.")
        click.echo("")
        _print_try_trip(result.try_pickup, result.try_dropoff)
        click.echo("")
        click.echo("Try this:")
        click.echo("  1. Log in as mariam@demo.wnesny.test and open Find a ride: without map points rides are listed with no %.")
        click.echo("  2. Choose a pickup in Sheikh Zayed and a drop-off in Downtown on the map: only rides that fit are shown,")
        click.echo("     best match first (the opposite-direction ride is hidden).")
        click.echo("  3. Open Chats: Mariam and Karim already have a conversation.")
        click.echo("  4. In another browser, log in as karim@demo.wnesny.test: Incoming requests and History have content.")
        click.echo("  5. Run `flask refresh-demo`, then as Mariam open Ride now with the trip above: a driver is offered.")

    @app.cli.command("refresh-demo")
    def refresh_demo_command():
        """Make the demo instant drivers' locations fresh again (run it just before a presentation)."""
        _refuse_in_production()
        from app.services import demo_seed
        try:
            rides = demo_seed.refresh_demo()
        except demo_seed.NoDemoData as error:
            raise click.ClickException(str(error)) from None
        for ride in rides:
            click.echo(f"  {ride.driver.name} is online at {ride.origin}, going to {ride.destination}.")
        _print_try_trip(demo_seed.TRY_PICKUP, demo_seed.TRY_DROPOFF)
        seconds = current_app.config["INSTANT_LOCATION_FRESH_S"]
        click.echo(f"Locations stay fresh for {seconds} seconds; run this again if the drivers appear offline.")

    @app.cli.command("clear-demo")
    def clear_demo_command():
        """Remove every demo user and everything that belongs to the demo. Touches nothing else."""
        _refuse_in_production()
        from app.services import demo_seed
        counts = demo_seed.clear_demo()
        if not counts["users"]:
            click.echo("There was no demo data to remove.")
            return
        click.echo("Removed: " + ", ".join(f"{n} {name}" for name, n in counts.items()))

    @app.cli.command("load-zones")
    @click.option("--routes", "routes_path", default=None, help="Route matrix JSON (default: the stored OSRM matrix).")
    def load_zones_command(routes_path):
        """Load the Cairo/Giza zones and stored road routes (the zone graph). Replaces the zone tables only."""
        from app.services import zone_service
        kwargs = {"routes_path": routes_path} if routes_path else {}
        counts = zone_service.load_zones(**kwargs)
        click.echo(f"Loaded {counts['zones']} zones, {counts['routes']} routes, {counts['graph_edges']} graph edges.")

    @app.cli.command("make-admin")
    @click.argument("email")
    @click.option("--revoke", is_flag=True, help="Remove admin rights instead.")
    def make_admin_command(email, revoke):
        """Give (or with --revoke remove) admin rights for the report dashboard. There is no web form for this."""
        from app.exceptions import BusinessRuleError
        from app.services import admin_service
        try:
            user = admin_service.set_admin(email, not revoke)
        except BusinessRuleError as error:
            raise click.ClickException(error.message) from None
        click.echo(f"{user.email} is {'now' if user.is_admin else 'no longer'} an admin.")
