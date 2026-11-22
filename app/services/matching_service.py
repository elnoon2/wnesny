"""Explainable matching. See CLAUDE.md, "Matching".

The score is a RECOMMENDATION score from 0 to 100: how well a ride fits what the passenger asked for and how much
the two people have in common. It is never a safety, trust or personality score.

Everything above `rank_rides` is PURE: plain values in, plain values out. No database, network or session.
"""

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from app.models import EDUCATION_VISIBILITIES

FACTORS = ("interests", "route", "education", "conversation")
PUBLIC_EDUCATION = EDUCATION_VISIBILITIES[0]  # "public": the only setting that lets education influence matching
DEFAULT_CHAT_MATRIX = {"same": 1.0, "talkative_quiet": 0.2, "depends": 0.7}
EARTH_RADIUS_M = 6_371_000
MIN_TOKEN_LENGTH = 3
# Shown instead of reasons when there is little to say. Which one depends on the PASSENGER's own profile:
# only ask people to complete their profile when something is actually missing from it.
LOW_SCORE_SENTENCE = "Add your interests and preferences to your profile to get better recommendations."
WEAK_MATCH_SENTENCE = "This ride is not a close match for your interests, preferences or search."
# The driver's view of an instant request (the passenger's own profile is not the driver's to complete).
DRIVER_WEAK_MATCH_SENTENCE = "This request is not a close match for your interests, preferences or route."
VIEWERS = ("passenger", "driver")


# ---- Factor scores (each returns a number in [0, 1] or None when there is no usable data) ----------


def interests_score(a, b) -> float | None:
    """Jaccard similarity of two collections of interest names."""
    a, b = {str(x).casefold() for x in a or ()}, {str(x).casefold() for x in b or ()}
    if not a or not b:
        return None
    return len(a & b) / len(a | b)


def chat_score(p1: str | None, p2: str | None, matrix: dict | None = None) -> float | None:
    if not p1 or not p2:
        return None
    matrix = matrix or DEFAULT_CHAT_MATRIX
    if p1 == p2:
        return matrix["same"]
    if "depends" in (p1, p2):
        return matrix["depends"]
    return matrix["talkative_quiet"]


def time_score(ride_time: datetime, wanted_time, window_min: int) -> float | None:
    """1 at the wanted time, falling linearly to 0 at the edge of the window. None without a wanted time."""
    if wanted_time is None or not isinstance(wanted_time, datetime):  # a date alone carries no time
        return None
    difference_min = abs((ride_time - wanted_time).total_seconds()) / 60
    return max(0.0, 1 - difference_min / window_min)


@dataclass(frozen=True)
class SpatialResult:
    score: float | None
    pickup_m: float | None = None
    dropoff_m: float | None = None
    wrong_direction: bool = False


def _project(lat, lng, lat0):
    """Equirectangular projection to metres around latitude lat0 (fine at city scale)."""
    x = math.radians(lng) * math.cos(math.radians(lat0)) * EARTH_RADIUS_M
    y = math.radians(lat) * EARTH_RADIUS_M
    return x, y


def distance_m(a, b) -> float:
    """Straight-line distance in metres between two (lat, lng) points (equirectangular, fine at city scale)."""
    lat0 = (a[0] + b[0]) / 2
    ax, ay = _project(a[0], a[1], lat0)
    bx, by = _project(b[0], b[1], lat0)
    return math.hypot(ax - bx, ay - by)


def _nearest_on_route(route_points, point) -> tuple[float, float]:
    """(distance in metres from point to the route, position of that nearest spot along the route in metres)."""
    lat0 = point[0]
    px, py = _project(point[0], point[1], lat0)
    projected = [_project(lat, lng, lat0) for lat, lng in route_points]
    best_distance, best_position, walked = math.inf, 0.0, 0.0
    for (ax, ay), (bx, by) in zip(projected, projected[1:]):
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
        cx, cy = ax + t * dx, ay + t * dy
        distance = math.hypot(px - cx, py - cy)
        length = math.sqrt(length_sq)
        if distance < best_distance:
            best_distance, best_position = distance, walked + t * length
        walked += length
    return best_distance, best_position


