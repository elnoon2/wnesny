"""Register, login and logout."""

from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.exceptions import BusinessRuleError
from app.services import auth_service
from app.services.gender_service import GENDER_LABELS
from app.services.validation import CONVERSATION_PREFERENCE_LABELS

bp = Blueprint("auth", __name__)


def is_safe_next_url(target: str | None) -> bool:
    """Only same-site relative paths like /profile; never //host, \\host or absolute URLs."""
    if not target or not target.startswith("/") or target.startswith(("//", "/\\")):
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))

    if request.method == "POST":
        try:
            user = auth_service.register_user(
                name=request.form.get("name", ""),
                email=request.form.get("email", ""),
                password=request.form.get("password", ""),
                conversation_preference=request.form.get("conversation_preference", ""),
                accepted_terms=request.form.get("accept_terms") == "yes",
                gender=request.form.get("gender", ""),
            )
        except BusinessRuleError as error:
            flash(error.message, "error")
            return render_template(
                "auth/register.html", form=request.form, preferences=CONVERSATION_PREFERENCE_LABELS,
                genders=GENDER_LABELS,
            ), 400
        session.permanent = True
        login_user(user)
        flash("Your account has been created. A few optional questions can suggest interests for you.", "success")
        # The optional interest questionnaire comes first; it can be skipped.
        return redirect(url_for("onboarding.questionnaire"))

    return render_template("auth/register.html", form={}, preferences=CONVERSATION_PREFERENCE_LABELS,
                           genders=GENDER_LABELS)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))

    next_url = request.values.get("next")
    if request.method == "POST":
        guard = current_app.extensions["login_guard"] if current_app.config["LOGIN_RATE_LIMIT_ENABLED"] else None
        ip = request.remote_addr or "unknown"  # never X-Forwarded-For: clients can set it to anything
        email = auth_service.normalize_email(request.form.get("email", ""))
        if guard is not None and guard.is_blocked(ip, email):
            minutes = round(current_app.config["LOGIN_WINDOW_SECONDS"] / 60)
            return render_template(
                "errors/error.html", code=429,
                description=f"Too many failed login attempts. Please wait about {minutes} minutes and try again.",
            ), 429
        try:
            user = auth_service.authenticate(request.form.get("email", ""), request.form.get("password", ""))
        except BusinessRuleError as error:
            if guard is not None:
                guard.record_failure(ip, email)
            flash(error.message, "error")
            return render_template("auth/login.html", form=request.form, next_url=next_url), 401
        if guard is not None:
            guard.record_success(email)
        session.permanent = True
        login_user(user)
        flash(f"Welcome back, {user.name}!", "success")
        return redirect(next_url if is_safe_next_url(next_url) else url_for("dashboard.index"))

    return render_template("auth/login.html", form={}, next_url=next_url)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.home"))
