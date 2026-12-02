"""The hard constraints: can this rider share this driver's trip at all? Yes or no, with a reason.

Why: the CSP solver (next step) needs a domain of possible rides for every rider. A ride is in the domain only if
EVERY constraint here is satisfied. Each constraint is a small pure function, so it can be tested, explained and
reused alone.

Words used below (door to door, one seat per ride):
    A = the driver's origin, B = the rider's pickup, C = the rider's drop-off, D = the driver's destination.
    T(X, Y) = stored free-flow minutes from X to Y after snapping (app/ai/travel_time.py).
    detour  = T(A,B) + T(B,C) + T(C,D) - T(A,D)        extra driving minutes for the driver, never below 0
    arrival = departure + T(A,B)                         when the driver reaches the pickup
    gap     = arrival - wanted time                      signed minutes; positive means the driver is late

All minutes are FREE-FLOW model minutes, not real traffic. The limits (10 and 15) are in these units.

Order of the checks in check_all (cheap first, then the ones that need travel times):
    1 ride_is_open_and_future   2 seat_is_free   3 not_own_ride   4 not_blocked   5 gender_preference_ok
    6 locations_supported       7 pickup_dropoff_distinct   8 direction_valid   9 detour_within_limit
    10 arrival_time_ok          11 no_overlap_driver        12 no_overlap_rider
Constraints 7 to 12 need the four snapped points, so when 6 fails they are reported as "not checked".
Constraint 7 only compares two snapped ids, so it is the cheapest of them and runs first.

Nothing here reads the clock: "now" is passed in through Limits. No randomness, no network, no database.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from app.ai.travel_time import TravelTimeModel, unsupported_message

LatLng = tuple[float, float]          # (latitude, longitude) in degrees
Interval = tuple[datetime, datetime]  # half-open [start, end)

# Mirrors app/models/user.py GENDERS: self-declared, used only for the optional same-gender preference.
GENDERS = ("female", "male")

# Comparisons of minutes that come from adding floats: "equal to the limit passes" must not fail because of a
# rounding error in the 15th decimal. One millionth of a minute is far below anything that matters.
EPSILON_MIN = 1e-6

# The single place where the snap limit is set (Limits.max_snap_km uses it as its default). 1.5 km covers about three
# quarters of the populated areas with the 66 points, with the same typical error as 1.0 km (docs/ai/COVERAGE.md).
DEFAULT_MAX_SNAP_KM = 1.5

# Reason texts that must never reveal anything private about the other person.
NOT_AVAILABLE_REASON = "This ride is not available for this request."
NOT_CHECKED_REASON = "Not checked, because a location is not supported."


# ---- Plain input data ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RideOffer:
    """A driver's scheduled trip, as plain values (no database object).

    Gender fields mirror the app's users table: gender is "female", "male" or None (not set);
    same_gender_only is True when this person rides only with people of their own gender.
    """

    id: int
    driver_id: int
    origin: LatLng
    destination: LatLng
    departure: datetime
    is_open: bool = True
    seat_free: bool = True
    driver_gender: Optional[str] = None
    driver_same_gender_only: bool = False
    driver_busy: tuple[Interval, ...] = ()


@dataclass(frozen=True)
class RideRequest:
    """A rider's request, as plain values. wanted is None when the rider gave no time (then no time rule)."""

    rider_id: int
    pickup: LatLng
    dropoff: LatLng
    wanted: Optional[datetime] = None
    rider_gender: Optional[str] = None
    rider_same_gender_only: bool = False
    rider_busy: tuple[Interval, ...] = ()


@dataclass(frozen=True)
class Limits:
    """Every threshold in one place. `now` is given by the caller, so the result never depends on the clock.

    max_snap_km is the ONLY place the snap limit is set; the travel-time model takes it as an argument.
    """

    now: datetime
    max_detour_min: float = 10.0
    max_time_gap_min: float = 15.0
    max_snap_km: float = DEFAULT_MAX_SNAP_KM


@dataclass(frozen=True)
class ConstraintResult:
    """The answer of one constraint.

    value and limit are the numbers compared (None when there is no number, or when the number is private).
    reason is one plain English sentence. checked is False only when the constraint could not be evaluated
    (a location was unsupported); such a result is not counted as a violation of its own.
    """

    name: str
    satisfied: bool
    value: object = None
    limit: object = None
    reason: str = ""
    checked: bool = True