def spatial_score(route_points, pickup, dropoff, max_detour_m: float) -> SpatialResult | None:
    """How close the passenger's points are to the driver's route (the lower of the two).

    None when the ride has no route or the passenger gave no coordinates. A pickup that comes after the
    drop-off along the route is reported as wrong_direction (a hard filter in rank_rides).
    """
    if not route_points or len(route_points) < 2 or (pickup is None and dropoff is None):
        return None

    def closeness(distance):
        return max(0.0, 1 - distance / max_detour_m)

    pickup_m = dropoff_m = None
    scores = []
    positions = {}
    for name, point in (("pickup", pickup), ("dropoff", dropoff)):
        if point is None:
            continue
        distance, position = _nearest_on_route(route_points, point)
        positions[name] = position
        scores.append(closeness(distance))
        if name == "pickup":
            pickup_m = distance
        else:
            dropoff_m = distance
    if "pickup" in positions and "dropoff" in positions and positions["pickup"] > positions["dropoff"]:
        return SpatialResult(None, pickup_m, dropoff_m, wrong_direction=True)
    return SpatialResult(min(scores), pickup_m, dropoff_m)


def _tokens(text: str | None) -> set[str]:
    words = re.sub(r"[^\w\s]", " ", (text or "").casefold()).split()
    return {w for w in words if len(w) >= MIN_TOKEN_LENGTH}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def text_route_score(wanted_origin, wanted_dest, ride_origin, ride_dest) -> float | None:
    """Fallback without coordinates: word overlap of the typed places with the ride's places (average of sides)."""
    parts = []
    for wanted, actual in ((wanted_origin, ride_origin), (wanted_dest, ride_dest)):
        wanted_tokens = _tokens(wanted)
        if wanted_tokens:
            parts.append(_jaccard(wanted_tokens, _tokens(actual)))
    return sum(parts) / len(parts) if parts else None


def route_score(spatial: SpatialResult | None, text: float | None, time: float | None, split: float) -> float | None:
    """R = split * place + (1 - split) * time when both exist, else whichever exists."""
    place = spatial.score if spatial is not None and spatial.score is not None else text
    if place is not None and time is not None:
        return split * place + (1 - split) * time
    return place if place is not None else time


def _norm(value) -> str:
    return " ".join(str(value or "").casefold().split())


def education_score(user_a, user_b) -> float | None:
    """Used only when BOTH users chose the public education setting and both have education info."""
    for user in (user_a, user_b):
        if getattr(user, "education_visibility", None) != PUBLIC_EDUCATION:
            return None
        if not any(_norm(getattr(user, f, None)) for f in ("education_level", "institution", "field_of_study")):
            return None
    same = {f: bool(_norm(getattr(user_a, f, None))) and _norm(getattr(user_a, f, None)) == _norm(getattr(user_b, f, None))
            for f in ("education_level", "institution", "field_of_study")}
    if same["institution"] and same["field_of_study"]:
        return 1.0
    if same["field_of_study"]:
        return 0.7
    if same["institution"]:
        return 0.5
    if same["education_level"]:
        return 0.3
    return 0.0


# ---- Combining and explaining --------------------------------------------------------------------


def combine(scores: dict, weights: dict):
    """Weighted average over available factors, weights renormalised to sum to 1.

    Returns (score 0-100 as int, {factor: {score, weight_used, contribution}}) or None when nothing is available.
    """
    available = {f: s for f, s in scores.items() if s is not None and weights.get(f, 0) > 0}
    total_weight = sum(weights[f] for f in available)
    if not available or total_weight <= 0:
        return None
    breakdown = {}
    for factor, score in available.items():
        weight_used = weights[factor] / total_weight
        breakdown[factor] = {"score": score, "weight_used": weight_used, "contribution": score * weight_used * 100}
    # Round half up (Python's round() sends .5 to the even number), with a tiny epsilon against float noise.
    total = math.floor(sum(item["contribution"] for item in breakdown.values()) + 0.5 + 1e-9)
    return max(0, min(100, total)), breakdown


