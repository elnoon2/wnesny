"""Trip stages after a passenger is accepted, with a one-time pickup PIN. Every transition rule lives here.

    (accepted) --driver--> en_route --driver--> arrived --driver + passenger's PIN--> started --driver--> completed

- Only the ride's driver moves the trip forward, one stage at a time, on an open ride with an accepted passenger.
- Starting needs the passenger's 4-digit PIN. It is shown only to that passenger. After TRIP_PIN_MAX_ATTEMPTS wrong
  PINs the start is locked until the passenger makes a new PIN. A verified PIN is cleared (one-time).
- Completing (ride_service.complete_ride) needs the "started" stage, so a ride cannot be completed without the
  passenger's PIN. Completing notifies both people with a link to the review form (post-trip reviews).
- Every stage notifies the passenger. Once started, the ride cannot be cancelled and the passenger cannot withdraw.
"""

import hmac
import secrets

from flask import current_app

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Ride, RideRequest, User
from app.models.base import local_now
from app.services import links, notification_service

STAGE_LABELS = {None: "Accepted", "en_route": "Driver on the way", "arrived": "Driver arrived",
                "started": "Ride started", "completed": "Ride completed"}
NEXT_STAGE = {None: "en_route", "en_route": "arrived", "arrived": "started", "started": "completed"}
ACTION_LABELS = {"en_route": "I'm on my way", "arrived": "I've arrived", "started": "Start ride",
                 "completed": "Complete ride"}
PIN_LENGTH = 4
LOCKED_MESSAGE = "Too many wrong PINs. Ask the passenger to make a new PIN on the ride page."


def new_pin() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(PIN_LENGTH))


def _max_attempts() -> int:
    return current_app.config["TRIP_PIN_MAX_ATTEMPTS"]


def _accepted(ride: Ride) -> RideRequest | None:
    from app.services import ride_service
    return ride_service.accepted_request(ride)


def _driver_ride(ride_id: int, driver: User) -> tuple[Ride, RideRequest]:
    from app.services import ride_service
    ride = ride_service.get_ride(ride_id)
    if ride.driver_id != getattr(driver, "id", None):
        raise BusinessRuleError("Only the driver can update this trip.")
    if ride.status != "open":
        raise BusinessRuleError(f"This ride is {ride.status}, so the trip can't change.")
    accepted = _accepted(ride)
    if accepted is None:
        raise BusinessRuleError("Accept a passenger before starting the trip.")
    return ride, accepted


def _expect(ride: Ride, stage: str) -> None:
    if NEXT_STAGE.get(ride.trip_stage) != stage:
        current = STAGE_LABELS.get(ride.trip_stage, ride.trip_stage)
        raise BusinessRuleError(f"This trip is at \"{current}\", so it can't move to \"{STAGE_LABELS[stage]}\".")


def ensure_pin(request: RideRequest) -> None:
    """Accepted requests from before trip stages have no PIN yet: make one (no commit; the caller commits)."""
    if request.pickup_pin is None and request.pin_verified_at is None:
        request.pickup_pin = new_pin()
        request.pin_attempts = 0


def mark_en_route(ride_id: int, driver: User) -> Ride:
    ride, accepted = _driver_ride(ride_id, driver)
    _expect(ride, "en_route")
    ensure_pin(accepted)
    ride.trip_stage, ride.en_route_at = "en_route", local_now()
    notification_service.create_notification(
        accepted.passenger_id, "trip_en_route",
        f"{ride.driver.name} is on the way to your pickup. Keep your pickup PIN ready.", link=links.ride(ride.id))
    db.session.commit()
    return ride


def mark_arrived(ride_id: int, driver: User) -> Ride:
    ride, accepted = _driver_ride(ride_id, driver)
    _expect(ride, "arrived")
    ensure_pin(accepted)
    ride.trip_stage, ride.arrived_at = "arrived", local_now()
    notification_service.create_notification(
        accepted.passenger_id, "trip_arrived",
        f"{ride.driver.name} has arrived at the pickup. Tell them your PIN to start the ride.", link=links.ride(ride.id))
    db.session.commit()
    return ride


def start_trip(ride_id: int, driver: User, pin: str | None) -> Ride:
    """The driver types the passenger's PIN. Wrong PINs are counted; the start locks at the limit."""
    ride, accepted = _driver_ride(ride_id, driver)
    _expect(ride, "started")
    if accepted.pickup_pin is None:
        raise BusinessRuleError("The passenger has no PIN yet. Ask them to open the ride page.")
    if accepted.pin_attempts >= _max_attempts():
        raise BusinessRuleError(LOCKED_MESSAGE)
    typed = "".join((pin or "").split())
    if not (len(typed) == PIN_LENGTH and typed.isdigit() and hmac.compare_digest(typed, accepted.pickup_pin)):
        accepted.pin_attempts += 1
        left = _max_attempts() - accepted.pin_attempts
        db.session.commit()  # the failed attempt must count even though the start is refused
        if left <= 0:
            raise BusinessRuleError(LOCKED_MESSAGE)
        raise BusinessRuleError(f"That PIN is not right. {left} attempt{'s' if left != 1 else ''} left.")
    accepted.pickup_pin = None  # one-time
    accepted.pin_verified_at = local_now()
    ride.trip_stage, ride.started_at = "started", local_now()
    notification_service.create_notification(
        accepted.passenger_id, "trip_started", "Your ride has started. Have a good trip.", link=links.ride(ride.id))
    db.session.commit()
    return ride