@dataclass(frozen=True)
class TripPlan:
    """The four snapped points and the travel times between them. Built once, used by constraints 7 to 11."""

    a_id: str
    b_id: str
    c_id: str
    d_id: str
    snap_km: dict
    ab_min: float
    bc_min: float
    cd_min: float
    ad_min: float
    ac_min: float
    cb_min: float
    bd_min: float

    def detour_min(self) -> float:
        """T(A,B) + T(B,C) + T(C,D) - T(A,D), never below 0 (a stored matrix can break the triangle rule)."""
        return max(0.0, self.ab_min + self.bc_min + self.cd_min - self.ad_min)

    def reverse_detour_min(self) -> float:
        """The detour of the wrong order A, C, B, D (drop-off before pickup), never below 0."""
        return max(0.0, self.ac_min + self.cb_min + self.bd_min - self.ad_min)

    def driver_trip_min(self) -> float:
        """How long the driver is busy with this rider on board or on the way: A to B to C to D."""
        return self.ab_min + self.bc_min + self.cd_min


@dataclass(frozen=True)
class FeasibilityReport:
    """Every constraint result (in the documented order) plus the numbers behind them."""

    feasible: bool
    results: tuple[ConstraintResult, ...]
    violated: tuple[str, ...]
    detour_min: Optional[float] = None
    arrival: Optional[datetime] = None
    gap_min: Optional[float] = None
    snap_km: dict = field(default_factory=dict)
    driver_trip_min: Optional[float] = None


# ---- Small helpers -------------------------------------------------------------------------------------------


def minutes_between(start: datetime, end: datetime) -> float:
    """Signed minutes from start to end."""
    return (end - start).total_seconds() / 60


def format_minutes(minutes: float) -> str:
    """Whole minutes when the value is whole, otherwise at most two decimals: "14", "10.01", "4.14".

    Two decimals, so a value just over a limit (10.01) never prints as the limit itself (10).
    """
    if abs(minutes - round(minutes)) < EPSILON_MIN:
        return f"{round(minutes)}"
    return f"{minutes:.2f}".rstrip("0").rstrip(".")


def after_minutes(moment: datetime, minutes: float) -> datetime:
    return moment + timedelta(minutes=minutes)


def intervals_overlap(first: Interval, second: Interval) -> bool:
    """Half-open intervals [s1, e1) and [s2, e2) overlap when s1 < e2 and s2 < e1.

    So touching intervals (one ends exactly when the other starts) do NOT overlap. An empty interval (start equal
    to end) overlaps nothing, because it contains no moment at all.
    """
    (s1, e1), (s2, e2) = first, second
    if s1 >= e1 or s2 >= e2:
        return False
    return s1 < e2 and s2 < e1


def driver_interval(plan: TripPlan, offer: RideOffer) -> Interval:
    """The driver is busy from departure until arriving at D: [departure, departure + T(A,B)+T(B,C)+T(C,D))."""
    return offer.departure, after_minutes(offer.departure, plan.driver_trip_min())


def rider_interval(plan: TripPlan, offer: RideOffer, request: "RideRequest") -> Interval:
    """The rider is busy from [min(wanted time, driver's arrival at B), arrival at C).

    Why the minimum: if the driver is early, the rider is in the car from the arrival; if the driver is late, the
    rider is already waiting at the pickup from the wanted time. Either way that time is taken. Without a wanted
    time, the interval starts at the arrival.
    """
    arrival_b = after_minutes(offer.departure, plan.ab_min)
    start = arrival_b if request.wanted is None else min(request.wanted, arrival_b)
    return start, after_minutes(arrival_b, plan.bc_min)


def _person_accepts(own_same_gender_only: bool, own_gender: Optional[str], other_gender: Optional[str]) -> bool:
    """Mirrors app/services/gender_service._accepts: does this person's OWN preference allow the other person?

    Without the preference, anyone is fine. With it, both genders must be set and equal; a person whose gender is
    not set never matches someone who has the preference on.
    """
    return not own_same_gender_only or (own_gender is not None and own_gender == other_gender)


# ---- The constraints -----------------------------------------------------------------------------------------


