"""Instant "Ride now" mode. See docs/development-guide.md, "Instant mode".

It reuses everything that exists: an instant ride is a normal Ride with mode "instant" (going offline =
cancelling it), and a "Ride now" is a normal RideRequest with is_instant=True and a short offer expiry.
Requests, accept/reject, chat, reviews, matching, blocking and notifications all go through their usual services.
"""

from datetime import timedelta

from flask import current_app
from sqlalchemy import and_, exists, or_, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now
from app.services import (ai_matching, fare_service, gender_service, geo_service, links, payment_service,
                          people_service, request_service, ride_service, safety_service, tracking_service, trip_service,
                          validation)

NOT_ONLINE_MESSAGE = "You are not online."
NO_DRIVERS_MESSAGE = "No drivers are available near you right now."
CURRENT_LOCATION_TEXT = "Current location"


class InstantRequestNotFound(BusinessRuleError):
    """The request does not exist or belongs to someone else. Routes answer 404."""

    def __init__(self):
        super().__init__("Request not found.")


def _cfg(name):
    return current_app.config[name]


def _seconds_left(expires_at) -> int:
    if expires_at is None:
        return 0
    return max(0, int((expires_at - local_now()).total_seconds()))


def _age_s(timestamp) -> int | None:
    if timestamp is None:
        return None
    return max(0, int((local_now() - timestamp).total_seconds()))


def _points_of(request: RideRequest) -> tuple:
    pickup = (request.pickup_lat, request.pickup_lng) if request.pickup_lat is not None else None
    dropoff = (request.dropoff_lat, request.dropoff_lng) if request.dropoff_lat is not None else None
    return pickup, dropoff


def match_for(request: RideRequest, viewer: str) -> dict:
    """{score, reasons} for this request's passenger and ride, from the AI matching (app/services/ai_matching.py).
    The same numbers for both people; `viewer` is kept for the callers."""
    return ai_matching.score_existing(request, local_now())


def _required_point(text, lat, lng, label: str, default_text: str, missing_message: str):
    text, lat, lng = validation.clean_point((text or "").strip() or default_text, lat, lng, label)
    if lat is None:
        raise BusinessRuleError(missing_message)
    return text, lat, lng


# ---- Driver side ---------------------------------------------------------------------------------


def open_instant_ride(driver: User) -> Ride | None:
    return db.session.scalar(select(Ride).where(
        Ride.driver_id == driver.id, Ride.mode == "instant", Ride.status == "open"
    ).order_by(Ride.id.desc()))


def go_online(driver: User, dest_text, dest_lat, dest_lng, current_lat, current_lng, origin_text=None) -> Ride:
    destination, dest_lat, dest_lng = _required_point(
        dest_text, dest_lat, dest_lng, "Destination", "", "Please choose your destination on the map.")
    if not destination:
        raise BusinessRuleError("Destination is required.")
    origin, current_lat, current_lng = _required_point(
        origin_text, current_lat, current_lng, "Current location", CURRENT_LOCATION_TEXT,
        "Your current location is needed to go online.")
    if origin.casefold() == destination.casefold() or (current_lat, current_lng) == (dest_lat, dest_lng):
        raise BusinessRuleError("Your current location and destination must be different.")
    if open_instant_ride(driver) is not None:
        raise BusinessRuleError("You are already online.")

    route = None  # best effort, before anything is written: a routing failure never blocks going online
    try:
        route = geo_service.get_route(current_lat, current_lng, dest_lat, dest_lng)
    except BusinessRuleError:
        route = None

    now = local_now()
    ride = Ride(driver=driver, mode="instant", status="open", origin=origin, destination=destination,
                origin_lat=current_lat, origin_lng=current_lng, destination_lat=dest_lat, destination_lng=dest_lng,
                departure_time=now, current_lat=current_lat, current_lng=current_lng, location_updated_at=now)
    ride_service.apply_route(ride, route)
    db.session.add(ride)
    db.session.commit()
    return ride


def update_location(driver: User, lat, lng, heading=None, speed=None) -> Ride:
    ride = open_instant_ride(driver)
    if ride is None:
        raise BusinessRuleError(NOT_ONLINE_MESSAGE)
    _, lat, lng = _required_point("position", lat, lng, "Location", "position", "Your location is needed.")
    tracking_service.apply_position(ride, lat, lng, heading, speed)   # also keeps the direction of travel
    db.session.commit()
    return ride


