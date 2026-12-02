"""Offer, browse, view, cancel and complete rides."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.models.base import local_now
from app.services import (ai_matching, fare_service, payment_service, people_service, profile_service,
                          request_service, review_service, ride_service, tracking_service, trip_service)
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
    best_value, needs_points = None, False
    try:
        if current_user.is_authenticated:
            query = ride_service.parse_match_query(request.args)
            results, best_value = ride_service.find_matching_rides_with_value(current_user, query)
            needs_points = not query.has_points()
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
        best_value=best_value,
        needs_points=needs_points,
        needs_points_message=ai_matching.NEEDS_POINTS_MESSAGE,
        point_args={k: v for k, v in filters.items() if k.endswith(("_lat", "_lng", "_label")) or k in ("date", "time")
                    if v},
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
                conversation_style=request.form.get("conversation_style"),
                preferred_field=request.form.get("preferred_field"),
                preferred_interest_ids=request.form.getlist("preferred_interest_ids"),
            )
        except BusinessRuleError as error:
            flash(error.message, "error")
            return render_template("rides/new.html", form=request.form, min_departure=min_departure,
                                   interests=_all_interests(), preferences=CONVERSATION_PREFERENCE_LABELS,
                                   selected=set(request.form.getlist("preferred_interest_ids"))), 400
        flash("Your ride has been published.", "success")
        return redirect(url_for("rides.detail", ride_id=ride.id))
    return render_template("rides/new.html", form={}, min_departure=min_departure, interests=_all_interests(),
                           preferences=CONVERSATION_PREFERENCE_LABELS, selected=set())


def _all_interests():
    from sqlalchemy import select

    from app.extensions import db
    from app.models import Interest
    return list(db.session.scalars(select(Interest).where(Interest.is_custom.is_(False)).order_by(Interest.name)))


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
    """The same AI matching as Find a ride, for a logged-in passenger looking at an open scheduled ride. The points
    and the wanted time come from the search (they are carried in the link); without points the page says how to get
    a match instead of showing a number."""
    if viewer is None or viewer.id == ride.driver_id or ride.status != "open" or ride.mode != "scheduled":
        return None
    try:
        query = ride_service.parse_match_query(request.args)
    except BusinessRuleError:
        query = ai_matching.SearchQuery()
    return ai_matching.match_for(ride, viewer, query.pickup, query.dropoff, query.wanted_time, local_now())


@bp.route("/<int:ride_id>")
def detail(ride_id: int):
    try:
        ride = ride_service.get_ride(ride_id)
        viewer = current_user if current_user.is_authenticated else None
        if not ride_service.can_view_ride(ride, viewer):
            raise BusinessRuleError("Ride not found.")  # same answer as a missing ride: no ID probing
    except BusinessRuleError as error:
        flash(error.message, "error")
        return redirect(url_for("rides.browse"))
    return render_detail(ride, viewer)


def render_detail(ride, viewer, pay_form_values=None, pay_error=None, status=200):
    """The ride page. The pay route reuses it to show a payment error next to the form (status 400)."""
    summary = request_service.ride_request_summary(ride, viewer)
    is_driver = viewer is not None and viewer.id == ride.driver_id
    box_request = ride_service.accepted_request(ride) if is_driver else summary.my_request
    return render_template(
        "rides/detail.html",
        ride=ride,
        is_driver=is_driver,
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
        # Simulated payments: the request's passenger and the ride's driver only (payment_service.payment_box).
        payment_box=payment_service.payment_box(box_request, viewer),
        pay_form_values=pay_form_values,
        pay_error=pay_error,
        trip=trip_service.trip_panel(ride, viewer),
        quote=fare_service.quote_view(fare_service.latest_active_quote(viewer, ride), viewer)
        if summary.can_request else None,
        can_price_ride=fare_service.can_price(ride),
        price_problem=request.args.get("price") == "unavailable",
        unavailable_message=fare_service.QUOTE_ROUTE_UNAVAILABLE,
        no_route_message=fare_service.QUOTE_NO_ROUTE,
        live_tracking=_live_tracking(ride, viewer, is_driver, summary),
    ), status


def _live_tracking(ride, viewer, is_driver, summary) -> dict | None:
    """What the ride page needs for live tracking: the accepted passenger polls the driver's position; the driver
    shares it (from acceptance until the passenger is in the car). None for everyone else."""
    if viewer is None or ride.status != "open" or not summary.is_full or ride.trip_stage not in tracking_service.TRACKED_STAGES:
        return None
    if is_driver:
        return {"role": "driver", "locationUrl": url_for("tracking.location", ride_id=ride.id)}
    if summary.chat_request is not None and summary.chat_request.passenger_id == viewer.id:
        return {"role": "passenger", "trackingUrl": url_for("tracking.tracking", ride_id=ride.id)}
    return None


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
