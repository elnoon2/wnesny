"""Ride request rules: sending, accepting, rejecting and cancelling requests.

These rules look only at the ride's status, time, driver and existing requests, never at how the ride
was created, so a future "Ride now" mode can reuse them unchanged.
"""

from dataclasses import dataclass

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import contains_eager, selectinload

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now
from app.services import (ai_matching, fare_service, gender_service, links, notification_service, payment_service,
                          ride_service, safety_service, trip_service, validation)

ALREADY_FULL_MESSAGE = "This ride is already full."
ALREADY_ACCEPTED_MESSAGE = "This ride already has an accepted passenger."
DUPLICATE_MESSAGE = "You have already sent a request for this ride."


def _route(ride: Ride) -> str:
    return f"{ride.origin} → {ride.destination} ({ride.departure_time:%a %d %b, %H:%M})"


def _get_request(request_id: int) -> RideRequest:
    request = db.session.get(RideRequest, request_id)
    if request is None:
        raise BusinessRuleError("Request not found.")
    return request


def _existing_request(ride: Ride, passenger: User) -> RideRequest | None:
    return db.session.scalar(
        select(RideRequest).where(RideRequest.ride_id == ride.id, RideRequest.passenger_id == passenger.id)
    )


def _check_can_request(ride: Ride, passenger: User) -> None:
    """Every rule for sending a request, in order. Raises BusinessRuleError on the first one broken."""
    if ride.driver_id == passenger.id:
        raise BusinessRuleError("You cannot request your own ride.")
    if safety_service.is_blocked_between(ride.driver_id, passenger.id):
        raise BusinessRuleError(safety_service.GENERIC_REQUEST_MESSAGE)  # silent: never mention the block
    gender_service.check_pair(ride.driver, passenger)
    if ride.status != "open":
        raise BusinessRuleError(f"This ride is {ride.status} and no longer accepts requests.")
    if ride.mode == "instant":
        if not ride_service.is_location_fresh(ride):
            raise BusinessRuleError("This driver is not available right now.")
    elif ride.departure_time <= local_now():
        raise BusinessRuleError("This ride has already departed.")
    if ride_service.accepted_request(ride) is not None:
        raise BusinessRuleError(ALREADY_FULL_MESSAGE)
    if _existing_request(ride, passenger) is not None:
        raise BusinessRuleError(DUPLICATE_MESSAGE)


def measure_detour(ride: Ride, passenger: User, pickup: tuple | None, dropoff: tuple | None) -> tuple[int | None, str | None]:
    """Check a request with map points against every AI constraint (app/services/ai_matching.check_pair) and return
    the driver's detour in seconds with status "ok".

    The detour is T(A,B) + T(B,C) + T(C,D) - T(A,D) from the stored travel-time matrix: offline and deterministic,
    so it is never "unverified". A broken rule (detour over 10 model minutes, wrong direction, unsupported place,
    overlapping trip, ...) refuses the request with that rule's plain reason. (None, None) without points.
    """
    if pickup is None or dropoff is None:
        return None, None
    report, plan, failed = ai_matching.check_pair(ride, passenger, pickup, dropoff, None, local_now())
    if failed is not None:
        raise BusinessRuleError(failed.reason)
    return round(report.detour_min * 60), "ok"