def ride_is_open_and_future(offer: RideOffer, limits: Limits) -> ConstraintResult:
    """1. Only an open ride that has not left yet can take a rider."""
    name = "ride_is_open_and_future"
    if not offer.is_open:
        return ConstraintResult(name, False, offer.is_open, True, "This ride is no longer open.")
    if offer.departure <= limits.now:
        return ConstraintResult(name, False, offer.departure, limits.now, "This ride has already departed.")
    return ConstraintResult(name, True, offer.departure, limits.now, "The ride is open and has not left yet.")


def seat_is_free(offer: RideOffer) -> ConstraintResult:
    """2. One seat per ride: a ride with an accepted rider is full."""
    name = "seat_is_free"
    if not offer.seat_free:
        return ConstraintResult(name, False, 0, 1, "This ride already has an accepted passenger.")
    return ConstraintResult(name, True, 1, 1, "The ride's seat is free.")


def not_own_ride(offer: RideOffer, request: RideRequest) -> ConstraintResult:
    """3. A driver cannot ride as a passenger in their own ride."""
    name = "not_own_ride"
    if offer.driver_id == request.rider_id:
        return ConstraintResult(name, False, reason="You cannot request your own ride.")
    return ConstraintResult(name, True, reason="The rider is not the driver.")


def not_blocked(offer: RideOffer, request: RideRequest, blocked: frozenset) -> ConstraintResult:
    """4. No pair where either person blocked the other. `blocked` holds (blocker_id, blocked_id) pairs.

    The reason never says who blocked whom (the app is silent about blocks too).
    """
    name = "not_blocked"
    pair = (offer.driver_id, request.rider_id)
    if pair in blocked or pair[::-1] in blocked:
        return ConstraintResult(name, False, reason=NOT_AVAILABLE_REASON)
    return ConstraintResult(name, True, reason="Neither person has blocked the other.")


def gender_preference_ok(driver_gender: Optional[str], driver_same_gender_only: bool,
                         rider_gender: Optional[str], rider_same_gender_only: bool) -> ConstraintResult:
    """5. The optional same-gender preference, exactly as app/services/gender_service.pair_allowed.

    The pair is allowed unless one of them has the preference on and the other is not of the same gender.
    Sensitive data: value and limit stay None, and the reason never mentions anyone's gender or preference.
    """
    name = "gender_preference_ok"
    allowed = (_person_accepts(driver_same_gender_only, driver_gender, rider_gender)
               and _person_accepts(rider_same_gender_only, rider_gender, driver_gender))
    if not allowed:
        return ConstraintResult(name, False, reason=NOT_AVAILABLE_REASON)
    return ConstraintResult(name, True, reason="Nothing rules out this pair.")


def plan_trip(offer: RideOffer, request: RideRequest, model: TravelTimeModel, limits: Limits):
    """Snap A, B, C, D and read the seven travel times the constraints need.

    Returns (plan, snap_km, None) when all four points are supported, or (None, snap_km, reason) when one is
    not. snap_km maps "A", "B", "C", "D" to the straight-line snap distance in km.
    """
    points = {"A": offer.origin, "B": request.pickup, "C": request.dropoff, "D": offer.destination}
    snaps = {label: model.nearest(lat, lng) for label, (lat, lng) in points.items()}
    snap_km = {label: snap.snap_km for label, snap in snaps.items()}
    for label in ("A", "B", "C", "D"):
        if snaps[label].snap_km > limits.max_snap_km:
            reason = unsupported_message(snaps[label].snap_km, limits.max_snap_km)
            return None, snap_km, f"{_point_name(label)}: {reason[0].lower()}{reason[1:]}"
    a, b, c, d = (snaps[label].point_id for label in ("A", "B", "C", "D"))
    plan = TripPlan(a_id=a, b_id=b, c_id=c, d_id=d, snap_km=snap_km,
                    ab_min=model.minutes(a, b), bc_min=model.minutes(b, c), cd_min=model.minutes(c, d),
                    ad_min=model.minutes(a, d), ac_min=model.minutes(a, c), cb_min=model.minutes(c, b),
                    bd_min=model.minutes(b, d))
    return plan, snap_km, None