def _minutes_text(minutes: float) -> str:
    minutes = round(minutes)
    if minutes < 60:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def _km_text(meters: float) -> str:
    return f"{meters / 1000:.1f} km"


def _route_sentence(spatial, viewer: str) -> str | None:
    """Route sentence written for the viewer: the passenger reads "your pickup ... this route",
    the driver reads "the pickup ... your route". Same facts, same thresholds."""
    distances = [d for d in (spatial.pickup_m, spatial.dropoff_m) if d is not None]
    if spatial.score <= 0 or not distances:
        return None
    owner, route = ("Your", "this route") if viewer == "passenger" else ("The", "your route")
    which = "pickup" if spatial.pickup_m is not None else "drop-off"
    if max(distances) < 150:
        return f"{owner} pickup and drop-off are right on {route}." if len(distances) == 2 \
            else f"{owner} {which} is right on {route}."
    if len(distances) == 2:
        return f"{owner} pickup and drop-off are within about {_km_text(max(distances))} of {route}."
    return f"{owner} {which} is about {_km_text(distances[0])} from {route}."


def _time_sentence(difference: float, viewer: str) -> str:
    if viewer == "passenger":
        return "It departs at your preferred time." if difference < 1 \
            else f"It departs {_minutes_text(difference)} from your preferred time."
    return "It suits the passenger's preferred time." if difference < 1 \
        else f"Your departure is {_minutes_text(difference)} from the passenger's preferred time."


def _sentence(factor: str, item: dict, details: dict, viewer: str = "passenger") -> str | None:
    """A short positive sentence for a factor, or None when there is nothing worth saying.

    Route and time sentences depend on the viewer; interests, conversation and education stay neutral ("You ...").
    """
    if factor == "interests":
        shared = details.get("shared_interests") or []
        if not shared:
            return None
        if len(shared) == 1:
            return f"You share 1 interest: {shared[0]}."
        if len(shared) <= 4:
            return f"You share {len(shared)} interests: {', '.join(shared)}."
        return f"You share {len(shared)} interests, including {', '.join(shared[:3])}."
    if factor == "route":
        spatial = details.get("spatial")
        if spatial is not None and spatial.score is not None:
            return _route_sentence(spatial, viewer)
        if details.get("time_diff_min") is not None:
            return _time_sentence(details["time_diff_min"], viewer)
        if details.get("text_route") and item["score"] > 0:
            return "Its start and destination match the places you searched for." if viewer == "passenger" \
                else "The passenger's places match your start and destination."
        return None
    if factor == "conversation":
        if item["score"] < 1:
            return None
        return {"quiet": "You both prefer quiet rides.", "talkative": "You both enjoy chatting on the way.",
                "depends": "You are both flexible about chatting."}.get(details.get("chat_pref"))
    if factor == "education":
        return "You have a similar educational background." if item["score"] > 0 else None
    return None


def explanation_items(score: int | None, breakdown: dict | None, details: dict, max_reasons: int,
                      low_score: int, viewer: str = "passenger") -> list[tuple[str, str]]:
    """Like build_explanation, but each reason comes with its factor ("interests", "route", ..., or "profile")."""
    if viewer not in VIEWERS:
        raise ValueError(f"viewer must be one of {VIEWERS}")
    if breakdown is None or score is None or score < low_score:
        if viewer == "driver":
            return [("profile", DRIVER_WEAK_MATCH_SENTENCE)]
        return [("profile", LOW_SCORE_SENTENCE if details.get("profile_incomplete", True) else WEAK_MATCH_SENTENCE)]
    items = []
    for factor, item in sorted(breakdown.items(), key=lambda kv: kv[1]["contribution"], reverse=True):
        sentence = _sentence(factor, item, details, viewer)
        if sentence:
            items.append((factor, sentence))
        if len(items) == max_reasons:
            break
    # The time part is folded into the route factor; mention it too if there is room and it is not said yet.
    if len(items) < max_reasons and details.get("spatial") is not None and details.get("time_diff_min") is not None:
        items.append(("route", _time_sentence(details["time_diff_min"], viewer)))
    return items