def go_offline(driver: User) -> Ride:
    """Going offline is cancelling the instant ride: pending requests close and an accepted passenger is notified."""
    ride = open_instant_ride(driver)
    if ride is None:
        raise BusinessRuleError(NOT_ONLINE_MESSAGE)
    return ride_service.cancel_ride(ride.id, driver)


def list_incoming_instant(driver: User) -> list[dict]:
    """Pending, unexpired offers on the driver's open instant ride. Points only through private_points()."""
    ride = open_instant_ride(driver)
    if ride is None:
        return []
    requests = db.session.scalars(select(RideRequest).where(
        RideRequest.ride_id == ride.id, RideRequest.is_instant.is_(True), RideRequest.status == "pending",
        RideRequest.offer_expires_at > local_now(),
    ).order_by(RideRequest.offer_expires_at.asc())).all()
    return [{"request_id": r.id, "passenger_name": r.passenger.name, "seconds_left": _seconds_left(r.offer_expires_at),
             "points": request_service.private_points(r, driver),
             "passenger": people_service.person_card(driver, r.passenger),   # never the vehicle: that is the driver's
             "match": match_for(r, "driver"),
             "price": fare_service.price_view(r)} for r in requests]   # the amount the passenger saw, before Accept


# ---- Passenger side ------------------------------------------------------------------------------


def find_candidates(passenger: User, pickup: tuple, dropoff: tuple, exclude_driver_ids=()) -> list[Ride]:
    """Online drivers who could take this trip now, best first (at most INSTANT_MAX_ATTEMPTS).

    Base rules here in SQL (fresh location, not full, not own, not blocked, not requested yet); then the AI matching
    (app/services/ai_matching.rank_instant): every hard constraint, a pickup within 15 model minutes, and the Naive
    Bayes ranking.
    """
    fresh_since = local_now() - timedelta(seconds=_cfg("INSTANT_LOCATION_FRESH_S"))
    rides = db.session.scalars(select(Ride).where(
        Ride.mode == "instant", Ride.status == "open",
        Ride.location_updated_at >= fresh_since,
        Ride.current_lat.is_not(None),
        Ride.driver_id != passenger.id,
        ~exists().where(RideRequest.ride_id == Ride.id, RideRequest.status == "accepted"),          # full
        ~exists().where(RideRequest.ride_id == Ride.id, RideRequest.passenger_id == passenger.id),  # tried
        ~safety_service.blocked_between_clause(passenger.id, Ride.driver_id),
        gender_service.allowed_driver_clause(passenger, Ride.driver_id),
    )).all()
    allowed = [r for r in rides if r.driver_id not in set(exclude_driver_ids)]
    ranked = ai_matching.rank_instant(passenger, allowed, tuple(pickup), tuple(dropoff), local_now())
    return [result["ride"] for result in ranked][: _cfg("INSTANT_MAX_ATTEMPTS")]


def _pickup_minutes(ride: Ride, pickup: tuple) -> float | None:
    """Model minutes from the driver's live position to the pickup, or None when either is outside the supported
    area."""
    plan = ai_matching.plan_for(ai_matching.offer_shape(ride, local_now()), tuple(pickup), tuple(pickup))
    return None if plan is None else plan.ab_min


def no_driver_reason(passenger: User, pickup: tuple) -> str:
    """Why find_candidates returned nobody, in the order its rules apply, so the passenger (and whoever tests the
    app) can tell "nobody is online" from "online but too far" or "going another way". Reveals no driver details."""
    rides = db.session.scalars(select(Ride).where(
        Ride.mode == "instant", Ride.status == "open", Ride.driver_id != passenger.id,
        ~safety_service.blocked_between_clause(passenger.id, Ride.driver_id),
    )).all()
    if not rides:
        return "No driver is online right now. Try again in a few minutes."
    fresh = [r for r in rides if r.current_lat is not None and ride_service.is_location_fresh(r)]
    if not fresh:
        return ("The drivers who are online have not shared their location in the last "
                f"{_cfg('INSTANT_LOCATION_FRESH_S')} seconds, so they can't be matched right now.")
    limit = ai_matching.INSTANT_MAX_PICKUP_MIN
    snap = ai_matching.travel_model().nearest(*pickup)
    if snap.snap_km > ai_matching.c.DEFAULT_MAX_SNAP_KM:
        return (f"Your pickup is {snap.snap_km:.1f} km from the nearest supported point; Wnesny supports pickups within "
                f"{ai_matching.c.DEFAULT_MAX_SNAP_KM:g} km of one.")
    minutes = {r.id: _pickup_minutes(r, pickup) for r in fresh}
    near = [r for r in fresh if minutes[r.id] is not None and minutes[r.id] <= limit]
    if not near:
        return f"No online driver can reach your pickup within {limit} minutes right now."
    near = [r for r in near if gender_service.pair_allowed(r.driver, passenger)]
    if not near:
        if passenger.same_gender_only:
            return "No driver of your gender is online near you right now (you chose same-gender rides only)."
        return "The drivers near you ride only with passengers of the same gender."
    busy_or_asked = {r.ride_id for r in db.session.scalars(select(RideRequest).where(
        RideRequest.ride_id.in_([r.id for r in near]),
        or_(RideRequest.status == "accepted", RideRequest.passenger_id == passenger.id)))}
    if all(r.id in busy_or_asked for r in near):
        return "The drivers near you already have a passenger or were already asked."
    return "The drivers near you are heading another way, or picking you up would take them too far off their route."