def _point_name(label: str) -> str:
    return {"A": "The driver's start", "B": "The pickup", "C": "The drop-off", "D": "The driver's destination"}[label]


def locations_supported(snap_km: dict, unsupported_reason: Optional[str], limits: Limits) -> ConstraintResult:
    """6. All four points (A, B, C, D) are within max_snap_km of a stored point. Otherwise the request is refused:
    we have no travel times for that place, and we never guess."""
    name = "locations_supported"
    farthest = max(snap_km.values()) if snap_km else None
    if unsupported_reason is not None:
        return ConstraintResult(name, False, farthest, limits.max_snap_km, unsupported_reason)
    return ConstraintResult(name, True, farthest, limits.max_snap_km, "All four locations are supported.")


def pickup_dropoff_distinct(plan: TripPlan) -> ConstraintResult:
    """7. After snapping, the pickup and the drop-off must be different stored points.

    Why: if both snap to the same point, every travel time between them is 0, so the trip says nothing true about
    the ride (and the direction rule cannot tell the order apart).
    """
    name = "pickup_dropoff_distinct"
    if plan.b_id == plan.c_id:
        return ConstraintResult(name, False, plan.b_id, None, "Pickup and drop-off are too close together.")
    return ConstraintResult(name, True, plan.b_id, plan.c_id, "Pickup and drop-off are different places.")


def direction_valid(plan: TripPlan) -> ConstraintResult:
    """8. The order A, B, C, D (pickup before drop-off) must cost no more detour than the reverse order A, C, B, D.

    Tie rule: when both orders give the same detour (for example the pickup and drop-off snap to the same point),
    the requested order is valid, because it is not worse.
    """
    name = "direction_valid"
    forward, reverse = plan.detour_min(), plan.reverse_detour_min()
    if forward > reverse + EPSILON_MIN:
        return ConstraintResult(name, False, forward, reverse,
                                "The rider is travelling the opposite way to the driver.")
    return ConstraintResult(name, True, forward, reverse, "The rider travels the same way as the driver.")


def detour_within_limit(plan: TripPlan, limits: Limits) -> ConstraintResult:
    """9. detour = T(A,B) + T(B,C) + T(C,D) - T(A,D) <= max_detour_min. Equal to the limit passes."""
    name = "detour_within_limit"
    detour = plan.detour_min()
    if detour > limits.max_detour_min + EPSILON_MIN:
        return ConstraintResult(name, False, detour, limits.max_detour_min,
                                f"The driver would detour {format_minutes(detour)} minutes; the limit is "
                                f"{limits.max_detour_min:g}.")
    return ConstraintResult(name, True, detour, limits.max_detour_min,
                            f"The driver's detour is {format_minutes(detour)} minutes; "
                            f"the limit is {limits.max_detour_min:g}.")


def arrival_time_ok(plan: TripPlan, offer: RideOffer, request: RideRequest, limits: Limits) -> ConstraintResult:
    """10. The driver's arrival at the pickup (departure + T(A,B)) is within max_time_gap_min of the wanted time.

    value is the SIGNED gap in minutes (positive = the driver arrives after the wanted time). Equal to the limit
    passes. Without a wanted time there is nothing to compare, so the rule does not apply (no penalty).
    """
    name = "arrival_time_ok"
    arrival = after_minutes(offer.departure, plan.ab_min)
    if request.wanted is None:
        return ConstraintResult(name, True, None, limits.max_time_gap_min,
                                "No wanted time was given, so the time rule does not apply.")
    gap = minutes_between(request.wanted, arrival)
    if abs(gap) > limits.max_time_gap_min + EPSILON_MIN:
        when = "after" if gap > 0 else "before"
        return ConstraintResult(name, False, gap, limits.max_time_gap_min,
                                f"The driver would reach the pickup {format_minutes(abs(gap))} minutes {when} "
                                f"the wanted time; the limit is {limits.max_time_gap_min:g}.")
    return ConstraintResult(name, True, gap, limits.max_time_gap_min,
                            f"The driver reaches the pickup {format_minutes(abs(gap))} minutes from the wanted time.")


