"""The site's matching: the AI constraints decide which rides are possible, Naive Bayes ranks them.

This is the only matching code the site uses. It turns database rows into the plain values of app/ai/ and back:
- app.ai.constraints.check_all: hard rules (open, seat, own ride, blocks, same-gender rule, supported places, distinct
  points, direction, detour <= 10 model minutes, pickup within 15 minutes of the wanted time, no overlapping trips);
- app.ai.naive_bayes.predict: the match percentage = the model's expected probability of a good trip, with reasons.

Without map points (pickup and drop-off) nothing can be checked or ranked: the search then lists rides without a
percentage and asks for the points. Missing profile information is skipped by the model, never counted against
anyone.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Optional

from flask import current_app
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.ai import constraints as c
from app.ai import naive_bayes as nb
from app.ai.travel_time import TravelTimeModel
from app.extensions import db
from app.models import Block, Ride, RideRequest, User
from app.services import pricing

PUBLIC = "public"
NEEDS_POINTS_MESSAGE = "Choose your pickup and drop-off on the map to see which rides fit and how well they match."
# Ride now: the driver sets off at once, and must reach the pickup within this many model minutes.
INSTANT_MAX_PICKUP_MIN = 15
RIDE_WITHOUT_POINTS = "This ride has no start or destination on the map, so it cannot be matched."
VARIABLE_FACTOR = {"shared_interest_count": "interests", "jaccard": "interests", "conversation_pair": "conversation",
                   "education_match": "education", "detour_min": "route", "arrival_gap_abs_min": "route",
                   "arrival_gap_min": "route", "peak_flag": "route", "ride_distance_km": "route"}


@dataclass
class SearchQuery:
    """What a passenger searches for. Every field is optional; ranking needs both points."""

    origin_text: str = ""
    dest_text: str = ""
    day: Optional[date] = None
    wanted_time: Optional[datetime] = None
    pickup: Optional[tuple] = None
    dropoff: Optional[tuple] = None

    def has_points(self) -> bool:
        return self.pickup is not None and self.dropoff is not None


# ---- The two models (loaded once per process; both are read-only files) ------------------------------------------


@lru_cache(maxsize=1)
def travel_model() -> TravelTimeModel:
    return TravelTimeModel.for_site()  # v3: v2 plus the other Cairo and Giza areas


@lru_cache(maxsize=1)
def coverage() -> dict:
    """The supported area for the maps: every stored point and the snap limit. Plain numbers only (no names)."""
    return {"radiusKm": c.DEFAULT_MAX_SNAP_KM,
            "points": [[p.lat, p.lng] for p in travel_model().points]}


@lru_cache(maxsize=1)
def model_params() -> dict:
    return nb.load_params()


# ---- From database rows to plain values ---------------------------------------------------------------------------


def point(lat, lng) -> Optional[tuple]:
    return None if lat is None or lng is None else (lat, lng)


def effective_conversation(ride: Ride) -> Optional[str]:
    """The ride's own conversation style if the driver set one, otherwise the driver's profile preference."""
    return ride.conversation_style or ride.driver.conversation_preference


def ride_interest_names(ride: Ride) -> list[str]:
    """The driver's interests plus the ride's preferred interests, without duplicates (case-insensitive)."""
    seen, names = set(), []
    for interest in list(ride.driver.interests) + list(ride.preferred_interests):
        if interest.name.casefold() not in seen:
            seen.add(interest.name.casefold())
            names.append(interest.name)
    return names


def trip_interval(ride: Ride, request: Optional[RideRequest]) -> tuple:
    """How long a confirmed trip keeps its driver busy: departure to arrival at the destination through the
    passenger's points when they are known and supported, otherwise the ride's own duration (or 1 hour)."""
    if request is not None and request.pickup_lat is not None and request.dropoff_lat is not None:
        plan = plan_for(offer_shape(ride), point(request.pickup_lat, request.pickup_lng),
                        point(request.dropoff_lat, request.dropoff_lng))
        if plan is not None:
            return c.driver_interval(plan, offer_shape(ride))
    seconds = ride.duration_s or 3600
    return ride.departure_time, ride.departure_time + timedelta(seconds=seconds)


def rider_interval_of(ride: Ride, request: RideRequest) -> tuple:
    """When an accepted passenger is in (or waiting for) the car: pickup to drop-off when known, else the whole trip."""
    if request.pickup_lat is not None and request.dropoff_lat is not None:
        plan = plan_for(offer_shape(ride), point(request.pickup_lat, request.pickup_lng),
                        point(request.dropoff_lat, request.dropoff_lng))
        if plan is not None:
            arrival = ride.departure_time + timedelta(minutes=plan.ab_min)
            return arrival, arrival + timedelta(minutes=plan.bc_min)
    return trip_interval(ride, request)


def confirmed_trips(user_id: int, as_driver: bool, exclude_ride_id: Optional[int]) -> tuple:
    """The busy intervals of a person's accepted trips on open rides (as driver or as passenger), except one ride."""
    query = select(RideRequest).join(Ride).where(RideRequest.status == "accepted", Ride.status == "open")
    query = query.where(Ride.driver_id == user_id) if as_driver else query.where(RideRequest.passenger_id == user_id)
    if exclude_ride_id is not None:
        query = query.where(Ride.id != exclude_ride_id)
    requests = db.session.scalars(query).all()
    return tuple(trip_interval(r.ride, r) if as_driver else rider_interval_of(r.ride, r) for r in requests)