def build_explanation(score: int | None, breakdown: dict | None, details: dict, max_reasons: int,
                      low_score: int, viewer: str = "passenger") -> list[str]:
    """Up to max_reasons plain-English reasons, strongest factors first, written for the viewer
    ("passenger" or "driver"). Never about safety, trust or personality."""
    return [sentence for _, sentence in explanation_items(score, breakdown, details, max_reasons, low_score, viewer)]


@dataclass
class MatchQuery:
    """What the passenger is looking for. Every field is optional."""
    origin_text: str = ""
    dest_text: str = ""
    day: date | None = None
    wanted_time: datetime | None = None
    pickup: tuple[float, float] | None = None
    dropoff: tuple[float, float] | None = None


@dataclass
class MatchConfig:
    weights: dict
    split: float = 0.75
    max_detour_m: float = 3000
    time_window_min: int = 120
    max_reasons: int = 3
    low_score: int = 35
    chat_matrix: dict = field(default_factory=lambda: dict(DEFAULT_CHAT_MATRIX))

    @classmethod
    def from_app(cls, config) -> "MatchConfig":
        return cls(weights=dict(config["MATCH_WEIGHTS"]), split=config["MATCH_ROUTE_TIME_SPLIT"],
                   max_detour_m=config["MATCH_MAX_DETOUR_M"], time_window_min=config["MATCH_TIME_WINDOW_MIN"],
                   max_reasons=config["MATCH_MAX_REASONS"], low_score=config["MATCH_LOW_SCORE"],
                   chat_matrix=dict(config["MATCH_CHAT_MATRIX"]))


def hard_filter_reason(ride_time: datetime, route_points, query: MatchQuery, cfg: MatchConfig) -> str | None:
    """The matching hard filters (pure). Returns why the ride is filtered out, or None if it passes."""
    if isinstance(query.wanted_time, datetime):
        if abs((ride_time - query.wanted_time).total_seconds()) / 60 > cfg.time_window_min:
            return "outside time window"
    spatial = spatial_score(route_points, query.pickup, query.dropoff, cfg.max_detour_m)
    if spatial is not None and spatial.wrong_direction:
        return "wrong direction"
    return None


def passes_hard_filters(ride_time: datetime, route_points, query: MatchQuery, cfg: MatchConfig) -> bool:
    return hard_filter_reason(ride_time, route_points, query, cfg) is None


def factor_scores(passenger, passenger_interests, ride, driver_interests, route_points, query: MatchQuery,
                  cfg: MatchConfig) -> tuple[dict, dict]:
    """The four factor scores and the details used by the explanation (pure).

    details["route_parts"] keeps the place and time parts so callers can recombine the route factor
    with a different split without recomputing distances.
    """
    time = time_score(ride.departure_time, query.wanted_time, cfg.time_window_min)
    spatial = spatial_score(route_points, query.pickup, query.dropoff, cfg.max_detour_m)
    text = None if spatial is not None else text_route_score(query.origin_text, query.dest_text,
                                                              ride.origin, ride.destination)
    driver = ride.driver
    scores = {
        "interests": interests_score(passenger_interests, driver_interests),
        "route": route_score(spatial, text, time, cfg.split),
        "education": education_score(passenger, driver),
        "conversation": chat_score(passenger.conversation_preference, driver.conversation_preference, cfg.chat_matrix),
    }
    shared = sorted({i for i in driver_interests if i.casefold() in {p.casefold() for p in passenger_interests}},
                    key=str.casefold)
    details = {
        "shared_interests": shared,
        "spatial": spatial,
        "text_route": text is not None,
        "time_diff_min": (abs((ride.departure_time - query.wanted_time).total_seconds()) / 60
                          if time is not None else None),
        "chat_pref": passenger.conversation_preference if passenger.conversation_preference
                     == driver.conversation_preference else None,
        "profile_incomplete": not passenger_interests or not passenger.conversation_preference,
        "route_parts": {"spatial": spatial, "text": text, "time": time},
    }
    return scores, details


