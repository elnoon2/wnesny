"""Trip stages after acceptance (driver on the way, arrived, started with the pickup PIN). Rules in trip_service."""

from flask import Blueprint, flash, redirect, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import trip_service

bp = Blueprint("trips", __name__, url_prefix="/rides/<int:ride_id>/trip")


def _run(ride_id: int, action, success: str):
    try:
        action()
    except BusinessRuleError as error:
        flash(error.message, "error")
    else:
        flash(success, "success")
    return redirect(url_for("rides.detail", ride_id=ride_id) + "#trip")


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
    return _run(ride_id, lambda: trip_service.start_trip(ride_id, current_user, request.form.get("pin")),
                "PIN confirmed. The ride has started.")


@bp.route("/new-pin", methods=["POST"])
@login_required
def new_pin(ride_id: int):
    return _run(ride_id, lambda: trip_service.reset_pin(ride_id, current_user), "Your new pickup PIN is ready.")
