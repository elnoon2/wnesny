"""The simulated world: people, places, times, rides and requests. No outcome here (that is ai_lab/outcome.py).

Why a separate module: every function here answers "who and where", and every function in outcome.py answers "how
good would the trip be". Keeping them apart makes it easy to show that the outcome does not depend on how the world
was built, and that the matching engine's weights appear nowhere.

Randomness: every function takes a NumPy Generator made from the one seed (see generate.py), so the world is the
same on every run with the same seed.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from ai_lab.config import Config
from ai_lab.vocab import (CONVERSATION_PREFERENCES, EDUCATION_LEVELS, FIELDS_OF_STUDY, GENDERS, INSTITUTIONS,
                          INTERESTS)
from app.ai.travel_time import TravelTimeModel, haversine_km

EARTH_RADIUS_KM = 6371.0088
SPLITS = ("train", "validation", "test")


# ---- Interest communities -------------------------------------------------------------------------------------


def community_pools(cfg: Config) -> list[tuple[str, ...]]:
    """Community k likes 6 neighbouring interests of the app's list, starting at position 4k (pools overlap a
    little, as real tastes do). Fixed, not random, so it is easy to show on the board."""
    return [tuple(INTERESTS[(4 * k + j) % len(INTERESTS)] for j in range(cfg.community_pool_size))
            for k in range(cfg.n_communities)]


def draw_interests(rng: np.random.Generator, pool: tuple[str, ...], cfg: Config) -> tuple[str, ...]:
    """3 to 8 distinct interests: each pick comes from the community pool with probability 0.75, otherwise from
    the whole list. Returned in the app's order, so the text is stable."""
    wanted = int(rng.integers(cfg.min_interests, cfg.max_interests + 1))
    chosen: list[str] = []
    while len(chosen) < wanted:
        source = pool if rng.random() < cfg.from_community_share else INTERESTS
        name = source[int(rng.integers(len(source)))]
        if name not in chosen:
            chosen.append(name)
    return tuple(sorted(chosen, key=INTERESTS.index))


# ---- People ---------------------------------------------------------------------------------------------------


def assign_splits(rng: np.random.Generator, count: int, fractions: tuple) -> list[str]:
    """Shuffle the people, then cut the list at 60% and 80%. Done BEFORE any candidate is searched, so a person
    belongs to exactly one split."""
    order = rng.permutation(count)
    cut1 = round(fractions[0] * count)
    cut2 = cut1 + round(fractions[1] * count)
    labels = [""] * count
    for rank, index in enumerate(order):
        labels[index] = SPLITS[0] if rank < cut1 else SPLITS[1] if rank < cut2 else SPLITS[2]
    return labels


def make_people(rng: np.random.Generator, count: int, prefix: str, effect_sd: float, cfg: Config) -> pd.DataFrame:
    """One row per simulated person, with the same fields the app stores, plus hidden traits.

    `effect` is the hidden per-person effect (driver quality or rider pickiness). `community` is the hidden taste
    group. Education is drawn INDEPENDENTLY of everything else, so it really has no link to the outcome.
    """
    pools = community_pools(cfg)
    rows = []
    for number in range(1, count + 1):
        community = int(rng.integers(cfg.n_communities))
        rows.append({
            "person_id": f"{prefix}{number:04d}",
            "community": community,
            "interests": draw_interests(rng, pools[community], cfg),
            "conversation": CONVERSATION_PREFERENCES[int(rng.integers(len(CONVERSATION_PREFERENCES)))],
            "gender": GENDERS[int(rng.integers(len(GENDERS)))],
            "same_gender_only": bool(rng.random() < cfg.same_gender_only_rate),
            "education_level": EDUCATION_LEVELS[int(rng.integers(len(EDUCATION_LEVELS)))],
            "institution": INSTITUTIONS[int(rng.integers(len(INSTITUTIONS)))],
            "field_of_study": FIELDS_OF_STUDY[int(rng.integers(len(FIELDS_OF_STUDY)))],
            "education_public": bool(rng.random() >= cfg.education_hidden_rate),
            "effect": float(rng.normal(0.0, effect_sd)),
        })
    people = pd.DataFrame(rows)
    people["split"] = assign_splits(rng, count, cfg.split_fractions)
    return people


# ---- Places ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Hub:
    """One busy place per zone: the zone's first original public point (id "<zone>:0")."""

    zone: str
    point_id: str
    lat: float
    lng: float


def hubs_of(model: TravelTimeModel) -> list[Hub]:
    """The 14 hubs, sorted by zone name so the order never changes."""
    hubs = [Hub(p.id.split(":")[0], p.id, p.lat, p.lng) for p in model.points if p.id.endswith(":0")]
    return sorted(hubs, key=lambda hub: hub.zone)