def active_instant_request(passenger: User) -> RideRequest | None:
    """The passenger's live "Ride now": a pending offer that has not expired, or an accepted one on an open ride.

    A plain lookup: it never advances the dispatch and never writes (the dashboard uses it)."""
    return _active_instant_request(passenger)


def _active_instant_request(passenger: User) -> RideRequest | None:
    return db.session.scalar(select(RideRequest).join(Ride, RideRequest.ride_id == Ride.id).where(
        RideRequest.passenger_id == passenger.id, RideRequest.is_instant.is_(True),
        or_(and_(RideRequest.status == "pending", RideRequest.offer_expires_at > local_now()),
            and_(RideRequest.status == "accepted", Ride.status == "open")),
    ))


def _offer(passenger: User, ride: Ride, points: dict, cancel_previous: RideRequest | None = None,
           claimed_quote=None, unpriced: bool = False, inherit_price_from: RideRequest | None = None) -> RideRequest:
    """Create the instant offer through the normal request rules (one transaction, notifies the driver).
    The agreed price travels with the search: the first offer carries the claimed quote, later offers the same
    amount (inherit_price_from), so every driver sees the amount the passenger saw."""
    expires_at = local_now() + timedelta(seconds=_cfg("INSTANT_OFFER_TTL_S"))
    return request_service.create_request(
        ride.id, passenger,
        pickup_text=points["pickup_text"], pickup_lat=points["pickup"][0], pickup_lng=points["pickup"][1],
        dropoff_text=points["dropoff_text"], dropoff_lat=points["dropoff"][0], dropoff_lng=points["dropoff"][1],
        offer_expires_at=expires_at, cancel_previous=cancel_previous,
        claimed_quote=claimed_quote, unpriced=unpriced, inherit_price_from=inherit_price_from,
    )


def request_now(passenger: User, pickup_text, pickup_lat, pickup_lng, dropoff_text, dropoff_lat, dropoff_lng,
                quote_id=None, unpriced: bool = False) -> RideRequest:
    """quote_id: the instant-fare quote the passenger saw ("Ride now" page). unpriced: the passenger chose to go on
    without a price because none could be calculated (the amount is then agreed in the chat)."""
    pickup_text, p_lat, p_lng = _required_point(pickup_text, pickup_lat, pickup_lng, "Pickup point", "Pickup point",
                                                "Please choose your pickup point on the map.")
    dropoff_text, d_lat, d_lng = _required_point(dropoff_text, dropoff_lat, dropoff_lng, "Drop-off point",
                                                 "Drop-off point", "Please choose your drop-off point on the map.")
    if _active_instant_request(passenger) is not None:
        raise BusinessRuleError("You already have an active Ride now request.")
    points = {"pickup_text": pickup_text, "pickup": (p_lat, p_lng), "dropoff_text": dropoff_text, "dropoff": (d_lat, d_lng)}
    candidates = find_candidates(passenger, points["pickup"], points["dropoff"])
    if not candidates:
        raise BusinessRuleError(f"{NO_DRIVERS_MESSAGE} {no_driver_reason(passenger, points['pickup'])}")
    # An old search can leave an expired offer pending ("no driver"); retire it in the same transaction, because a
    # passenger may have only one pending instant offer (the partial unique index).
    stale = _stale_pending_offer(passenger)
    claimed = None
    if quote_id not in (None, ""):
        claimed = fare_service.claim_quote(quote_id, passenger, None, points["pickup"], points["dropoff"])
    try:
        return _offer(passenger, candidates[0], points, cancel_previous=stale, claimed_quote=claimed,
                      unpriced=unpriced and claimed is None)
    except Exception:
        db.session.rollback()  # never leave the quote half-claimed
        raise