def offer_shape(ride: Ride, now: Optional[datetime] = None) -> c.RideOffer:
    """The ride as constraints see it. A Ride now ride starts at the driver's live position, now."""
    if ride.mode == "instant":
        origin, departure = point(ride.current_lat, ride.current_lng), now or ride.departure_time
    else:
        origin, departure = point(ride.origin_lat, ride.origin_lng), ride.departure_time
    return c.RideOffer(id=ride.id, driver_id=ride.driver_id, origin=origin,
                       destination=point(ride.destination_lat, ride.destination_lng), departure=departure,
                       driver_gender=ride.driver.gender, driver_same_gender_only=bool(ride.driver.same_gender_only))


def full_offer(ride: Ride, now: datetime) -> c.RideOffer:
    """offer_shape plus the facts that need the database: open, seat free, the driver's other confirmed trips."""
    shape = offer_shape(ride, now)
    seat_free = db.session.scalar(select(RideRequest.id).where(
        RideRequest.ride_id == ride.id, RideRequest.status == "accepted").limit(1)) is None
    return replace(shape, is_open=ride.status == "open", seat_free=seat_free,
                   driver_busy=confirmed_trips(ride.driver_id, True, ride.id))


def rider_request(passenger: User, pickup: tuple, dropoff: tuple, wanted: Optional[datetime],
                  exclude_ride_id: Optional[int] = None) -> c.RideRequest:
    return c.RideRequest(rider_id=passenger.id, pickup=pickup, dropoff=dropoff, wanted=wanted,
                         rider_gender=passenger.gender, rider_same_gender_only=bool(passenger.same_gender_only),
                         rider_busy=confirmed_trips(passenger.id, False, exclude_ride_id))


def plan_for(offer: c.RideOffer, pickup: tuple, dropoff: tuple) -> Optional[c.TripPlan]:
    """The snapped trip A -> B -> C -> D, or None when a point is missing or unsupported."""
    if None in (offer.origin, offer.destination, pickup, dropoff):
        return None
    request = c.RideRequest(rider_id=-1, pickup=pickup, dropoff=dropoff)
    return c.plan_trip(offer, request, travel_model(), c.Limits(now=offer.departure))[0]


def limits_for(ride: Ride, now: datetime) -> c.Limits:
    """For Ride now the trip starts this minute, so "has not left yet" is checked against a minute earlier."""
    return c.Limits(now=now - timedelta(minutes=1) if ride.mode == "instant" else now)


def blocked_pairs(passenger_id: int, driver_ids) -> frozenset:
    rows = db.session.execute(select(Block.blocker_id, Block.blocked_id).where(
        ((Block.blocker_id == passenger_id) & Block.blocked_id.in_(driver_ids))
        | ((Block.blocked_id == passenger_id) & Block.blocker_id.in_(driver_ids)))).all()
    return frozenset((a, b) for a, b in rows)


# ---- Evidence for the model ---------------------------------------------------------------------------------------


def conversation_pair(rider: Optional[str], driver: Optional[str]) -> Optional[str]:
    """The three cases the model knows: same preference, one says "depends", talkative with quiet."""
    if not rider or not driver:
        return None
    if rider == driver:
        return "same"
    return "one_depends" if "depends" in (rider, driver) else "talkative_quiet"


def normalised(text) -> str:
    return " ".join(str(text or "").casefold().split())