def choose_corridors(rng: np.random.Generator, hubs: list[Hub], cfg: Config) -> list[tuple[Hub, Hub]]:
    """A few busy corridors between hubs at least min_corridor_km apart. Each is used in both directions.

    ASSUMPTION: commuting concentrates on a few corridors. Without it, two random people almost never share a
    route, and nearly every rider would have no feasible ride."""
    pairs = [(a, b) for i, a in enumerate(hubs) for b in hubs[i + 1:]
             if haversine_km(a.lat, a.lng, b.lat, b.lng) >= cfg.min_corridor_km]
    picked = rng.choice(len(pairs), size=cfg.n_corridors, replace=False)
    return [pairs[i] for i in sorted(picked)]


def offset_point(lat: float, lng: float, bearing_deg: float, distance_km: float) -> tuple[float, float]:
    """The point distance_km away from (lat, lng) on a compass bearing (great circle)."""
    phi, lam = math.radians(lat), math.radians(lng)
    theta, delta = math.radians(bearing_deg), distance_km / EARTH_RADIUS_KM
    phi2 = math.asin(math.sin(phi) * math.cos(delta) + math.cos(phi) * math.sin(delta) * math.cos(theta))
    lam2 = lam + math.atan2(math.sin(theta) * math.sin(delta) * math.cos(phi),
                            math.cos(delta) - math.sin(phi) * math.sin(phi2))
    return round(math.degrees(phi2), 5), round(math.degrees(lam2), 5)


def place_near(rng: np.random.Generator, hub: Hub, cfg: Config) -> tuple[float, float]:
    """The hub plus a random offset of up to max_point_offset_km, spread evenly over the disc
    (radius = max * sqrt(uniform)). So snapping is really used: a place snaps to the hub or to a neighbour."""
    distance = cfg.max_point_offset_km * math.sqrt(rng.random())
    return offset_point(hub.lat, hub.lng, float(rng.uniform(0, 360)), distance)


# ---- Times ----------------------------------------------------------------------------------------------------


def draw_time(rng: np.random.Generator, cfg: Config) -> datetime:
    """A time on the anchor Monday, whole minutes.

    Most trips belong to a travel WAVE (cfg.waves: two peak commute waves and one off-peak midday wave): the time is
    normal around the wave's middle with wave_sd_min minutes, kept inside the wave's window. ASSUMPTION: people
    travel at similar times; without waves almost no two trips line up in time. The remaining trips are anywhere in
    the service day.
    """
    shares = [share for _, _, share in cfg.waves]
    pick = int(rng.choice(len(shares) + 1, p=shares + [1 - sum(shares)]))
    if pick < len(shares):
        start, end, _ = cfg.waves[pick]
        middle = (start + end) * 30
        minute = int(round(np.clip(rng.normal(middle, cfg.wave_sd_min), start * 60, end * 60 - 1)))
    else:
        minute = int(rng.integers(cfg.day_start_hour * 60, cfg.day_end_hour * 60))
    return datetime.combine(cfg.anchor_monday, datetime.min.time()) + timedelta(minutes=minute)


def is_peak(moment: datetime, cfg: Config) -> bool:
    """Peak = a working day (Sunday to Thursday) and an hour inside a peak window. Same rule as the app's fares."""
    return moment.weekday() in cfg.peak_weekdays and any(start <= moment.hour < end for start, end in cfg.peak_hours)


# ---- Rides and requests ---------------------------------------------------------------------------------------


def make_rides(rng: np.random.Generator, drivers: pd.DataFrame, corridors: list, cfg: Config) -> pd.DataFrame:
    """Each driver offers one ride on a corridor (random direction); half of them also offer the way back."""
    rows = []
    for driver in drivers.itertuples():
        start, end = corridors[int(rng.integers(len(corridors)))]
        if rng.random() < 0.5:
            start, end = end, start
        legs = [(start, end)]
        if rng.random() < cfg.two_rides_share:
            legs.append((end, start))
        for number, (hub_a, hub_d) in enumerate(legs, start=1):
            rows.append({"ride_id": f"{driver.person_id}-{number}", "driver_id": driver.person_id,
                         "split": driver.split, "start_hub": hub_a, "end_hub": hub_d,
                         "origin": place_near(rng, hub_a, cfg), "destination": place_near(rng, hub_d, cfg),
                         "departure": draw_time(rng, cfg)})
    return pd.DataFrame(rows)


def make_requests(rng: np.random.Generator, riders: pd.DataFrame, rides: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Each rider makes one request. ASSUMPTION "demand follows supply": the rider copies the corridor, direction
    and rough time of one random ride of their OWN split (the reference ride), then draws their own pickup, drop-off
    and a wanted time from -20 to +25 minutes around that ride's departure. The reference ride is not special
    afterwards: it gets no advantage in the outcome and is not guaranteed to be feasible."""
    rows = []
    for rider in riders.itertuples():
        same_split = rides[rides["split"] == rider.split]
        reference = same_split.iloc[int(rng.integers(len(same_split)))]
        shift = int(rng.integers(cfg.wanted_shift_min[0], cfg.wanted_shift_min[1] + 1))
        rows.append({"rider_id": rider.person_id, "split": rider.split,
                     "pickup": place_near(rng, reference["start_hub"], cfg),
                     "dropoff": place_near(rng, reference["end_hub"], cfg),
                     "wanted": reference["departure"] + timedelta(minutes=shift)})
    return pd.DataFrame(rows)
