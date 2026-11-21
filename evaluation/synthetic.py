"""Synthetic users, rides and passenger scenarios with an INDEPENDENT latent ground truth.

Standard library only (random), seeded, deterministic. Plain in-memory objects; no database.

Latent variables (hidden from the engine):
- each user belongs to one of K interest communities;
- each ride drives along one of a few straight "corridors" across a synthetic Cairo, in one direction;
- each passenger trip lies on a corridor, in a direction, with a perpendicular offset from it.

The engine only sees what the app would see: interest names, conversation preference, education (if public),
coordinates, route points and departure times. Ground truth is computed from the latent variables, never from
the engine's score, then randomly perturbed (label noise) to mimic human disagreement.
"""

import math
import random
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from app.services.matching_service import MatchQuery

CITY_CENTER = (30.0444, 31.2357)  # Cairo
CITY_HALF_SPAN_DEG = 0.12  # about 13 km in each direction
CORRIDORS = 8
GLOBAL_INTERESTS = [f"Topic {i:02d}" for i in range(1, 37)]
PREFERENCES = ("talkative", "quiet", "depends")
LEVELS = ("high_school", "diploma", "bachelor", "master", "phd")
INSTITUTIONS = [f"University {c}" for c in "ABCDEFGH"]
FIELDS = ("Computer Science", "Engineering", "Medicine", "Business", "Law", "Arts", "Pharmacy", "Architecture")
BASE_DAY = datetime(2030, 1, 7, 6, 0)


@dataclass
class SynUser:
    id: int
    community: int  # latent
    interests: list
    conversation_preference: str
    education_visibility: str
    education_level: str | None
    institution: str | None
    field_of_study: str | None
    home_area: str


@dataclass
class SynRide:
    id: int
    driver: SynUser
    corridor: int  # latent
    direction: int  # latent: +1 or -1 along the corridor
    lo: float  # latent: covered part of the corridor, as fractions 0..1
    hi: float
    route_points: list
    departure_time: datetime
    origin: str
    destination: str


@dataclass
class Scenario:
    id: int
    passenger: SynUser
    query: MatchQuery
    candidates: list  # SynRide objects, BEFORE the engine's hard filters
    labels: dict  # ride id -> graded relevance 0..3 after label noise
    clean_labels: dict  # ride id -> graded relevance before noise
    trip: dict = field(default_factory=dict)  # latent trip description


@dataclass
class Dataset:
    seed: int
    params: dict
    users: list
    rides: list
    scenarios: list


# ---- Geometry of the synthetic city --------------------------------------------------------------


def _corridors(rng: random.Random):
    """Straight lines between two points on the edge of the city box."""
    lat0, lng0 = CITY_CENTER
    span = CITY_HALF_SPAN_DEG

    def edge_point(side):
        t = rng.uniform(-span, span)
        return {0: (lat0 + span, lng0 + t), 1: (lat0 - span, lng0 + t),
                2: (lat0 + t, lng0 + span), 3: (lat0 + t, lng0 - span)}[side]

    lines = []
    for i in range(CORRIDORS):
        side_a = i % 4
        side_b = (side_a + rng.choice((1, 2, 3))) % 4
        lines.append((edge_point(side_a), edge_point(side_b)))
    return lines


def _point(line, frac, offset_m=0.0):
    (lat_a, lng_a), (lat_b, lng_b) = line
    lat = lat_a + frac * (lat_b - lat_a)
    lng = lng_a + frac * (lng_b - lng_a)
    if offset_m:
        # Unit normal to the corridor in metres, converted back to degrees.
        dx = (lng_b - lng_a) * math.cos(math.radians(lat))
        dy = lat_b - lat_a
        norm = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / norm, dx / norm
        lat += ny * offset_m / 111_320
        lng += nx * offset_m / (111_320 * math.cos(math.radians(lat)))
    return [round(lat, 5), round(lng, 5)]


def _area_name(corridor, frac):
    return f"Corridor {chr(65 + corridor)}, km {frac * 25:.0f}"


# ---- Generators ----------------------------------------------------------------------------------


