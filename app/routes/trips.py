"""Trip stages after acceptance (driver on the way, arrived, started with the pickup PIN, completed). Rules in
trip_service and ride_service.

Every action answers the ride page's forms with a redirect, and the live screens (Drive now, Ride now, the ride page's
auto-update) with JSON when they ask for it: {"message", "trip"} on success, {"error"} with 400 on a broken rule.
"""

from flask import Blueprint, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import ride_service, trip_service

bp = Blueprint("trips", __name__, url_prefix="/rides/<int:ride_id>/trip")


def _wants_json() -> bool:
    return request.is_json or request.accept_mimetypes.best == "application/json"


def _trip_json(ride_id: int) -> dict | None:
    """The viewer's trip, or None (also when the ride does not exist, so an error answer never fails itself)."""
    try:
        return trip_service.trip_panel(ride_service.get_ride(ride_id), current_user)
    except BusinessRuleError:
        return None


def _run(ride_id: int, action, success: str):
    try:
        action()
    except BusinessRuleError as error:
        if _wants_json():
            return jsonify(error=error.message, trip=_trip_json(ride_id)), 400
        flash(error.message, "error")
    else:
        if _wants_json():
            return jsonify(message=success, trip=_trip_json(ride_id))
        flash(success, "success")
    return redirect(url_for("rides.detail", ride_id=ride_id) + "#trip")


@bp.route("", methods=["GET"])
@login_required
def state(ride_id: int):
    """The trip as the viewer sees it (driver or accepted passenger only), for the live screens. null for others."""
    try:
        ride = ride_service.get_ride(ride_id)
    except BusinessRuleError as error:
        return jsonify(error=error.message), 404
    return jsonify(trip=trip_service.trip_panel(ride, current_user))


@bp.route("/en-route", methods=["POST"])
@login_required
def en_route(ride_id: int):
    return _run(ride_id, lambda: trip_service.mark_en_route(ride_id, current_user),
                "The passenger knows you are on the way.")


@bp.route("/arrived", methods=["POST"])
@login_required
def arrived(ride_id: int):
    return _run(ride_id, lambda: trip_service.mark_arrived(ride_id, current_user),
                "The passenger knows you have arrived. Ask them for their PIN.")


@bp.route("/start", methods=["POST"])
@login_required
def start(ride_id: int):
    data = request.get_json(silent=True) if request.is_json else request.form
    pin = data.get("pin") if hasattr(data, "get") else None     # a JSON body that is not an object: no PIN
    return _run(ride_id, lambda: trip_service.start_trip(ride_id, current_user, pin),
                "PIN confirmed. The ride has started.")


@bp.route("/complete", methods=["POST"])
@login_required
def complete(ride_id: int):
    """The same rule as rides.complete (needs the "started" stage), for the live screens."""
    return _run(ride_id, lambda: ride_service.complete_ride(ride_id, current_user),
                "The ride is complete. You have arrived.")


@bp.route("/new-pin", methods=["POST"])
@login_required
def new_pin(ride_id: int):
    return _run(ride_id, lambda: trip_service.reset_pin(ride_id, current_user), "Your new pickup PIN is ready.")