def no_overlap_driver(plan: TripPlan, offer: RideOffer) -> ConstraintResult:
    """11. The new trip [departure, end at D) must not overlap any confirmed booking of the driver."""
    name = "no_overlap_driver"
    new_trip = driver_interval(plan, offer)
    clashes = sum(1 for busy in offer.driver_busy if intervals_overlap(new_trip, busy))
    if clashes:
        return ConstraintResult(name, False, clashes, 0,
                                "The driver already has a confirmed trip at that time.")
    return ConstraintResult(name, True, 0, 0, "The driver has no other trip at that time.")


def no_overlap_rider(plan: TripPlan, offer: RideOffer, request: RideRequest) -> ConstraintResult:
    """12. The rider's busy time [min(wanted, arrival at B), arrival at C) must not overlap any confirmed booking of
    the rider."""
    name = "no_overlap_rider"
    in_car = rider_interval(plan, offer, request)
    clashes = sum(1 for busy in request.rider_busy if intervals_overlap(in_car, busy))
    if clashes:
        return ConstraintResult(name, False, clashes, 0, "You already have a confirmed trip at that time.")
    return ConstraintResult(name, True, 0, 0, "The rider has no other trip at that time.")


# ---- Running all of them -------------------------------------------------------------------------------------

TRAVEL_CONSTRAINTS = ("pickup_dropoff_distinct", "direction_valid", "detour_within_limit", "arrival_time_ok",
                      "no_overlap_driver", "no_overlap_rider")


def _cheap_results(offer: RideOffer, request: RideRequest, limits: Limits, blocked: frozenset):
    """Constraints 1 to 5, in order, one at a time (a generator, so first_violation can stop early)."""
    yield ride_is_open_and_future(offer, limits)
    yield seat_is_free(offer)
    yield not_own_ride(offer, request)
    yield not_blocked(offer, request, blocked)
    yield gender_preference_ok(offer.driver_gender, offer.driver_same_gender_only,
                               request.rider_gender, request.rider_same_gender_only)


def _travel_results(plan: TripPlan, offer: RideOffer, request: RideRequest, limits: Limits):
    """Constraints 7 to 11, in order."""
    yield pickup_dropoff_distinct(plan)
    yield direction_valid(plan)
    yield detour_within_limit(plan, limits)
    yield arrival_time_ok(plan, offer, request, limits)
    yield no_overlap_driver(plan, offer)
    yield no_overlap_rider(plan, offer, request)


def check_all(offer: RideOffer, request: RideRequest, model: TravelTimeModel, limits: Limits,
              blocked: frozenset = frozenset()) -> FeasibilityReport:
    """Run EVERY constraint (it does not stop at the first failure) and collect the numbers behind them.

    Used to explain a decision in full. For fast filtering use first_violation.
    """
    results = list(_cheap_results(offer, request, limits, blocked))
    plan, snap_km, unsupported = plan_trip(offer, request, model, limits)
    results.append(locations_supported(snap_km, unsupported, limits))
    if plan is None:
        results.extend(ConstraintResult(name, False, reason=NOT_CHECKED_REASON, checked=False)
                       for name in TRAVEL_CONSTRAINTS)
        derived = {}
    else:
        results.extend(_travel_results(plan, offer, request, limits))
        arrival = after_minutes(offer.departure, plan.ab_min)
        derived = {
            "detour_min": plan.detour_min(),
            "arrival": arrival,
            "gap_min": None if request.wanted is None else minutes_between(request.wanted, arrival),
            "driver_trip_min": plan.driver_trip_min(),
        }
    violated = tuple(r.name for r in results if r.checked and not r.satisfied)
    return FeasibilityReport(feasible=not violated and plan is not None, results=tuple(results),
                             violated=violated, snap_km=snap_km, **derived)


def first_violation(offer: RideOffer, request: RideRequest, model: TravelTimeModel, limits: Limits,
                    blocked: frozenset = frozenset()) -> Optional[ConstraintResult]:
    """The first failed constraint in the documented order, or None if the pair is feasible.

    Cheap checks run first and travel times are read only if they pass, so filtering many pairs stays fast.
    """
    for result in _cheap_results(offer, request, limits, blocked):
        if not result.satisfied:
            return result
    plan, snap_km, unsupported = plan_trip(offer, request, model, limits)
    if plan is None:
        return locations_supported(snap_km, unsupported, limits)
    for result in _travel_results(plan, offer, request, limits):
        if not result.satisfied:
            return result
    return None
