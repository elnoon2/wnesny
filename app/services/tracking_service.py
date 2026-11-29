"""Live driver tracking for the accepted passenger: where the car is, which way it faces, and how far it is from the
agreed pickup by road.

- Positions come from the driver's existing location updates (instant rides: /api/instant/location; scheduled rides
  once a passenger is accepted: /api/rides/<id>/location). apply_position keeps the direction of travel:
  a GPS heading only when the car moves fast enough for it to be reliable, otherwise the bearing of the last
  movement, and the previous direction when the car stands still (next_heading, pure).
- The pickup ETA is the road route from the driver's CURRENT position to the agreed pickup (OSRM through
  geo_service), cached on the accepted request and refreshed at a bounded interval or after meaningful movement
  (needs_eta_refresh, pure). It is separate from the passenger's own trip (pickup -> drop-off).
- Only the accepted passenger of an open ride sees any of it (tracking_view returns None for everyone else). A stale
  position says when it was last updated; a routing failure says the ETA is unavailable; "Arrived" appears only when
  the trip stage says so.
"""

import json
import math
from datetime import datetime

from flask import current_app

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now

EARTH_RADIUS_M = 6_371_000
TRACKED_STAGES = (None, "en_route", "arrived")   # from acceptance until the passenger is in the car
NO_LOCATION_TEXT = "Driver location unavailable."
ETA_UNAVAILABLE_TEXT = "Arrival time unavailable right now: the route to your pickup could not be calculated."


def _cfg(name):
    return current_app.config[name]


# ---- Pure helpers -------------------------------------------------------------------------------------------


def distance_m(a, b) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def bearing_deg(a, b) -> float:
    """Initial compass bearing from a to b: 0 = north, 90 = east."""
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlng = math.radians(b[1] - a[1])
    x = math.sin(dlng) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlng)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def next_heading(previous, old_position, new_position, gps_heading=None, gps_speed=None,
                 min_speed_ms: float = 1.5, min_move_m: float = 8.0) -> float | None:
    """The direction to draw the car. A browser's GPS heading is reliable only while moving (it is null or noise
    when stationary), so it is used only above min_speed_ms. Otherwise the bearing of the movement since the last
    position, if it moved at least min_move_m. Otherwise the previous direction is kept."""
    heading, speed = _number(gps_heading), _number(gps_speed)
    if heading is not None and speed is not None and speed >= min_speed_ms and 0 <= heading <= 360:
        return round(heading % 360, 1)
    if old_position is not None and old_position[0] is not None and new_position is not None:
        if distance_m(old_position, new_position) >= min_move_m:
            return round(bearing_deg(old_position, new_position), 1)
    return previous


def needs_eta_refresh(now: datetime, checked_at, status, from_point, position, cfg: dict) -> bool:
    """Bounded refresh: never more often than every min_interval_s; after max_age_s anyway; earlier only after the
    car moved min_move_m; a failed route is retried after retry_s."""
    if checked_at is None:
        return True
    age = (now - checked_at).total_seconds()
    if status == "unavailable":
        return age >= cfg["retry_s"]
    if age >= cfg["max_age_s"]:
        return True
    moved = from_point is None or from_point[0] is None or distance_m(from_point, position) >= cfg["min_move_m"]
    return moved and age >= cfg["min_interval_s"]


def arrival_text(duration_s, distance) -> str:
    minutes = max(1, round(duration_s / 60))
    km = distance / 1000
    far = f"{km:.1f} km" if km >= 1 else f"{int(round(distance, -1))} m"
    return f"Driver arriving in about {minutes} min, {far} away."


# ---- Positions ---------------------------------------------------------------------------------------------


def apply_position(ride: Ride, lat: float, lng: float, heading=None, speed=None) -> None:
    """Store a new driver position and the direction of travel (no commit)."""
    old = (ride.current_lat, ride.current_lng) if ride.current_lat is not None else None
    ride.current_heading = next_heading(ride.current_heading, old, (lat, lng), heading, speed,
                                        _cfg("TRACKING_HEADING_MIN_SPEED_MS"), _cfg("TRACKING_HEADING_MIN_MOVE_M"))
    ride.current_lat, ride.current_lng, ride.location_updated_at = lat, lng, local_now()


def update_ride_location(driver: User, ride_id: int, lat, lng, heading=None, speed=None) -> Ride:
    """A scheduled ride's driver shares their position from acceptance until the passenger is picked up."""
    from app.services import ride_service, validation

    ride = ride_service.get_ride(ride_id)
    if ride.driver_id != getattr(driver, "id", None):
        raise BusinessRuleError("Only the driver can share this ride's location.")
    if ride.status != "open" or ride_service.accepted_request(ride) is None:
        raise BusinessRuleError("Your location is shared only while an accepted passenger is waiting for you.")
    if ride.trip_stage not in TRACKED_STAGES:
        raise BusinessRuleError("The passenger is already in the car, so your location is no longer shared.")
    _, lat, lng = validation.clean_point("position", lat, lng, "Location")
    if lat is None:
        raise BusinessRuleError("Your location is needed.")
    apply_position(ride, lat, lng, heading, speed)
    db.session.commit()
    return ride


