"""Pre-booking quotes: a form action on the ride page and a JSON endpoint. Rules and prices in fare_service."""

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import FareQuote
from app.services import fare_service

bp = Blueprint("quotes", __name__)
POINT_FIELDS = ("pickup_text", "pickup_lat", "pickup_lng", "dropoff_text", "dropoff_lat", "dropoff_lng")
RATE_MESSAGE = "Too many price checks. Please wait a few minutes and try again."


def _over_quote_limit() -> bool:
    """Count this quote attempt for the current user; True when the user is over the limit."""
    if not current_app.config["QUOTE_RATE_LIMIT_ENABLED"]:
        return False
    limiter, key = current_app.extensions["quote_limiter"], f"user:{current_user.id}"
    if limiter.is_limited(key):
        return True
    limiter.hit(key)
    return False


@bp.route("/rides/<int:ride_id>/quote", methods=["POST"])
@login_required
def ride_quote(ride_id: int):
    if _over_quote_limit():
        flash(RATE_MESSAGE, "error")
        return redirect(url_for("rides.detail", ride_id=ride_id) + "#join")
    try:
        fare_service.create_quote(current_user, ride_id, *(request.form.get(f) for f in POINT_FIELDS))
    except BusinessRuleError as error:
        flash(error.message, "error")
        if error.message == fare_service.QUOTE_ROUTE_UNAVAILABLE:
            return redirect(url_for("rides.detail", ride_id=ride_id, price="unavailable") + "#join")
    return redirect(url_for("rides.detail", ride_id=ride_id) + "#join")


@bp.route("/api/quotes", methods=["POST"])
@login_required
def create():
    if _over_quote_limit():
        return jsonify({"error": RATE_MESSAGE}), 429
    data = request.get_json(silent=True) or request.form
    try:
        quote = fare_service.create_quote(current_user, data.get("ride_id"), *(data.get(f) for f in POINT_FIELDS),
                                          mode=data.get("mode"))
    except BusinessRuleError as error:
        return jsonify({"error": error.message}), 400
    return jsonify({"quote": fare_service.quote_json(quote, current_user)}), 201


@bp.route("/api/quotes/<int:quote_id>")
@login_required
def show(quote_id: int):
    view = fare_service.quote_json(db.session.get(FareQuote, quote_id), current_user)
    if view is None:
        abort(404)  # missing, or someone else's quote
    return jsonify({"quote": view})
