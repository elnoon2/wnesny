"""Ride rules: offering, searching, cancelling and completing rides.

Datetimes are naive local times (see CLAUDE.md).
"""

import json
from datetime import date, datetime, timedelta

from flask import current_app
from sqlalchemy import exists, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now
from app.services import geo_service, links, matching_service, notification_service, safety_service, validation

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


def create_ride(driver: User, origin: str, destination: str, departure_time: datetime | str,
                notes: str | None = None, origin_lat=None, origin_lng=None, dest_lat=None, dest_lng=None) -> Ride:
    """Text addresses are required; coordinates are optional (see CLAUDE.md, "Maps")."""
    origin = _clean_address(origin, "Origin")
    destination = _clean_address(destination, "Destination")
    if origin.casefold() == destination.casefold():
        raise BusinessRuleError("Origin and destination must be different.")
    origin, origin_lat, origin_lng = validation.clean_point(origin, origin_lat, origin_lng, "Origin")
    destination, dest_lat, dest_lng = validation.clean_point(destination, dest_lat, dest_lng, "Destination")

    notes = (notes or "").strip()
    if len(notes) > NOTES_MAX_LENGTH:
        raise BusinessRuleError(f"Notes must be at most {NOTES_MAX_LENGTH} characters.")

    departure_time = _parse_departure(departure_time)
    if departure_time <= local_now():
        raise BusinessRuleError("Departure time must be in the future.")

    # Best effort, and done BEFORE writing anything: a routing failure never blocks the ride.
    route = None
    if origin_lat is not None and dest_lat is not None:
        try:
            route = geo_service.get_route(origin_lat, origin_lng, dest_lat, dest_lng)
        except BusinessRuleError:
            route = None

    ride = Ride(driver=driver, origin=origin, destination=destination,
                origin_lat=origin_lat, origin_lng=origin_lng, destination_lat=dest_lat, destination_lng=dest_lng,
                departure_time=departure_time, notes=notes or None)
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
    if exclude_full:
        # Same rule as accepted_request(): a ride with an accepted request has no free seat.
        query = query.where(~exists().where(RideRequest.ride_id == Ride.id, RideRequest.status == "accepted"))

    query = query.order_by(Ride.departure_time.asc(), Ride.id.asc()).limit(limit)
    return list(db.session.scalars(query))


MATCH_CANDIDATE_LIMIT = 200


def parse_match_query(args) -> matching_service.MatchQuery:
    """Validate the optional search parameters into a MatchQuery. Raises BusinessRuleError with a friendly message.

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

    return matching_service.MatchQuery(
        origin_text=(args.get("origin") or "").strip(),
        dest_text=(args.get("destination") or "").strip(),
        day=day,
        wanted_time=wanted_time,
        pickup=points["pickup"],
        dropoff=points["dropoff"],
    )


def find_matching_rides(passenger: User, query: matching_service.MatchQuery) -> list[dict]:
    """Ranked rides for a logged-in passenger: the normal search (base rules) + matching (filters and score)."""
    candidates = search_rides(
        origin=query.origin_text,
        destination=query.dest_text,
        # With a preferred time the time window decides; a day filter could cut it at midnight.
        date=query.day if query.wanted_time is None else None,
        exclude_driver=passenger,
        exclude_full=True,
        limit=MATCH_CANDIDATE_LIMIT,
    )
    return matching_service.rank_rides(passenger, candidates, query)[:SEARCH_LIMIT]


def get_ride(ride_id: int) -> Ride:
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise BusinessRuleError("Ride not found.")
    return ride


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
    ride.status = "completed"
    notification_service.create_notification(
        accepted.passenger_id, "ride_completed",
        f"Your ride from {ride.origin} to {ride.destination} is complete. "
        f"How was it? Rate your driver, {ride.driver.name}.",
        link=links.ride(ride.id),
    )
    db.session.commit()
    return ride
