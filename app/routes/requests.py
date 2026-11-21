"""Send, review and cancel ride requests."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.routes.auth import is_safe_next_url
from app.services import profile_service, request_service, review_service
from app.services.validation import CONVERSATION_PREFERENCE_LABELS, EDUCATION_LEVEL_LABELS

bp = Blueprint("requests", __name__)


def _redirect_back(default_endpoint: str, **values):
    next_url = request.form.get("next")
    return redirect(next_url if is_safe_next_url(next_url) else url_for(default_endpoint, **values))


def _run(action, *args, success: str, default_endpoint: str, **values):
    try:
        action(*args)
    except BusinessRuleError as error:
        flash(error.message, "error")
    else:
        flash(success, "success")
    return _redirect_back(default_endpoint, **values)


@bp.route("/rides/<int:ride_id>/request", methods=["POST"])
@login_required
def send(ride_id: int):
    form = request.form
    points = [form.get(name) for name in (
        "pickup_text", "pickup_lat", "pickup_lng", "dropoff_text", "dropoff_lat", "dropoff_lng")]
    return _run(request_service.create_request, ride_id, current_user, *points,
                success="Your request has been sent to the driver.",
                default_endpoint="rides.detail", ride_id=ride_id)


@bp.route("/requests/incoming")
@login_required
def incoming():
    groups: dict[int, dict] = {}  # ride id -> {"ride": ride, "requests": [...]}, in service order
    for ride_request in request_service.list_incoming_requests(current_user):
        groups.setdefault(ride_request.ride_id, {"ride": ride_request.ride, "requests": []})["requests"].append(ride_request)
    all_requests = [r for group in groups.values() for r in group["requests"]]
    show_education = {r.id: profile_service.can_view_education(r.passenger, current_user) for r in all_requests}
    ratings = {r.passenger_id: review_service.get_rating_summary(r.passenger) for r in all_requests}
    # Private pickup/drop-off: the page is driver-only, and private_points() checks the viewer again.
    points = {r.id: request_service.private_points(r, current_user) for r in all_requests}
    maps = {r.id: request_service.request_map_data(r, current_user) for r in all_requests}
    return render_template(
        "requests/incoming.html",
        groups=list(groups.values()),
        show_education=show_education,
        ratings=ratings,
        points=points,
        maps=maps,
        preferences=CONVERSATION_PREFERENCE_LABELS,
        education_levels=EDUCATION_LEVEL_LABELS,
    )


@bp.route("/requests/<int:request_id>/accept", methods=["POST"])
@login_required
def accept(request_id: int):
    return _run(request_service.accept_request, request_id, current_user,
                success="Request accepted. Any other pending requests for this ride were declined.",
                default_endpoint="requests.incoming")


@bp.route("/requests/<int:request_id>/reject", methods=["POST"])
@login_required
def reject(request_id: int):
    return _run(request_service.reject_request, request_id, current_user,
                success="Request declined.", default_endpoint="requests.incoming")


@bp.route("/requests/mine")
@login_required
def mine():
    my_requests = request_service.list_my_requests(current_user)
    cancellable = {r.id for r in my_requests if request_service.can_cancel(r, current_user)}
    points = {r.id: request_service.private_points(r, current_user) for r in my_requests}
    maps = {r.id: request_service.request_map_data(r, current_user) for r in my_requests}
    return render_template("requests/mine.html", requests=my_requests, cancellable=cancellable,
                           points=points, maps=maps)


@bp.route("/requests/<int:request_id>/cancel", methods=["POST"])
@login_required
def cancel(request_id: int):
    return _run(request_service.cancel_request, request_id, current_user,
                success="Your request has been cancelled.", default_endpoint="requests.mine")
