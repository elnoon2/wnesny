"""Offer, browse, view, cancel and complete rides."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.models.base import local_now
from app.services import (matching_service, people_service, profile_service, request_service, review_service,
                          ride_service)
from app.services.validation import (
    CONVERSATION_PREFERENCE_LABELS,
    EDUCATION_LEVEL_LABELS,
)

bp = Blueprint("rides", __name__, url_prefix="/rides")


SEARCH_FIELDS = ("origin", "destination", "date", "time",
                 "pickup_lat", "pickup_lng", "dropoff_lat", "dropoff_lng", "pickup_label", "dropoff_label")


@bp.route("")
def browse():
    filters = {key: request.args.get(key, "").strip() for key in SEARCH_FIELDS}
    try:
        if current_user.is_authenticated:
            query = ride_service.parse_match_query(request.args)
            results = ride_service.find_matching_rides(current_user, query)
        else:  # visitors: the plain search, exactly as before, with no scores
            rides = ride_service.search_rides(origin=filters["origin"], destination=filters["destination"],
                                              date=filters["date"])
            results = [{"ride": ride, "score": None, "reasons": []} for ride in rides]
    except BusinessRuleError as error:
        flash(error.message, "error")
        results = []
    return render_template(
        "rides/list.html",
        results=results,
        filters=filters,
        has_interests=bool(current_user.is_authenticated and current_user.interests),
        ratings=review_service.get_rating_summaries(r["ride"].driver_id for r in results),
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    min_departure = local_now().strftime("%Y-%m-%dT%H:%M")
    if request.method == "POST":
        try:
            ride = ride_service.create_ride(
                driver=current_user,
                origin=request.form.get("origin", ""),
                destination=request.form.get("destination", ""),
                departure_time=request.form.get("departure_time", ""),
                notes=request.form.get("notes", ""),
                origin_lat=request.form.get("origin_lat"),
                origin_lng=request.form.get("origin_lng"),
                dest_lat=request.form.get("destination_lat"),
                dest_lng=request.form.get("destination_lng"),
            )
        except BusinessRuleError as error:
            flash(error.message, "error")
            return render_template("rides/new.html", form=request.form, min_departure=min_departure), 400
        flash("Your ride has been published.", "success")
        return redirect(url_for("rides.detail", ride_id=ride.id))
    return render_template("rides/new.html", form={}, min_departure=min_departure)


@bp.route("/mine")
@login_required
def mine():
    rides = ride_service.list_driver_rides(current_user)
    return render_template(
        "rides/mine.html",
        rides=rides,
        pending_counts=request_service.pending_counts_by_ride(current_user),  # one query
        # Instant rides that are open with a fresh driver position (the same rule as Drive now).
        online_ids={r.id for r in rides if r.mode == "instant" and r.status == "open"
                    and ride_service.is_location_fresh(r)},
    )


def _match_for(ride, viewer):
    """Same scoring as Find a ride, for a logged-in passenger looking at an open ride (no search criteria)."""
    if viewer is None or viewer.id == ride.driver_id or ride.status != "open":
        return None
    results = matching_service.rank_rides(viewer, [ride], matching_service.MatchQuery())
    return results[0] if results else None


@bp.route("/<int:ride_id>")
def detail(ride_id: int):
    try:
        ride = ride_service.get_ride(ride_id)
    except BusinessRuleError as error:
        flash(error.message, "error")
        return redirect(url_for("rides.browse"))
    viewer = current_user if current_user.is_authenticated else None
    summary = request_service.ride_request_summary(ride, viewer)
    return render_template(
        "rides/detail.html",
        ride=ride,
        is_driver=viewer is not None and viewer.id == ride.driver_id,
        requests=summary,
        can_cancel_my_request=summary.my_request is not None and request_service.can_cancel(summary.my_request, viewer),
        show_education=profile_service.can_view_education(ride.driver, viewer),
        review=review_service.get_review_context(ride.id, viewer),
        driver_rating=review_service.get_rating_summary(ride.driver),
        ride_map=ride_service.map_data(ride),
        match=_match_for(ride, viewer),
        my_points=request_service.private_points(summary.my_request, viewer) if summary.my_request else None,
        driver_vehicle=people_service.vehicle_for_ride_page(ride, viewer),  # accepted passenger only
        preferences=CONVERSATION_PREFERENCE_LABELS,
        education_levels=EDUCATION_LEVEL_LABELS,
    )


def _driver_action(ride_id: int, action, success_message: str):
    try:
        action(ride_id, current_user)
    except BusinessRuleError as error:
        flash(error.message, "error")
    else:
        flash(success_message, "success")
    return redirect(url_for("rides.detail", ride_id=ride_id))


@bp.route("/<int:ride_id>/cancel", methods=["POST"])
@login_required
def cancel(ride_id: int):
    return _driver_action(ride_id, ride_service.cancel_ride, "The ride has been cancelled.")


@bp.route("/<int:ride_id>/complete", methods=["POST"])
@login_required
def complete(ride_id: int):
    return _driver_action(ride_id, ride_service.complete_ride, "The ride has been marked as completed.")
