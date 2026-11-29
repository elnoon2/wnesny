"""Live driver tracking for scheduled rides (JSON). Instant rides use /api/instant/* and include the same "tracking"
view in their status. Rules in tracking_service: only the ride's driver may send a position, only the accepted
passenger may read it (anyone else: 404, so the endpoint does not reveal that a booking exists)."""

from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import tracking_service

bp = Blueprint("tracking", __name__, url_prefix="/api/rides")


@bp.route("/<int:ride_id>/location", methods=["POST"])
@login_required
def location(ride_id: int):
    if current_app.config["INSTANT_RATE_LIMIT_ENABLED"]:
        limiter = current_app.extensions["instant_location_limiter"]
        key = f"user:{current_user.id}"
        if limiter.is_limited(key):
            return jsonify(error="You are sending your location too often. Please wait a moment."), 429
        limiter.hit(key)
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    try:
        ride = tracking_service.update_ride_location(current_user, ride_id, data.get("lat"), data.get("lng"),
                                                     data.get("heading"), data.get("speed"))
    except BusinessRuleError as error:
        return jsonify(error=error.message), 400
    return jsonify(ok=True, updated_at=ride.location_updated_at.isoformat(), heading=ride.current_heading)


@bp.route("/<int:ride_id>/tracking")
@login_required
def tracking(ride_id: int):
    try:
        return jsonify(tracking=tracking_service.tracking_for_ride(ride_id, current_user))
    except BusinessRuleError:
        return jsonify(error="Not found."), 404
