"""Public information pages: terms, privacy and safety tips (drafts)."""

from flask import Blueprint, current_app, render_template

bp = Blueprint("pages", __name__)


@bp.route("/terms")
def terms():
    return render_template("pages/terms.html")


@bp.route("/privacy")
def privacy():
    return render_template("pages/privacy.html", contact_email=current_app.config["CONTACT_EMAIL"])


@bp.route("/safety")
def safety():
    return render_template("pages/safety.html")