def create_request(ride_id: int, passenger: User,
                   pickup_text=None, pickup_lat=None, pickup_lng=None,
                   dropoff_text=None, dropoff_lat=None, dropoff_lng=None,
                   offer_expires_at=None, cancel_previous: RideRequest | None = None,
                   quote_id=None, unpriced: bool = False, claimed_quote=None,
                   inherit_price_from: RideRequest | None = None) -> RideRequest:
    """Pickup and drop-off are optional and private (only the driver and this passenger may see them).

    "Ride now" (instant_service) passes offer_expires_at to make it an instant offer, and cancel_previous to
    retire an expired offer in the same transaction. Every other rule is the same for both kinds of request.

    quote_id (optional) confirms a pre-booking quote: fare_service.claim_quote checks ownership, expiry, single use,
    the ride and the points, and the quote's amount becomes the request's confirmed amount (integer piasters).
    The price is agreed BEFORE anyone commits, and price_status records how:
    - "quoted": the passenger saw the amount (quote_id, or a "Ride now" quote already claimed by instant_service, or
      the price of the previous offer in the same "Ride now" search via inherit_price_from);
    - "unpriced" (unpriced=True): no price could be calculated and the passenger chose to send anyway;
    - NULL: an internal caller that does not deal with prices (older behaviour, the suggested contribution).
    """
    ride = ride_service.get_ride(ride_id)
    _check_can_request(ride, passenger)
    pickup_text, pickup_lat, pickup_lng = validation.clean_point(pickup_text, pickup_lat, pickup_lng, "Pickup point")
    dropoff_text, dropoff_lat, dropoff_lng = validation.clean_point(
        dropoff_text, dropoff_lat, dropoff_lng, "Drop-off point"
    )

    pickup = (pickup_lat, pickup_lng) if pickup_lat is not None else None
    dropoff = (dropoff_lat, dropoff_lng) if dropoff_lat is not None else None
    detour_s, detour_status = measure_detour(ride, passenger, pickup, dropoff)  # may refuse; nothing changes before
    quote, amount, price_status = claimed_quote, None, None
    if quote is None and quote_id not in (None, ""):
        quote = fare_service.claim_quote(quote_id, passenger, ride, pickup, dropoff)
    if quote is not None:
        amount, price_status = quote.total_piasters, "quoted"
    elif inherit_price_from is not None:
        amount, price_status = inherit_price_from.confirmed_amount_piasters, inherit_price_from.price_status
    elif unpriced:
        price_status = "unpriced"

    if cancel_previous is not None:
        # Retire the previous offer first, so the one-pending-offer index sees it gone. This flush runs before the
        # new request is built: building it links it to the ride, and a flush in between warns and skips that link.
        cancel_previous.status = "cancelled"
        db.session.flush()
    request = RideRequest(
        ride=ride, passenger=passenger, status="pending",
        pickup_text=pickup_text or None, pickup_lat=pickup_lat, pickup_lng=pickup_lng,
        dropoff_text=dropoff_text or None, dropoff_lat=dropoff_lat, dropoff_lng=dropoff_lng,
        is_instant=offer_expires_at is not None, offer_expires_at=offer_expires_at,
        quote_id=quote.id if quote else None,
        confirmed_amount_piasters=amount, price_status=price_status,
        detour_s=detour_s, detour_status=detour_status,
    )
    db.session.add(request)
    if offer_expires_at is not None:
        notification_service.create_notification(
            ride.driver_id, "instant_request", f"{passenger.name} wants a ride now. Answer quickly!",
            link=links.INSTANT_DRIVE,
        )
    else:
        notification_service.create_notification(
            ride.driver_id, "request_received", f"{passenger.name} asked to join your ride {_route(ride)}.",
            link=links.INCOMING_REQUESTS,
        )
    try:
        db.session.commit()
    except IntegrityError:
        # The same passenger sent a second request at the same moment, the quote was used twice at once, or (Ride
        # now) another dispatch already offered the trip: the partial unique indexes refuse the second one.
        db.session.rollback()
        raise BusinessRuleError(DUPLICATE_MESSAGE) from None
    except Exception:
        db.session.rollback()
        raise
    return request


def send_request(ride_id: int, passenger: User, form) -> tuple[str, object, str | None]:
    """The "Join this ride" form: never send a request whose price the passenger has not seen.

    Returns ("sent", request, None) or ("priced", quote, why) where why is the reason a NEW price is shown (the old
    one expired, or the points changed), or None for a first price. With a quote_id the request is sent at that amount (an expired
    quote or changed points give a fresh quote to confirm instead). Without one, the price is calculated and shown
    first ("priced"), and nothing is sent. When no price can be calculated at all (the ride has no map route), the
    request is sent as "unpriced" (agree in the chat); when routing is only unavailable for now, the error says so and
    the passenger can retry or explicitly choose without_price.
    """
    points = [form.get(name) for name in ("pickup_text", "pickup_lat", "pickup_lng",
                                          "dropoff_text", "dropoff_lat", "dropoff_lng")]
    quote_id = form.get("quote_id") or None
    if quote_id:
        try:
            return "sent", create_request(ride_id, passenger, *points, quote_id=quote_id), None
        except BusinessRuleError as error:
            if error.message not in (fare_service.QUOTE_EXPIRED, fare_service.QUOTE_CHANGED):
                raise
            db.session.rollback()
            fresh = fare_service.create_quote(passenger, ride_id, *points)
            return "priced", fresh, error.message
    if form.get("without_price"):
        return "sent", create_request(ride_id, passenger, *points, unpriced=True), None
    ride = ride_service.get_ride(ride_id)
    _check_can_request(ride, passenger)
    _, p_lat, p_lng = validation.clean_point(points[0], points[1], points[2], "Pickup point")
    _, d_lat, d_lng = validation.clean_point(points[3], points[4], points[5], "Drop-off point")
    pickup = (p_lat, p_lng) if p_lat is not None else None
    dropoff = (d_lat, d_lng) if d_lat is not None else None
    if not fare_service.can_price(ride, pickup, dropoff):
        return "sent", create_request(ride_id, passenger, *points, unpriced=True), None
    return "priced", fare_service.create_quote(passenger, ride_id, *points), None