def _is_fresh(ride: Ride, now: datetime) -> bool:
    return ride.location_updated_at is not None and \
        (now - ride.location_updated_at).total_seconds() <= _cfg("INSTANT_LOCATION_FRESH_S")


def pickup_point(request: RideRequest) -> dict | None:
    """The agreed pickup: the passenger's pickup point, or the ride's start when they gave none."""
    if request.pickup_lat is not None:
        return {"lat": request.pickup_lat, "lng": request.pickup_lng, "label": request.pickup_text or "Pickup"}
    ride = request.ride
    if ride.origin_lat is not None:
        return {"lat": ride.origin_lat, "lng": ride.origin_lng, "label": ride.origin}
    return None


def _refresh_eta(request: RideRequest, position, pickup, now) -> None:
    from app.services import geo_service

    cfg = {"min_interval_s": _cfg("TRACKING_ETA_MIN_INTERVAL_S"), "max_age_s": _cfg("TRACKING_ETA_MAX_AGE_S"),
           "min_move_m": _cfg("TRACKING_ETA_MIN_MOVE_M"), "retry_s": _cfg("TRACKING_ETA_RETRY_S")}
    if not needs_eta_refresh(now, request.eta_checked_at, request.eta_status,
                             (request.eta_from_lat, request.eta_from_lng), position, cfg):
        return
    try:
        route = geo_service.get_route(position[0], position[1], pickup["lat"], pickup["lng"])
    except BusinessRuleError:
        request.eta_status = "unavailable"
    else:
        request.eta_status = "ok"
        request.eta_distance_m, request.eta_duration_s = route["distance_m"], route["duration_s"]
        request.eta_route_geometry = json.dumps(route["points"], separators=(",", ":"))
    request.eta_from_lat, request.eta_from_lng, request.eta_checked_at = position[0], position[1], now
    db.session.commit()


def tracking_view(request: RideRequest | None, viewer: User | None) -> dict | None:
    """Everything the passenger's live map shows. None unless the viewer is THIS request's passenger, the request is
    accepted and the ride is open (so nobody else ever receives the live position)."""
    if request is None or viewer is None or getattr(viewer, "id", None) != request.passenger_id:
        return None
    ride = request.ride
    if request.status != "accepted" or ride.status != "open":
        return None
    now = local_now()
    pickup = pickup_point(request)
    stage = ride.trip_stage
    view = {"stage": stage, "arrived": stage == "arrived", "picked_up": stage not in TRACKED_STAGES,
            "pickup": pickup, "driver": None, "location_status": "none", "message": NO_LOCATION_TEXT,
            "eta": {"status": "none", "distance_m": None, "duration_s": None, "route": None, "text": None}}
    if view["picked_up"]:
        view["message"] = "You are on your way." if stage == "started" else ""
        return view
    if ride.current_lat is not None and ride.location_updated_at is not None:
        age = max(0, int((now - ride.location_updated_at).total_seconds()))
        view["driver"] = {"lat": ride.current_lat, "lng": ride.current_lng, "heading": ride.current_heading,
                          "updated_at": ride.location_updated_at.isoformat(), "age_s": age}
        if _is_fresh(ride, now):
            view["location_status"], view["message"] = "live", ""
        else:
            view["location_status"] = "stale"
            view["message"] = f"{NO_LOCATION_TEXT} Last update at {ride.location_updated_at:%H:%M}."
    if view["arrived"]:
        view["message"] = "Your driver has arrived at the pickup."
        return view
    if view["location_status"] == "live" and pickup is not None and _cfg("TRACKING_ROUTE_ETA"):
        _refresh_eta(request, (ride.current_lat, ride.current_lng), pickup, now)
        if request.eta_status == "ok":
            view["eta"] = {"status": "ok", "distance_m": request.eta_distance_m, "duration_s": request.eta_duration_s,
                           "route": json.loads(request.eta_route_geometry) if request.eta_route_geometry else None,
                           "text": arrival_text(request.eta_duration_s, request.eta_distance_m),
                           "age_s": max(0, int((now - request.eta_checked_at).total_seconds()))}
        elif request.eta_status == "unavailable":
            view["eta"] = {"status": "unavailable", "distance_m": None, "duration_s": None, "route": None,
                           "text": ETA_UNAVAILABLE_TEXT}
    return view


def tracking_for_ride(ride_id: int, viewer: User) -> dict:
    """The live view for a scheduled ride's accepted passenger. Anyone else gets RideNotTracked (routes: 404)."""
    from app.services import ride_service

    ride = ride_service.get_ride(ride_id)
    accepted = ride_service.accepted_request(ride)
    view = tracking_view(accepted, viewer)
    if view is None:
        raise RideNotTracked()
    return view


class RideNotTracked(BusinessRuleError):
    def __init__(self):
        super().__init__("Not found.")