def _stale_pending_offer(passenger: User) -> RideRequest | None:
    return db.session.scalar(select(RideRequest).where(
        RideRequest.passenger_id == passenger.id, RideRequest.is_instant.is_(True), RideRequest.status == "pending",
        RideRequest.offer_expires_at <= local_now()))


def _own_instant_request(request_id: int, passenger: User) -> RideRequest:
    request = db.session.get(RideRequest, request_id)
    if request is None or request.passenger_id != getattr(passenger, "id", None) or not request.is_instant:
        raise InstantRequestNotFound()
    return request


def _latest_in_chain(request: RideRequest) -> RideRequest:
    """The passenger's newest instant request at or after this one (the current step of the search)."""
    return db.session.scalar(select(RideRequest).where(
        RideRequest.passenger_id == request.passenger_id, RideRequest.is_instant.is_(True),
        RideRequest.id >= request.id,
    ).order_by(RideRequest.id.desc()))


def _driver_went_offline(request: RideRequest) -> bool:
    """Cancelled because the driver went offline before answering (not withdrawn by the passenger).

    cancel_request clears offer_expires_at when the passenger withdraws; cancel_ride (going offline) keeps it.
    """
    return (request.status == "cancelled" and request.offer_expires_at is not None
            and request.ride.status == "cancelled")


def advance_dispatch(request_id: int, passenger: User) -> RideRequest:
    """Move to the next driver when the current offer expired or was rejected. Idempotent.

    Returns the passenger's current instant request (possibly a new one).
    """
    current = _latest_in_chain(_own_instant_request(request_id, passenger))
    expired = current.status == "pending" and current.offer_expires_at is not None \
        and current.offer_expires_at <= local_now()
    if not (expired or current.status == "rejected" or _driver_went_offline(current)):
        return current  # still waiting, accepted, withdrawn, or a newer offer is already pending: nothing to do

    window_start = local_now() - timedelta(minutes=_cfg("INSTANT_SEARCH_WINDOW_MIN"))
    recent = db.session.scalars(select(RideRequest).where(
        RideRequest.passenger_id == passenger.id, RideRequest.is_instant.is_(True),
        RideRequest.created_at >= window_start,
    )).all()
    if len(recent) >= _cfg("INSTANT_MAX_ATTEMPTS"):
        return current  # attempt limit reached: the status will say "no_driver"

    points = {"pickup_text": current.pickup_text, "pickup": (current.pickup_lat, current.pickup_lng),
              "dropoff_text": current.dropoff_text, "dropoff": (current.dropoff_lat, current.dropoff_lng)}
    tried_drivers = {r.ride.driver_id for r in recent}
    candidates = find_candidates(passenger, points["pickup"], points["dropoff"], exclude_driver_ids=tried_drivers)
    if not candidates:
        return current  # nobody left: the expired offer stays as it is and the status says "no_driver"
    try:
        return _offer(passenger, candidates[0], points, cancel_previous=current if expired else None,
                      inherit_price_from=current)
    except BusinessRuleError:
        # Two status checks raced: the other one already offered the trip to a driver. The one-pending-offer index
        # refused this second offer (create_request rolled back), so exactly one driver was asked. Return the
        # winner's offer instead of failing.
        db.session.expire_all()
        winner = _latest_in_chain(current)
        if winner.id != current.id:
            return winner
        raise


