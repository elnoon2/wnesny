"""Candidate search: for every rider, the rides that are FEASIBLE under the app's real hard constraints.

Why the real constraints: the model will only ever be asked to rank rides that passed app/ai/constraints.py, so it
must be trained on exactly that kind of pair. An infeasible pair is never exported.

Speed: a cheap time window first (sorted departures and a binary search), then constraints.first_violation, which
stops at the first failed rule. Only feasible pairs get the full check_all report.
"""

import bisect
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from ai_lab.config import Config
from app.ai import constraints as c
from app.ai.travel_time import TravelTimeModel


@dataclass
class SearchStats:
    """What happened during the search, for the data-generating-model report."""

    pairs_in_time_window: int = 0
    refused_by: Counter = field(default_factory=Counter)   # first failed constraint, in the documented order
    feasible_pairs: int = 0
    riders_total: int = 0
    riders_dropped: int = 0                                 # fewer than min_candidates feasible rides
    riders_capped: int = 0                                  # more than max_candidates: a random subset was kept


def offer_for(ride, driver) -> c.RideOffer:
    """A ride as the plain RideOffer the constraints expect (no bookings yet, one free seat)."""
    return c.RideOffer(id=ride.ride_id, driver_id=ride.driver_id, origin=ride.origin, destination=ride.destination,
                       departure=ride.departure, driver_gender=driver.gender,
                       driver_same_gender_only=driver.same_gender_only)


def request_for(req, rider) -> c.RideRequest:
    return c.RideRequest(rider_id=req.rider_id, pickup=req.pickup, dropoff=req.dropoff, wanted=req.wanted,
                         rider_gender=rider.gender, rider_same_gender_only=rider.same_gender_only)


def max_minutes(model: TravelTimeModel) -> float:
    """The longest stored trip: no driver can reach any pickup later than departure + this."""
    return max(model.minutes_by_pair.values())


def time_window(wanted: datetime, limits: c.Limits, longest_min: float) -> tuple[datetime, datetime]:
    """Departures that COULD give an arrival within the time gap: arrival = departure + T(A,B), 0 <= T <= longest."""
    gap = timedelta(minutes=limits.max_time_gap_min)
    return wanted - gap - timedelta(minutes=longest_min), wanted + gap


def find_candidates(rng: np.random.Generator, rides: pd.DataFrame, requests: pd.DataFrame, drivers: pd.DataFrame,
                    riders: pd.DataFrame, model: TravelTimeModel, limits: c.Limits, cfg: Config):
    """Return (list of (request row, ride row, FeasibilityReport, TripPlan)), SearchStats.

    Only rides of the rider's OWN split are searched, so no person crosses splits.
    """
    stats = SearchStats()
    driver_by_id = {d.person_id: d for d in drivers.itertuples()}
    rider_by_id = {r.person_id: r for r in riders.itertuples()}
    longest = max_minutes(model)
    kept = []
    for split in ("train", "validation", "test"):
        split_rides = rides[rides["split"] == split].sort_values(["departure", "ride_id"])
        ride_rows = list(split_rides.itertuples())
        departures = [r.departure for r in ride_rows]
        for req in requests[requests["split"] == split].itertuples():
            stats.riders_total += 1
            rider = rider_by_id[req.rider_id]
            low, high = time_window(req.wanted, limits, longest)
            window = ride_rows[bisect.bisect_left(departures, low):bisect.bisect_right(departures, high)]
            feasible = []
            for ride in window:
                stats.pairs_in_time_window += 1
                offer, request = offer_for(ride, driver_by_id[ride.driver_id]), request_for(req, rider)
                failed = c.first_violation(offer, request, model, limits)
                if failed is not None:
                    stats.refused_by[failed.name] += 1
                    continue
                feasible.append((ride, offer, request))
            if len(feasible) < cfg.min_candidates:
                stats.riders_dropped += 1
                continue
            if len(feasible) > cfg.max_candidates:
                stats.riders_capped += 1
                chosen = sorted(rng.choice(len(feasible), size=cfg.max_candidates, replace=False))
                feasible = [feasible[i] for i in chosen]
            for ride, offer, request in feasible:
                report = c.check_all(offer, request, model, limits)
                assert report.feasible, "first_violation and check_all disagree"
                plan = c.plan_trip(offer, request, model, limits)[0]
                kept.append((req, ride, report, plan))
                stats.feasible_pairs += 1
    return kept, stats
