"""JSON API for the instant "Ride now" mode. Thin: every rule lives in instant_service / request_service.

Login required. POSTs need the CSRF token in the X-CSRFToken header (checked globally, like the chat).
Errors: {"error": "..."} with 400 (rule broken), 404 (not your request) or 429 (rate limited).
"""

from functools import wraps

from flask import Blueprint, current_app, jsonify, make_response, request
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import instant_service, request_service
from app.services.instant_service import InstantRequestNotFound

bp = Blueprint("instant", __name__, url_prefix="/api/instant")


def json_api(fn):
    """Turn service errors into JSON responses."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except InstantRequestNotFound as error:
            return jsonify(error=error.message), 404
        except BusinessRuleError as error:
            return jsonify(error=error.message), 400

    return wrapper


def rate_limited(limiter_name: str, message: str, count_refused: bool = True):
    """Per-user sliding-window limit (in memory, per process).

    With count_refused=False only calls that succeed (2xx) use up the limit: an attempt the app refuses (no driver
    near, a place outside the covered area) does not count, so a passenger is never locked out by refusals alone.
    """

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_app.config["INSTANT_RATE_LIMIT_ENABLED"]:
                return fn(*args, **kwargs)
            limiter = current_app.extensions[limiter_name]
            key = f"user:{current_user.id}"
            if limiter.is_limited(key):
                return jsonify(error=message), 429
            if count_refused:
                limiter.hit(key)
                return fn(*args, **kwargs)
            response = make_response(fn(*args, **kwargs))
            if response.status_code < 400:
                limiter.hit(key)
            return response

        return wrapper

    return decorator


def body() -> dict:
    return request.get_json(silent=True) or request.form.to_dict() or {}


# ---- Driver ----------------------------------------------------------------------------------------


@bp.route("/online", methods=["POST"])
@login_required
@json_api
def online():
    data = body()
    ride = instant_service.go_online(current_user, data.get("dest_text"), data.get("dest_lat"), data.get("dest_lng"),
                                     data.get("current_lat"), data.get("current_lng"), data.get("origin_text"))
    return jsonify(ride_id=ride.id, mode=ride.mode, origin=ride.origin, destination=ride.destination,
                   has_route=ride.route_geometry is not None), 201


@bp.route("/location", methods=["POST"])
@login_required
@rate_limited("instant_location_limiter", "You are sending your location too often. Please wait a moment.")
@json_api
def location():
    data = body()
    ride = instant_service.update_location(current_user, data.get("lat"), data.get("lng"), data.get("heading"),
                                           data.get("speed"))
    return jsonify(ok=True, updated_at=ride.location_updated_at.isoformat())


@bp.route("/offline", methods=["POST"])
@login_required
@json_api
def offline():
    ride = instant_service.go_offline(current_user)
    return jsonify(ok=True, ride_id=ride.id, status=ride.status)


@bp.route("/driver/state")
@login_required
@json_api
def driver_state():
    """The current user's open instant ride and accepted passenger (or nulls). No parameters."""
    return jsonify(instant_service.driver_state(current_user))


@bp.route("/incoming")
@login_required
@json_api
def incoming():
    return jsonify(requests=instant_service.list_incoming_instant(current_user))


@bp.route("/requests/<int:request_id>/accept", methods=["POST"])
@login_required
@json_api
def accept(request_id: int):
    accepted = request_service.accept_request(request_id, current_user)
    return jsonify(request_id=accepted.id, status=accepted.status)


@bp.route("/requests/<int:request_id>/reject", methods=["POST"])
@login_required
@json_api
def reject(request_id: int):
    rejected = request_service.reject_request(request_id, current_user)
    return jsonify(request_id=rejected.id, status=rejected.status)


# ---- Passenger -------------------------------------------------------------------------------------


@bp.route("/request", methods=["POST"])
@login_required
@rate_limited("instant_request_limiter", "Too many Ride now requests. Please try again later.", count_refused=False)
@json_api
def request_now():
    data = body()
    created = instant_service.request_now(current_user, data.get("pickup_text"), data.get("pickup_lat"),
                                          data.get("pickup_lng"), data.get("dropoff_text"), data.get("dropoff_lat"),
                                          data.get("dropoff_lng"), quote_id=data.get("quote_id"),
                                          unpriced=bool(data.get("without_price")))
    return jsonify(instant_service.get_instant_status(created.id, current_user)), 201


@bp.route("/passenger/state")
@login_required
@json_api
def passenger_state():
    """The current user's current "Ride now" (or null). No parameters. May advance the dispatch."""
    return jsonify(request=instant_service.passenger_state(current_user))


@bp.route("/requests/<int:request_id>/status")
@login_required
@json_api
def status(request_id: int):
    return jsonify(instant_service.get_instant_status(request_id, current_user))


@bp.route("/requests/<int:request_id>/cancel", methods=["POST"])
@login_required
@json_api
def cancel(request_id: int):
    cancelled = instant_service.cancel_instant(request_id, current_user)
    return jsonify(request_id=cancelled.id, status=cancelled.status)
