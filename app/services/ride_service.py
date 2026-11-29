"""Ride rules: offering, searching, cancelling and completing rides.

Datetimes are naive local times (see docs/development-guide.md).
"""

import json
from datetime import date, datetime, timedelta

from flask import current_app
from sqlalchemy import exists, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now
from app.models import CONVERSATION_PREFERENCES, Interest
from app.services import (ai_matching, gender_service, geo_service, links, notification_service, payment_service,
                          safety_service, trip_service, validation)

ADDRESS_MAX_LENGTH = 255
NOTES_MAX_LENGTH = 500
SEARCH_LIMIT = 50


def _clean_address(value: str | None, label: str) -> str:
    value = (value or "").strip()
    if not value:
        raise BusinessRuleError(f"{label} is required.")
    if len(value) > ADDRESS_MAX_LENGTH:
        raise BusinessRuleError(f"{label} must be at most {ADDRESS_MAX_LENGTH} characters.")
    return value


def _parse_departure(value: datetime | str | None) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    try:
        return datetime.fromisoformat((value or "").strip())
    except ValueError:
        raise BusinessRuleError("Please enter a valid departure date and time.") from None


def _parse_day(value: date | str | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise BusinessRuleError("Please enter a valid date.") from None


FIELD_MAX_LENGTH = 150
MAX_PREFERRED_INTERESTS = 8


def clean_ride_preferences(conversation_style=None, preferred_field=None, preferred_interest_ids=()) -> dict:
    """The driver's optional preferences for one ride. Empty values mean "no preference"."""
    style = (conversation_style or "").strip() or None
    if style is not None and style not in CONVERSATION_PREFERENCES:
        raise BusinessRuleError("Please choose a valid conversation style.")
    field = " ".join((preferred_field or "").split()) or None
    if field is not None and len(field) > FIELD_MAX_LENGTH:
        raise BusinessRuleError(f"Preferred field of study must be at most {FIELD_MAX_LENGTH} characters.")
    ids = set()
    for value in preferred_interest_ids or ():
        try:
            ids.add(int(value))
        except (TypeError, ValueError):
            raise BusinessRuleError("Please choose interests from the list.") from None
    if len(ids) > MAX_PREFERRED_INTERESTS:
        raise BusinessRuleError(f"Choose at most {MAX_PREFERRED_INTERESTS} preferred interests.")
    interests = list(db.session.scalars(select(Interest).where(Interest.id.in_(ids)))) if ids else []
    if len(interests) != len(ids):
        raise BusinessRuleError("Please choose interests from the list.")
    return {"conversation_style": style, "preferred_field": field, "preferred_interests": interests}


MAP_POINTS_REQUIRED = "Please choose the start and the destination on the map: matching needs both points."


def require_supported_points(start: tuple, end: tuple) -> None:
    """A new ride needs both map points, each within the supported area (app/ai/constraints.py DEFAULT_MAX_SNAP_KM of
    a stored point): otherwise no rider could ever be matched with it."""
    if None in start or None in end:
        raise BusinessRuleError(MAP_POINTS_REQUIRED)
    limit = ai_matching.c.DEFAULT_MAX_SNAP_KM
    for label, (lat, lng) in (("start", start), ("destination", end)):
        snap = ai_matching.travel_model().nearest(lat, lng)
        if snap.snap_km > limit:
            raise BusinessRuleError(f"The {label} is {snap.snap_km:.1f} km from the nearest supported point; "
                                    f"Wnesny supports places within {limit:g} km of one.")


def create_ride(driver: User, origin: str, destination: str, departure_time: datetime | str,
                notes: str | None = None, origin_lat=None, origin_lng=None, dest_lat=None, dest_lng=None,
                conversation_style=None, preferred_field=None, preferred_interest_ids=()) -> Ride:
    """Text addresses AND both map points are required (matching needs them). The conversation style,
    preferred field and preferred interests are optional and only change compatibility, never who may request."""
    origin = _clean_address(origin, "Origin")
    destination = _clean_address(destination, "Destination")
    if origin.casefold() == destination.casefold():
        raise BusinessRuleError("Origin and destination must be different.")
    origin, origin_lat, origin_lng = validation.clean_point(origin, origin_lat, origin_lng, "Origin")
    destination, dest_lat, dest_lng = validation.clean_point(destination, dest_lat, dest_lng, "Destination")

    notes = (notes or "").strip()
    if len(notes) > NOTES_MAX_LENGTH:
        raise BusinessRuleError(f"Notes must be at most {NOTES_MAX_LENGTH} characters.")

    preferences = clean_ride_preferences(conversation_style, preferred_field, preferred_interest_ids)
    departure_time = _parse_departure(departure_time)
    if departure_time <= local_now():
        raise BusinessRuleError("Departure time must be in the future.")
    require_supported_points((origin_lat, origin_lng), (dest_lat, dest_lng))

    # Best effort, and done BEFORE writing anything: a routing failure never blocks the ride.
    route = None
    if origin_lat is not None and dest_lat is not None:
        try:
            route = geo_service.get_route(origin_lat, origin_lng, dest_lat, dest_lng)
        except BusinessRuleError:
            route = None

    ride = Ride(driver=driver, origin=origin, destination=destination,
                origin_lat=origin_lat, origin_lng=origin_lng, destination_lat=dest_lat, destination_lng=dest_lng,
                departure_time=departure_time, notes=notes or None,
                conversation_style=preferences["conversation_style"], preferred_field=preferences["preferred_field"])
    ride.preferred_interests = preferences["preferred_interests"]
    apply_route(ride, route)
    db.session.add(ride)
    db.session.commit()
    return ride


def apply_route(ride: Ride, route: dict | None) -> None:
    """Store a route returned by geo_service.get_route on the ride (does nothing for None)."""
    if route is not None:
        ride.route_geometry = json.dumps(route["points"], separators=(",", ":"))
        ride.distance_m = route["distance_m"]
        ride.duration_s = route["duration_s"]


def is_location_fresh(ride: Ride) -> bool:
    """Instant rides: the driver's position was updated within INSTANT_LOCATION_FRESH_S seconds."""
    if ride.location_updated_at is None:
        return False
    max_age = timedelta(seconds=current_app.config["INSTANT_LOCATION_FRESH_S"])
    return ride.location_updated_at >= local_now() - max_age


def route_points(ride: Ride) -> list[list[float]] | None:
    """The stored route as [[lat, lng], ...], or None if there is none (or it cannot be read)."""
    if not ride.route_geometry:
        return None
    try:
        points = json.loads(ride.route_geometry)
        return [[float(lat), float(lng)] for lat, lng in points] or None
    except (TypeError, ValueError):
        return None


def has_map(ride: Ride) -> bool:
    return ride.origin_lat is not None or ride.destination_lat is not None


def map_data(ride: Ride) -> dict | None:
    """Public map data for a ride (origin, destination, route), or None when it has no coordinates.

    It never includes passengers' pickup or drop-off points.
    """
    if not has_map(ride):
        return None
    points = []
    if ride.origin_lat is not None:
        points.append({"kind": "origin", "label": ride.origin, "lat": ride.origin_lat, "lng": ride.origin_lng})
    if ride.destination_lat is not None:
        points.append({"kind": "destination", "label": ride.destination,
                       "lat": ride.destination_lat, "lng": ride.destination_lng})
    return {"points": points, "route": route_points(ride)}


def search_rides(origin: str | None = None, destination: str | None = None, date: date | str | None = None,
                 exclude_driver: User | None = None, exclude_full: bool = False,
                 limit: int = SEARCH_LIMIT) -> list[Ride]:
    """Open rides that have not left yet, soonest first (max 50)."""
    query = select(Ride).where(Ride.status == "open", Ride.mode == "scheduled", Ride.departure_time > local_now())

    origin = (origin or "").strip()
    if origin:
        query = query.where(Ride.origin.icontains(origin, autoescape=True))
    destination = (destination or "").strip()
    if destination:
        query = query.where(Ride.destination.icontains(destination, autoescape=True))

    day = _parse_day(date)
    if day is not None:
        start = datetime.combine(day, datetime.min.time())
        query = query.where(Ride.departure_time >= start, Ride.departure_time < start + timedelta(days=1))

    if exclude_driver is not None:
        query = query.where(Ride.driver_id != exclude_driver.id)
        # Hide rides of anyone the viewer blocked or was blocked by (the rule lives in safety_service).
        query = query.where(~safety_service.blocked_between_clause(exclude_driver.id, Ride.driver_id))
        # The optional same-gender preference, of the viewer and of each driver (gender_service).
        query = query.where(gender_service.allowed_driver_clause(exclude_driver, Ride.driver_id))
    if exclude_full:
        # Same rule as accepted_request(): a ride with an accepted request has no free seat.
        query = query.where(~exists().where(RideRequest.ride_id == Ride.id, RideRequest.status == "accepted"))

    query = query.order_by(Ride.departure_time.asc(), Ride.id.asc()).limit(limit)
    return list(db.session.scalars(query))


MATCH_CANDIDATE_LIMIT = 200


def parse_match_query(args) -> ai_matching.SearchQuery:
    """Validate the optional search parameters into a SearchQuery. Raises BusinessRuleError with a friendly message.

    date + time -> wanted_time is the combination. date only -> wanted_time is None (whole day).
    time only -> today at that time, or tomorrow if that time has already passed.
    """
    day = _parse_day(args.get("date"))
    time_text = (args.get("time") or "").strip()
    wanted_time = None
    if time_text:
        try:
            wanted_clock = datetime.strptime(time_text, "%H:%M").time()
        except ValueError:
            raise BusinessRuleError("Please enter the time as HH:MM.") from None
        if day is not None:
            wanted_time = datetime.combine(day, wanted_clock)
        else:
            now = local_now()
            wanted_time = datetime.combine(now.date(), wanted_clock)
            if wanted_time < now:
                wanted_time += timedelta(days=1)

    points = {}
    for name, label in (("pickup", "Pickup point"), ("dropoff", "Drop-off point")):
        _, lat, lng = validation.clean_point(name, args.get(f"{name}_lat"), args.get(f"{name}_lng"), label)
        points[name] = (lat, lng) if lat is not None else None

    return ai_matching.SearchQuery(
        origin_text=(args.get("origin") or "").strip(),
        dest_text=(args.get("destination") or "").strip(),
        day=day,
        wanted_time=wanted_time,
        pickup=points["pickup"],
        dropoff=points["dropoff"],
    )


def find_matching_rides(passenger: User, query: ai_matching.SearchQuery) -> list[dict]:
    """Rides for a logged-in passenger: the normal search (base rules), then the AI matching (app/services/
    ai_matching.py): only feasible rides, ranked by the model's match percentage. Without both map points the rides
    are listed soonest first with no percentage."""
    candidates = search_rides(
        origin=query.origin_text,
        destination=query.dest_text,
        # With a preferred time the time window decides; a day filter could cut it at midnight.
        date=query.day if query.wanted_time is None else None,
        exclude_driver=passenger,
        exclude_full=True,
        limit=MATCH_CANDIDATE_LIMIT,
    )
    return ai_matching.rank_rides(passenger, candidates, query, local_now())[:SEARCH_LIMIT]


def find_matching_rides_with_value(passenger: User, query: ai_matching.SearchQuery) -> tuple[list[dict], dict | None]:
    """find_matching_rides plus the Best Value mark (lowest estimated contribution, then earliest pickup)."""
    from app.services import fare_service
    results = find_matching_rides(passenger, query)
    return results, fare_service.mark_best_value(results, query)


def get_ride(ride_id: int) -> Ride:
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise BusinessRuleError("Ride not found.")
    return ride


def can_view_ride(ride: Ride, viewer: User | None) -> bool:
    """Scheduled rides are public listings. An instant ("Ride now") ride starts at the driver's live GPS
    position, so only its driver, passengers who were offered it, and admins may open its page."""
    if ride.mode != "instant":
        return True
    if viewer is None:
        return False
    if viewer.id == ride.driver_id or viewer.is_admin:  # admins open it from a report
        return True
    return db.session.scalar(
        select(RideRequest.id).where(RideRequest.ride_id == ride.id, RideRequest.passenger_id == viewer.id).limit(1)
    ) is not None


def list_driver_rides(driver: User) -> list[Ride]:
    """All of the driver's rides, including cancelled and completed ones, newest first."""
    query = select(Ride).where(Ride.driver_id == driver.id).order_by(Ride.created_at.desc(), Ride.id.desc())
    return list(db.session.scalars(query))


_PAST_TENSE = {"cancel": "cancelled", "complete": "completed"}


def _get_open_ride_for_driver(ride_id: int, acting_user: User, action: str) -> Ride:
    ride = get_ride(ride_id)
    if ride.driver_id != acting_user.id:
        raise BusinessRuleError(f"Only the driver can {action} this ride.")
    if ride.status != "open":
        raise BusinessRuleError(f"Only an open ride can be {_PAST_TENSE[action]}. This ride is {ride.status}.")
    return ride


def accepted_request(ride: Ride) -> RideRequest | None:
    return db.session.scalar(
        select(RideRequest).where(RideRequest.ride_id == ride.id, RideRequest.status == "accepted")
    )


def cancel_ride(ride_id: int, acting_user: User) -> Ride:
    """Cancel an open ride in one transaction. Nothing is deleted, so the ride's history stays."""
    ride = _get_open_ride_for_driver(ride_id, acting_user, "cancel")
    trip_service.check_can_cancel_ride(ride)
    try:
        ride.status = "cancelled"
        ride.cancelled_at = local_now()

        pending = db.session.scalars(
            select(RideRequest).where(RideRequest.ride_id == ride.id, RideRequest.status == "pending")
        )
        for request in pending:
            request.status = "cancelled"

        accepted = accepted_request(ride)
        if accepted is not None:
            payment_service.refund_on_cancel(accepted)  # simulated payments: same transaction (go_offline too)
            when = ride.departure_time.strftime("%a %d %b %Y at %H:%M")
            notification_service.create_notification(
                accepted.passenger_id,
                "ride_cancelled",
                f"Your ride from {ride.origin} to {ride.destination} on {when} was cancelled by the driver.",
                link=links.ride(ride.id),
            )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return ride


def complete_ride(ride_id: int, acting_user: User) -> Ride:
    ride = _get_open_ride_for_driver(ride_id, acting_user, "complete")
    accepted = accepted_request(ride)
    if accepted is None:
        raise BusinessRuleError("A ride can only be completed once a passenger has been accepted.")
    trip_service.check_can_complete(ride)  # started with the passenger's pickup PIN
    ride.status = "completed"
    trip_service.on_completed(ride, accepted)  # notifies both people with a link to the review form
    db.session.commit()
    return ride