def make_users(rng: random.Random, p: dict) -> list:
    communities = p["communities"]
    pools = [GLOBAL_INTERESTS[(c * 6) % len(GLOBAL_INTERESTS):(c * 6) % len(GLOBAL_INTERESTS) + 6]
             for c in range(communities)]
    users = []
    for uid in range(1, p["users"] + 1):
        community = rng.randrange(communities)
        wanted = rng.randint(3, 6)
        interests = []
        while len(interests) < wanted:
            pool = GLOBAL_INTERESTS if rng.random() < p["interest_noise"] else pools[community]
            choice = rng.choice(pool)
            if choice not in interests:
                interests.append(choice)
        roll = rng.random()
        if roll < p["education_missing_share"] / 2:
            visibility, has_info = rng.choice(("private", "matches")), True   # hidden
        elif roll < p["education_missing_share"]:
            visibility, has_info = "public", False                            # left empty
        else:
            visibility, has_info = "public", True
        favourite_institutions = (INSTITUTIONS[community % 8], INSTITUTIONS[(community + 1) % 8])
        users.append(SynUser(
            id=uid,
            community=community,
            interests=sorted(interests),
            conversation_preference=rng.choice(PREFERENCES),
            education_visibility=visibility,
            education_level=rng.choice(LEVELS) if has_info else None,
            institution=(rng.choice(favourite_institutions) if rng.random() < 0.6 else rng.choice(INSTITUTIONS))
            if has_info else None,
            field_of_study=(FIELDS[community % len(FIELDS)] if rng.random() < 0.5 else rng.choice(FIELDS))
            if has_info else None,
            home_area=f"Area {rng.randint(1, 20)}",
        ))
    return users


def make_rides(rng: random.Random, p: dict, users: list, lines) -> list:
    rides = []
    for rid in range(1, p["rides"] + 1):
        corridor = rng.randrange(len(lines))
        direction = rng.choice((1, -1))
        lo = rng.uniform(0.0, 0.5)
        hi = rng.uniform(lo + 0.3, 1.0)
        start, end = (lo, hi) if direction == 1 else (hi, lo)
        route = [_point(lines[corridor], start + (end - start) * k / 5, rng.uniform(-60, 60) if 0 < k < 5 else 0)
                 for k in range(6)]
        departure = BASE_DAY + timedelta(minutes=5 * rng.randrange(0, 14 * 12))
        rides.append(SynRide(rid, rng.choice(users), corridor, direction, lo, hi, route, departure,
                             _area_name(corridor, start), _area_name(corridor, end)))
    return rides


def true_grade(passenger: SynUser, ride: SynRide, trip: dict, p: dict) -> int:
    """Graded relevance from LATENT variables only (never from the engine).

    3 = same community, usable route and good time; 2 = usable route and good time, other community;
    1 = same community but weak route or time; 0 = otherwise.
    """
    same_community = ride.driver.community == passenger.community
    usable_route = (ride.corridor == trip["corridor"] and ride.direction == trip["direction"]
                    and ride.lo <= trip["lo"] and ride.hi >= trip["hi"]
                    and max(abs(trip["pickup_offset_m"]), abs(trip["dropoff_offset_m"])) <= p["usable_offset_m"])
    good_time = abs((ride.departure_time - trip["wanted_time"]).total_seconds()) / 60 <= p["good_time_gap_min"]
    if same_community and usable_route and good_time:
        return 3
    if usable_route and good_time:
        return 2
    if same_community:
        return 1
    return 0


def _noisy(rng: random.Random, grade: int, noise: float) -> int:
    if rng.random() < noise:
        return rng.choice([g for g in (0, 1, 2, 3) if g != grade])
    return grade


