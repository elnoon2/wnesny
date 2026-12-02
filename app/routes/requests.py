"""Send, review and cancel ride requests."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.routes.auth import is_safe_next_url
from app.services import fare_service, payment_service, people_service, request_service, review_service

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
    """Never sends a request whose price the passenger has not seen (request_service.send_request)."""
    back = url_for("rides.detail", ride_id=ride_id) + "#join"
    try:
        outcome, item, why = request_service.send_request(ride_id, current_user, request.form)
    except BusinessRuleError as error:
        flash(error.message, "error")
        if error.message == fare_service.QUOTE_ROUTE_UNAVAILABLE:   # the page then offers Retry and "without a price"
            return redirect(url_for("rides.detail", ride_id=ride_id, price="unavailable") + "#join")
        return redirect(back)
    if outcome == "priced":
        flash((why + " " if why else "") + f"Your {fare_service.PRICE_KIND[item.ride_mode].lower()} is "
              f"{fare_service.egp_label(item.total_piasters)}. Check it, then confirm your request.", "info")
        return redirect(back)
    if item.price_status == "quoted":
        flash(f"Your request has been sent with the {fare_service.PRICE_KIND[fare_service.mode_for_ride(item.ride)].lower()} "
              f"of {fare_service.egp_label(item.confirmed_amount_piasters)}.", "success")
    else:
        flash("Your request has been sent to the driver.", "success")
    return redirect(url_for("rides.detail", ride_id=ride_id))


@bp.route("/requests/incoming")
@login_required
def incoming():
    groups: dict[int, dict] = {}  # ride id -> {"ride": ride, "requests": [...]}, in service order
    for ride_request in request_service.list_incoming_requests(current_user):
        groups.setdefault(ride_request.ride_id, {"ride": ride_request.ride, "requests": []})["requests"].append(ride_request)
    all_requests = [r for group in groups.values() for r in group["requests"]]
    # Person cards: rating, shared interests first, short bio, education only where allowed (fixed query count).
    people = people_service.person_cards(current_user, (r.passenger for r in all_requests))
    # Private pickup/drop-off: the page is driver-only, and private_points() checks the viewer again.
    points = {r.id: request_service.private_points(r, current_user) for r in all_requests}
    maps = {r.id: request_service.request_map_data(r, current_user) for r in all_requests}
    return render_template(
        "requests/incoming.html",
        prices={r.id: fare_service.price_view(r) for r in all_requests},   # shown BEFORE Accept
        groups=list(groups.values()),
        people=people,
        payments=payment_service.payments_by_request(r.id for r in all_requests),  # one query
        points=points,
        maps=maps,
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
    return render_template(
        "requests/mine.html", requests=my_requests, cancellable=cancellable, points=points, maps=maps,
        ratings=review_service.get_rating_summaries(r.ride.driver_id for r in my_requests),  # one query
        to_rate={ride.id for ride in review_service.list_pending_reviews(current_user)},  # the existing rule
        payments=payment_service.payments_by_request(r.id for r in my_requests),  # one query
    )


@bp.route("/requests/<int:request_id>/cancel", methods=["POST"])
@login_required
def cancel(request_id: int):
    return _run(request_service.cancel_request, request_id, current_user,
                success="Your request has been cancelled.", default_endpoint="requests.mine")