def education_match(passenger: User, driver: User) -> Optional[int]:
    """1 if the same field of study or the same institution; None (missing) unless BOTH made education public."""
    if passenger.education_visibility != PUBLIC or driver.education_visibility != PUBLIC:
        return None
    pairs = [(normalised(passenger.field_of_study), normalised(driver.field_of_study)),
             (normalised(passenger.institution), normalised(driver.institution))]
    known = [(a, b) for a, b in pairs if a and b]
    if not known:
        return None
    return int(any(a == b for a, b in known))


def evidence_for(passenger: User, passenger_interests: list, ride: Ride, report: c.FeasibilityReport,
                 plan: c.TripPlan, wanted: Optional[datetime]) -> tuple[dict, list]:
    """The model's evidence for one feasible pair, and the shared interest names (for the page).
    Anything unknown is None, so the model skips it."""
    driver_names = ride_interest_names(ride)
    mine = {n.casefold() for n in passenger_interests}
    shared = sorted((n for n in driver_names if n.casefold() in mine), key=str.casefold)
    evidence = {
        "shared_interest_count": len(shared) if passenger_interests and driver_names else None,
        "jaccard": (len(shared) / len(mine | {n.casefold() for n in driver_names})
                    if passenger_interests and driver_names else None),
        "detour_min": report.detour_min,
        "arrival_gap_min": report.gap_min,
        "arrival_gap_abs_min": None if wanted is None else abs(report.gap_min),
        "peak_flag": int(pricing.is_peak(report.arrival, current_app.config["PRICING"])),
        "conversation_pair": conversation_pair(passenger.conversation_preference, effective_conversation(ride)),
        "education_match": education_match(passenger, ride.driver),
        "ride_distance_km": travel_model().km(plan.b_id, plan.c_id),
    }
    return evidence, shared


def reason_items(prediction: nb.Prediction, params: dict) -> list[tuple]:
    """(factor, sentence) pairs, in the same order as prediction.reasons (the clearly positive or negative ones)."""
    clear = [item for item in prediction.contributions if abs(item.log_odds) > params["explanation_threshold"]]
    return [(VARIABLE_FACTOR.get(item.variable, "profile"), sentence)
            for item, sentence in zip(clear, prediction.reasons)]


def scored(ride: Ride, passenger: User, passenger_interests: list, report: c.FeasibilityReport,
           plan: c.TripPlan, wanted: Optional[datetime]) -> dict:
    params = model_params()
    evidence, shared = evidence_for(passenger, passenger_interests, ride, report, plan, wanted)
    prediction = nb.predict(params, evidence)
    return {"ride": ride, "score": nb.match_percentage(prediction), "probability": prediction.probability,
            "reasons": list(prediction.reasons), "reason_items": reason_items(prediction, params),
            "shared_interests": shared, "contributions": prediction.contributions, "report": report,
            "pickup_at": report.arrival, "detour_min": report.detour_min}


# ---- What the site calls ------------------------------------------------------------------------------------------


def check_pair(ride: Ride, passenger: User, pickup: tuple, dropoff: tuple, wanted: Optional[datetime], now: datetime):
    """(report, plan, first failed constraint or None) for one ride and one passenger's points."""
    offer = full_offer(ride, now)
    if None in (offer.origin, offer.destination):
        return None, None, c.ConstraintResult("locations_supported", False, None, None, RIDE_WITHOUT_POINTS)
    if None in (pickup, dropoff):
        return None, None, c.ConstraintResult("locations_supported", False, None, None, NEEDS_POINTS_MESSAGE)
    request = rider_request(passenger, pickup, dropoff, wanted, exclude_ride_id=ride.id)
    blocked = blocked_pairs(passenger.id, [ride.driver_id])
    report = c.check_all(offer, request, travel_model(), limits_for(ride, now), blocked)
    plan = plan_for(offer, pickup, dropoff)
    failed = next((r for r in report.results if r.checked and not r.satisfied), None)
    if failed is None and ride.mode == "instant" and plan is not None and plan.ab_min > INSTANT_MAX_PICKUP_MIN:
        failed = c.ConstraintResult("instant_pickup_time", False, plan.ab_min, INSTANT_MAX_PICKUP_MIN,
                                    f"The driver is about {round(plan.ab_min)} minutes away; the limit for Ride now "
                                    f"is {INSTANT_MAX_PICKUP_MIN}.")
    return report, plan, failed