def accept_request(request_id: int, acting_user: User) -> RideRequest:
    """Accept one request and reject every other pending one, all in a single transaction."""
    request = _get_request(request_id)
    ride = request.ride
    if ride.driver_id != acting_user.id:
        raise BusinessRuleError("Only the driver can accept this request.")
    if request.status != "pending":
        raise BusinessRuleError(f"Only a pending request can be accepted. This request is {request.status}.")
    if request.is_instant and request.offer_expires_at is not None and request.offer_expires_at <= local_now():
        raise BusinessRuleError("This offer has expired.")
    if ride.status != "open":
        raise BusinessRuleError(f"This ride is {ride.status}, so requests can no longer be accepted.")
    if ride_service.accepted_request(ride) is not None:
        raise BusinessRuleError(ALREADY_ACCEPTED_MESSAGE)
    overlap = ai_matching.overlap_problem(request)     # no two confirmed trips at the same time, for either person
    if overlap is not None:
        raise BusinessRuleError(overlap)

    try:
        request.status = "accepted"
        request.pickup_pin = trip_service.new_pin()  # one-time pickup PIN, shown only to this passenger
        request.pin_attempts = 0
        # Flush first so the database's one-accepted-per-ride index is checked before anything else changes.
        db.session.flush()

        competing = db.session.scalars(
            select(RideRequest).where(
                RideRequest.ride_id == ride.id, RideRequest.status == "pending", RideRequest.id != request.id
            )
        ).all()
        for other in competing:
            other.status = "rejected"
            notification_service.create_notification(
                other.passenger_id, "request_rejected",
                f"Your request for the ride {_route(ride)} was not accepted. The driver chose another passenger.",
                link=links.MY_REQUESTS,
            )

        notification_service.create_notification(
            request.passenger_id, "request_accepted", f"Your request for the ride {_route(ride)} was accepted! You can now chat with the driver.",
            link=links.chat(request.id),
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise BusinessRuleError(ALREADY_ACCEPTED_MESSAGE) from None
    except Exception:
        db.session.rollback()
        raise
    return request


def reject_request(request_id: int, acting_user: User) -> RideRequest:
    request = _get_request(request_id)
    ride = request.ride
    if ride.driver_id != acting_user.id:
        raise BusinessRuleError("Only the driver can reject this request.")
    if request.status != "pending":
        raise BusinessRuleError(f"Only a pending request can be rejected. This request is {request.status}.")

    request.status = "rejected"
    notification_service.create_notification(
        request.passenger_id, "request_rejected", f"Your request for the ride {_route(ride)} was declined by the driver.",
        link=links.MY_REQUESTS,
    )
    db.session.commit()
    return request


def _check_can_cancel(request: RideRequest, user: User | None) -> None:
    if request.passenger_id != getattr(user, "id", None):
        raise BusinessRuleError("Only the passenger who sent this request can cancel it.")
    if request.status not in ("pending", "accepted"):
        raise BusinessRuleError(f"Only a pending or accepted request can be cancelled. This request is {request.status}.")
    if request.ride.status != "open":
        raise BusinessRuleError(f"This ride is {request.ride.status}, so the request can no longer be cancelled.")
    trip_service.check_can_withdraw(request)


def cancel_request(request_id: int, acting_user: User) -> RideRequest:
    """The passenger withdraws. If the request was accepted, the ride stays open for a new passenger."""
    request = _get_request(request_id)
    ride = request.ride
    _check_can_cancel(request, acting_user)

    was_accepted = request.status == "accepted"
    if was_accepted:
        payment_service.refund_on_cancel(request)  # simulated payments: same transaction as the cancel
        trip_service.reset_for_withdrawal(ride)    # the ride is open for a new passenger again
    request.status = "cancelled"
    if request.is_instant:
        request.offer_expires_at = None  # withdrawn by the passenger: "Ride now" dispatch must never resume it
    detail = "Your ride has a free seat again." if was_accepted else ""
    notification_service.create_notification(
        ride.driver_id, "request_cancelled",
        f"{acting_user.name} cancelled their request for your ride {_route(ride)}. {detail}".strip(),
        link=links.INCOMING_REQUESTS,
    )
    db.session.commit()
    return request


def list_requests_for_ride(ride_id: int, acting_user: User) -> list[RideRequest]:
    ride = ride_service.get_ride(ride_id)
    if ride.driver_id != acting_user.id:
        raise BusinessRuleError("Only the driver can see the requests for this ride.")
    query = select(RideRequest).where(RideRequest.ride_id == ride.id).order_by(
        RideRequest.created_at.desc(), RideRequest.id.desc()
    )
    return list(db.session.scalars(query))


def list_incoming_requests(driver: User) -> list[RideRequest]:
    """Requests on the driver's rides: pending first, then newest."""
    pending_first = case((RideRequest.status == "pending", 0), else_=1)
    query = (
        select(RideRequest)
        .join(Ride, RideRequest.ride_id == Ride.id)
        .where(Ride.driver_id == driver.id)
        .order_by(pending_first, RideRequest.created_at.desc(), RideRequest.id.desc())
        # Read-only eager loading, so the page does not run a query per row.
        .options(contains_eager(RideRequest.ride), selectinload(RideRequest.passenger))
    )
    return list(db.session.scalars(query))


def list_my_requests(passenger: User) -> list[RideRequest]:
    query = select(RideRequest).where(RideRequest.passenger_id == passenger.id).order_by(
        RideRequest.created_at.desc(), RideRequest.id.desc()
    ).options(selectinload(RideRequest.ride).selectinload(Ride.driver))  # read-only: no query per row
    return list(db.session.scalars(query))


check_can_request = _check_can_request


def can_cancel(request: RideRequest, user: User | None) -> bool:
    """For showing the Cancel button. Uses the same check as cancel_request."""
    try:
        _check_can_cancel(request, user)
    except BusinessRuleError:
        return False
    return True


@dataclass
class RideRequestSummary:
    is_full: bool
    my_request: RideRequest | None
    request_count: int | None  # only for the driver
    can_request: bool
    cannot_request_reason: str | None
    chat_request: RideRequest | None = None  # the accepted request whose chat this viewer may open


def ride_request_summary(ride: Ride, viewer: User | None) -> RideRequestSummary:
    """What the ride page needs to show about requests for this viewer."""
    accepted = ride_service.accepted_request(ride)
    is_full = accepted is not None
    if viewer is None or getattr(viewer, "id", None) is None:
        return RideRequestSummary(is_full, None, None, False, None)

    request_count = None
    if ride.driver_id == viewer.id:
        request_count = db.session.scalar(
            select(func.count()).select_from(RideRequest).where(RideRequest.ride_id == ride.id)
        )
    my_request = _existing_request(ride, viewer)
    try:
        _check_can_request(ride, viewer)
        can_request, reason = True, None
    except BusinessRuleError as error:
        can_request, reason = False, error.message
    if ride.driver_id == viewer.id:
        chat_request = accepted
    else:
        chat_request = my_request if my_request is not None and my_request.status == "accepted" else None
    return RideRequestSummary(is_full, my_request, request_count, can_request, reason, chat_request)


def private_points(request: RideRequest, viewer: User | None) -> dict | None:
    """The passenger's pickup/drop-off, ONLY for the ride's driver and that passenger. None for anyone else.

    Returns {"pickup": {...} | None, "dropoff": {...} | None} or None when the viewer may not see them
    or there is nothing to show. Every page that shows these points must go through this function.
    """
    viewer_id = getattr(viewer, "id", None)
    if viewer_id is None or viewer_id not in (request.passenger_id, request.ride.driver_id):
        return None

    def point(kind, text, lat, lng):
        if not text and lat is None:
            return None
        return {"kind": kind, "label": text or "", "lat": lat, "lng": lng}

    pickup = point("pickup", request.pickup_text, request.pickup_lat, request.pickup_lng)
    dropoff = point("dropoff", request.dropoff_text, request.dropoff_lat, request.dropoff_lng)
    if pickup is None and dropoff is None:
        return None
    return {"pickup": pickup, "dropoff": dropoff}


def request_map_data(request: RideRequest, viewer: User | None) -> dict | None:
    """Ride route plus the passenger's private points, for the driver and that passenger only."""
    private = private_points(request, viewer)
    if private is None:
        return None
    extra = [p for p in (private["pickup"], private["dropoff"]) if p and p["lat"] is not None]
    if not extra:
        return None
    base = ride_service.map_data(request.ride) or {"points": [], "route": None}
    return {"points": base["points"] + extra, "route": base["route"]}


def count_pending_incoming(driver: User) -> int:
    """Pending requests on the driver's rides (the badge on "My rides" and "Requests")."""
    return db.session.scalar(
        select(func.count()).select_from(RideRequest).join(Ride, RideRequest.ride_id == Ride.id)
        .where(Ride.driver_id == driver.id, RideRequest.status == "pending")
    )


def pending_counts_by_ride(driver: User) -> dict[int, int]:
    """{ride_id: pending request count} for the driver's rides, in ONE query (rides with none are left out)."""
    rows = db.session.execute(
        select(RideRequest.ride_id, func.count()).join(Ride, RideRequest.ride_id == Ride.id)
        .where(Ride.driver_id == driver.id, RideRequest.status == "pending").group_by(RideRequest.ride_id)
    ).all()
    return {ride_id: count for ride_id, count in rows}