def score_ride(passenger, passenger_interests, ride, driver_interests, route_points, query: MatchQuery,
               cfg: MatchConfig, viewer: str = "passenger") -> dict:
    """Score one ride (pure). Returns {"score", "breakdown", "reasons", "filtered_out": None | reason}.

    `viewer` only changes how the reasons are worded, never the score."""
    reason = hard_filter_reason(ride.departure_time, route_points, query, cfg)
    if reason:
        return {"filtered_out": reason}
    scores, details = factor_scores(passenger, passenger_interests, ride, driver_interests, route_points, query, cfg)
    combined = combine(scores, cfg.weights)
    score, breakdown = combined if combined else (None, None)
    items = explanation_items(score, breakdown, details, cfg.max_reasons, cfg.low_score, viewer)
    return {"score": score, "breakdown": breakdown, "reasons": [sentence for _, sentence in items],
            "reason_items": items, "shared_interests": details["shared_interests"], "filtered_out": None}


def ranking_key(score: int | None, departure_time: datetime, ride_id: int) -> tuple:
    """Sort order for results: highest score first, rides without a score last, then soonest departure."""
    return (score is None, -(score or 0), departure_time, ride_id)


# ---- Database-aware ranking ----------------------------------------------------------------------


def rank_rides(passenger, rides, query: MatchQuery, cfg: MatchConfig | None = None) -> list[dict]:
    """Apply the matching hard filters (time window, wrong direction), score and sort.

    Expects candidates from ride_service.search_rides(), which already applies the base rules (open, future,
    not full, not the passenger's own ride). Loads drivers and interests in a fixed number of queries.
    """
    from flask import current_app
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.extensions import db
    from app.models import User
    from app.services import ride_service

    cfg = cfg or MatchConfig.from_app(current_app.config)
    rides = list(rides)
    driver_ids = {ride.driver_id for ride in rides} | {passenger.id}
    users = {u.id: u for u in db.session.scalars(
        select(User).where(User.id.in_(driver_ids)).options(selectinload(User.interests))
    )}
    passenger_interests = [i.name for i in users[passenger.id].interests]

    results = []
    for ride in rides:
        driver = users[ride.driver_id]
        outcome = score_ride(users[passenger.id], passenger_interests, ride, [i.name for i in driver.interests],
                             ride_service.route_points(ride), query, cfg)
        if outcome["filtered_out"]:
            continue
        results.append({"ride": ride, "score": outcome["score"], "reasons": outcome["reasons"],
                        "reason_items": outcome["reason_items"], "shared_interests": outcome["shared_interests"],
                        "breakdown": outcome["breakdown"]})
    results.sort(key=lambda r: ranking_key(r["score"], r["ride"].departure_time, r["ride"].id))
    return results


def score_instant_pair(passenger, ride, pickup, dropoff, viewer: str = "passenger",
                       cfg: MatchConfig | None = None) -> dict:
    """The match between one passenger and one instant ride: {"score": int | None, "reasons": [str]}.

    The SAME pure path as rank_rides (score_ride with a MatchQuery of the pickup and drop-off and no preferred time,
    so the time factor is skipped). Only the wording of the reasons depends on `viewer`.
    A pair the hard filters would drop (wrong direction) has no score and no reasons.
    """
    from flask import current_app

    from app.services import ride_service

    cfg = cfg or MatchConfig.from_app(current_app.config)
    query = MatchQuery(pickup=tuple(pickup) if pickup else None, dropoff=tuple(dropoff) if dropoff else None)
    outcome = score_ride(passenger, [i.name for i in passenger.interests], ride,
                         [i.name for i in ride.driver.interests], ride_service.route_points(ride), query, cfg, viewer)
    if outcome["filtered_out"]:
        return {"score": None, "reasons": []}
    return {"score": outcome["score"], "reasons": outcome["reasons"]}