def rank_rides(passenger: User, rides, query: SearchQuery, now: datetime) -> list[dict]:
    """Feasible rides only, best match first (ties: earlier departure, then ride id). Without both points: every
    ride, soonest first, with no percentage (score None)."""
    rides = list(rides)
    passenger = db.session.scalars(select(User).where(User.id == passenger.id)
                                   .options(selectinload(User.interests))).one()
    names = [i.name for i in passenger.interests]
    if not query.has_points():
        # Unranked: no percentage, no reasons. Shared interests are a plain fact about the two profiles.
        mine = {n.casefold() for n in names}
        return [{"ride": r, "score": None, "reasons": [], "reason_items": [],
                 "shared_interests": sorted(n for n in ride_interest_names(r) if n.casefold() in mine)} for r in rides]
    results = []
    for ride in rides:
        report, plan, failed = check_pair(ride, passenger, query.pickup, query.dropoff, query.wanted_time, now)
        if failed is None and plan is not None:
            results.append(scored(ride, passenger, names, report, plan, query.wanted_time))
    results.sort(key=lambda r: (-r["probability"], r["ride"].departure_time, r["ride"].id))
    return results


def rank_instant(passenger: User, rides, pickup: tuple, dropoff: tuple, now: datetime) -> list[dict]:
    """Ride now: online drivers whose trip passes every rule AND who reach the pickup within INSTANT_MAX_PICKUP_MIN,
    best match first (ties: shortest time to the pickup, then ride id)."""
    passenger = db.session.scalars(select(User).where(User.id == passenger.id)
                                   .options(selectinload(User.interests))).one()
    names = [i.name for i in passenger.interests]
    results = []
    for ride in rides:
        report, plan, failed = check_pair(ride, passenger, pickup, dropoff, None, now)
        if failed is None and plan is not None:
            results.append({**scored(ride, passenger, names, report, plan, None), "pickup_min": plan.ab_min})
    results.sort(key=lambda r: (-r["probability"], r["pickup_min"], r["ride"].id))
    return results


def score_existing(request: RideRequest, now: datetime) -> dict:
    """{score, reasons} of a request that already exists (shown to the driver and the passenger). It scores the pair
    as it stands, even when a rule would now refuse a NEW request (for example the seat is taken by this very request).
    score None when the points are missing or outside the supported area."""
    ride, passenger = request.ride, request.passenger
    pickup = point(request.pickup_lat, request.pickup_lng)
    dropoff = point(request.dropoff_lat, request.dropoff_lng)
    offer = offer_shape(ride, now)
    plan = plan_for(offer, pickup, dropoff)
    if plan is None:
        return {"score": None, "reasons": []}
    report = c.check_all(offer, c.RideRequest(rider_id=passenger.id, pickup=pickup, dropoff=dropoff), travel_model(),
                         limits_for(ride, now))
    result = scored(ride, passenger, [i.name for i in passenger.interests], report, plan, None)
    return {"score": result["score"], "reasons": result["reasons"]}


def overlap_problem(request: RideRequest) -> Optional[str]:
    """At accept time: does this trip overlap another CONFIRMED trip of the driver or of the passenger? Returns the
    plain reason, or None. Half-open intervals, so back-to-back trips are fine."""
    ride = request.ride
    driver_trip = trip_interval(ride, request)
    if any(c.intervals_overlap(driver_trip, busy) for busy in confirmed_trips(ride.driver_id, True, ride.id)):
        return "The driver already has a confirmed trip at that time."
    rider_trip = rider_interval_of(ride, request)
    if any(c.intervals_overlap(rider_trip, busy) for busy in confirmed_trips(request.passenger_id, False, ride.id)):
        return "This passenger already has a confirmed trip at that time."
    return None


def match_for(ride: Ride, passenger: User, pickup, dropoff, wanted: Optional[datetime], now: datetime) -> dict:
    """{score, reasons, ...} for one ride and one passenger's points, or score None when the points are missing,
    unsupported, or the pair breaks a rule (then "problem" holds the plain reason)."""
    empty = {"score": None, "reasons": [], "reason_items": [], "shared_interests": [], "problem": None}
    if pickup is None or dropoff is None:
        return {**empty, "problem": NEEDS_POINTS_MESSAGE}
    report, plan, failed = check_pair(ride, passenger, pickup, dropoff, wanted, now)
    if failed is not None or plan is None:
        return {**empty, "problem": failed.reason if failed else "These points are not supported."}
    return {**scored(ride, passenger, [i.name for i in passenger.interests], report, plan, wanted), "problem": None}