def make_scenarios(rng: random.Random, p: dict, users: list, rides: list, lines) -> list:
    by_corridor = {}
    for ride in rides:
        by_corridor.setdefault(ride.corridor, []).append(ride)
    scenarios = []
    for sid in range(1, p["scenarios"] + 1):
        anchor = rng.choice(rides)  # the trip is built so that at least this ride can serve it
        passenger = rng.choice([u for u in users if u.id != anchor.driver.id])
        a = rng.uniform(anchor.lo, anchor.lo + (anchor.hi - anchor.lo) * 0.4)
        b = rng.uniform(anchor.hi - (anchor.hi - anchor.lo) * 0.4, anchor.hi)
        pickup_frac, dropoff_frac = (a, b) if anchor.direction == 1 else (b, a)
        far = rng.random() < 0.2
        offsets = [rng.uniform(1000, 3000) * rng.choice((1, -1)) if far else rng.uniform(-600, 600) for _ in range(2)]
        wanted_time = anchor.departure_time + timedelta(minutes=rng.randint(-30, 30))
        trip = {"corridor": anchor.corridor, "direction": anchor.direction, "lo": min(a, b), "hi": max(a, b),
                "pickup_offset_m": offsets[0], "dropoff_offset_m": offsets[1], "wanted_time": wanted_time}

        # Same-corridor rides compete on route (same direction) or exercise the direction filter (opposite).
        # They are taken from inside the time window so the time filter is exercised only by the one ride below.
        same_line = [r for r in by_corridor[anchor.corridor] if r.id != anchor.id and r.driver.id != passenger.id
                     and abs((r.departure_time - wanted_time).total_seconds()) <= 2 * 3600]
        same_dir = [r for r in same_line if r.direction == anchor.direction]
        opposite = [r for r in same_line if r.direction != anchor.direction]
        rng.shuffle(same_dir)
        rng.shuffle(opposite)
        chosen = [anchor] + same_dir[:4] + opposite[:2]
        chosen_ids = {r.id for r in chosen}
        out_of_window = [r for r in rides if abs((r.departure_time - wanted_time).total_seconds()) > 3 * 3600
                         and r.id not in chosen_ids and r.driver.id != passenger.id]
        if out_of_window:
            extra = rng.choice(out_of_window)
            chosen.append(extra)
            chosen_ids.add(extra.id)
        # Fill the rest with rides that pass the time filter: the candidate set should mostly be rides the
        # engine has to RANK, with only the few deliberate failures above for the hard filters to remove.
        others = [r for r in rides if r.id not in chosen_ids and r.driver.id != passenger.id
                  and abs((r.departure_time - wanted_time).total_seconds()) <= 2 * 3600]
        rng.shuffle(others)
        chosen += others[: max(0, p["candidates_per_scenario"] - len(chosen))]

        clean = {r.id: true_grade(passenger, r, trip, p) for r in chosen}
        labels = {rid: _noisy(rng, grade, p["label_noise"]) for rid, grade in sorted(clean.items())}
        query = MatchQuery(
            wanted_time=wanted_time,
            pickup=tuple(_point(lines[anchor.corridor], pickup_frac, offsets[0])),
            dropoff=tuple(_point(lines[anchor.corridor], dropoff_frac, offsets[1])),
        )
        scenarios.append(Scenario(sid, passenger, query, chosen, labels, clean, trip))
    return scenarios


def generate(seed: int, params: dict) -> Dataset:
    rng = random.Random(seed)
    lines = _corridors(rng)
    users = make_users(rng, params)
    rides = make_rides(rng, params, users, lines)
    scenarios = make_scenarios(rng, params, users, rides, lines)
    return Dataset(seed, dict(params), users, rides, scenarios)


def hide_data(dataset: Dataset, share: float, seed: int) -> Dataset:
    """A copy where a share of users hide their education AND have no interests (observable data only).

    Latent communities, rides and labels are unchanged, so any metric drop shows lost signal, not a penalty.
    """
    rng = random.Random(seed)
    hidden_ids = {u.id for u in dataset.users if rng.random() < share}

    def hide(user):
        if user.id not in hidden_ids:
            return user
        return replace(user, interests=[], education_visibility="private")

    users = {u.id: hide(u) for u in dataset.users}
    rides = {r.id: replace(r, driver=users[r.driver.id]) for r in dataset.rides}
    scenarios = [replace(s, passenger=users[s.passenger.id], candidates=[rides[r.id] for r in s.candidates])
                 for s in dataset.scenarios]
    return Dataset(dataset.seed, dict(dataset.params, hidden_share=share), list(users.values()),
                   list(rides.values()), scenarios)