def reset_pin(ride_id: int, passenger: User) -> RideRequest:
    """The accepted passenger makes a new PIN (for example after the driver was locked out)."""
    from app.services import ride_service
    ride = ride_service.get_ride(ride_id)
    accepted = _accepted(ride)
    if accepted is None or accepted.passenger_id != getattr(passenger, "id", None) or ride.status != "open":
        raise BusinessRuleError("Only the accepted passenger can make a new PIN for this ride.")
    if ride.trip_stage in ("started", "completed"):
        raise BusinessRuleError("The ride has already started.")
    accepted.pickup_pin = new_pin()
    accepted.pin_attempts = 0
    accepted.pin_verified_at = None
    db.session.commit()
    return accepted


def check_can_complete(ride: Ride) -> None:
    """Called by ride_service.complete_ride: a ride is completed only after it was started with the PIN."""
    if ride.trip_stage != "started":
        raise BusinessRuleError("Start the ride with the passenger's PIN before completing it.")


def check_can_cancel_ride(ride: Ride) -> None:
    if ride.trip_stage == "started":
        raise BusinessRuleError("This ride has already started. Complete it instead of cancelling.")


def check_can_withdraw(request: RideRequest) -> None:
    if request.status == "accepted" and request.ride.trip_stage == "started":
        raise BusinessRuleError("Your ride has already started, so the request can't be cancelled.")


def reset_for_withdrawal(ride: Ride) -> None:
    """The accepted passenger withdrew before the start: the trip goes back to "no passenger" (no commit)."""
    ride.trip_stage = None
    ride.en_route_at = ride.arrived_at = None


def on_completed(ride: Ride, accepted: RideRequest) -> None:
    """Notifications for a completed trip, both linking to the review form (no commit)."""
    ride.trip_stage, ride.completed_at = "completed", local_now()
    notification_service.create_notification(
        accepted.passenger_id, "ride_completed",
        f"Your ride from {ride.origin} to {ride.destination} is complete. "
        f"How was it? Rate your driver, {ride.driver.name}.",
        link=links.review(ride.id))
    notification_service.create_notification(
        ride.driver_id, "ride_completed",
        f"The ride from {ride.origin} to {ride.destination} is complete. "
        f"How was it? Rate your passenger, {accepted.passenger.name}.",
        link=links.review(ride.id))


def trip_panel(ride: Ride, viewer: User | None) -> dict | None:
    """What the ride page shows about the trip, for the driver and the accepted passenger only."""
    if viewer is None or ride.status == "cancelled":
        return None
    accepted = _accepted(ride)
    if accepted is None:
        return None
    viewer_id = getattr(viewer, "id", None)
    if viewer_id not in (ride.driver_id, accepted.passenger_id):
        return None
    role = "driver" if viewer_id == ride.driver_id else "passenger"
    if role == "passenger" and ride.status == "open" and ride.trip_stage not in ("started", "completed") \
            and accepted.pickup_pin is None and accepted.pin_verified_at is None:
        ensure_pin(accepted)   # old accepted requests: make the PIN the first time the passenger looks
        db.session.commit()
    next_stage = NEXT_STAGE.get(ride.trip_stage) if ride.status == "open" else None
    locked = accepted.pin_attempts >= _max_attempts()
    return {
        "role": role,
        "stage": ride.trip_stage,
        "stage_label": STAGE_LABELS.get(ride.trip_stage, ride.trip_stage),
        "steps": [{"key": key, "label": STAGE_LABELS[key],
                   "done": _stage_index(ride.trip_stage) >= _stage_index(key)}
                  for key in ("en_route", "arrived", "started", "completed")],
        "next_stage": next_stage if role == "driver" else None,
        "next_label": ACTION_LABELS.get(next_stage) if role == "driver" else None,
        "needs_pin": role == "driver" and next_stage == "started",
        "pin_locked": locked,
        "pin_attempts_left": max(0, _max_attempts() - accepted.pin_attempts),
        "pin": accepted.pickup_pin if role == "passenger" and ride.status == "open" else None,
        "can_reset_pin": role == "passenger" and ride.status == "open" and ride.trip_stage not in ("started", "completed"),
    }


def _stage_index(stage) -> int:
    order = [None, "en_route", "arrived", "started", "completed"]
    return order.index(stage) if stage in order else 0