def get_instant_status(request_id: int, passenger: User) -> dict:
    """The passenger's view of their "Ride now". The driver's live location is included ONLY when accepted."""
    current = advance_dispatch(request_id, passenger)
    ride = current.ride
    status = {"request_id": current.id, "state": None, "seconds_left": 0, "driver_name": ride.driver.name,
              "driver_location": None, "location_age_s": None, "ride_id": ride.id,
              "price": fare_service.price_view(current)}
    if current.status == "pending":
        left = _seconds_left(current.offer_expires_at)
        status["state"] = "waiting" if left > 0 else "no_driver"
        status["seconds_left"] = left
        if left > 0:  # the CURRENT offer only; the car stays hidden until the driver accepts
            status["driver"] = people_service.person_card(passenger, ride.driver)
            status["match"] = match_for(current, "passenger")
    elif current.status == "rejected" or _driver_went_offline(current):
        status["state"] = "no_driver"
    elif current.status == "accepted":
        if ride.status == "open":
            status["state"] = "accepted"
            status["driver_location"] = {
                "lat": ride.current_lat, "lng": ride.current_lng,
                "updated_at": ride.location_updated_at.isoformat() if ride.location_updated_at else None,
            }
            status["location_age_s"] = _age_s(ride.location_updated_at)  # server-side, so the browser clock never matters
            status["driver"] = people_service.person_card(
                passenger, ride.driver, include_vehicle=people_service.vehicle_visible(current, passenger))
            status["match"] = match_for(current, "passenger")
            status["payment"] = payment_service.payment_json(current, passenger)  # simulated payments (added key)
            status["tracking"] = tracking_service.tracking_view(current, passenger)  # driver -> pickup, live
            status["trip"] = trip_service.trip_panel(ride, passenger)   # the stage, and the PIN until the start
        else:
            status["state"] = "completed" if ride.status == "completed" else "cancelled"
            if ride.status == "completed":   # pay (if not yet) and rate, on the same screen
                status["payment"] = payment_service.payment_json(current, passenger)
                status["trip"] = trip_service.trip_panel(ride, passenger)
    else:
        status["state"] = "cancelled"
    return status


def cancel_instant(request_id: int, passenger: User) -> RideRequest:
    """Cancel the current step of the passenger's "Ride now", with the normal cancel_request rules."""
    current = _latest_in_chain(_own_instant_request(request_id, passenger))
    return request_service.cancel_request(current.id, passenger)



# ---- Page state (a reload restores the right screen) ---------------------------------------------


def driver_state(driver: User) -> dict:
    """The driver's open instant ride and its accepted request, or nulls. Points only through private_points()."""
    ride = open_instant_ride(driver)
    if ride is None:
        return {"ride": None, "accepted": None}
    position = None
    if ride.current_lat is not None:
        position = {"lat": ride.current_lat, "lng": ride.current_lng}
    map_data = ride_service.map_data(ride) or {}
    state = {"ride": {
        "id": ride.id, "destination": ride.destination, "position": position,
        "updated_at": ride.location_updated_at.isoformat() if ride.location_updated_at else None,
        "fresh": ride_service.is_location_fresh(ride), "route": map_data.get("route"),
        "destination_point": {"lat": ride.destination_lat, "lng": ride.destination_lng}
        if ride.destination_lat is not None else None,
    }, "accepted": None}
    accepted = db.session.scalar(select(RideRequest).where(
        RideRequest.ride_id == ride.id, RideRequest.status == "accepted"))
    if accepted is not None:
        state["accepted"] = {"request_id": accepted.id, "passenger_name": accepted.passenger.name,
                             "points": request_service.private_points(accepted, driver),
                             "chat_url": links.chat(accepted.id),
                             "passenger": people_service.person_card(driver, accepted.passenger),
                             "match": match_for(accepted, "driver"),
                             "price": fare_service.price_view(accepted),
                             "payment": payment_service.payment_json(accepted, driver),  # simulated payments
                             "trip": trip_service.trip_panel(ride, driver)}   # the stage and the next action
    return state


def passenger_state(passenger: User) -> dict | None:
    """The passenger's current "Ride now": {"request_id", "status" (as get_instant_status), "points"}, or None.

    None when there is no instant request, when the passenger withdrew the last one, or when a finished one is
    old: "no driver" is kept for the search window, completed or cancelled rides for INSTANT_STATE_KEEP_MIN.
    May advance the dispatch, exactly like the status endpoint.
    """
    latest = db.session.scalar(select(RideRequest).where(
        RideRequest.passenger_id == passenger.id, RideRequest.is_instant.is_(True)).order_by(RideRequest.id.desc()))
    if latest is None or (latest.status == "cancelled" and latest.offer_expires_at is None):
        return None
    status = get_instant_status(latest.id, passenger)
    current = db.session.get(RideRequest, status["request_id"])
    age = local_now() - current.created_at
    if status["state"] == "no_driver" and age > timedelta(minutes=_cfg("INSTANT_SEARCH_WINDOW_MIN")):
        return None
    if status["state"] in ("completed", "cancelled") and age > timedelta(minutes=_cfg("INSTANT_STATE_KEEP_MIN")):
        return None
    return {"request_id": current.id, "status": status,
            "points": request_service.private_points(current, passenger)}
