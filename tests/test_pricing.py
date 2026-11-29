"""The documented Egyptian pricing formula (pure)."""

from datetime import datetime

import pytest

from app.config import BaseConfig
from app.services import pricing

CFG = BaseConfig.PRICING
SUNDAY_8AM = datetime(2026, 11, 22, 8, 0)    # a working day, in the morning peak
FRIDAY_8AM = datetime(2026, 11, 20, 8, 0)    # weekend: no peak
SUNDAY_NOON = datetime(2026, 11, 22, 12, 0)


def test_breakdown_adds_up_and_rounds_to_half_pounds():
    b = pricing.breakdown(10_000, 900, "instant", SUNDAY_NOON, CFG)  # 10 km, 15 free-flow minutes
    minutes = 15 * CFG["traffic_factor"]["off_peak"]
    expected = 12 + 4.0 * 10 + 0.75 * minutes
    assert b["expected_minutes"] == pytest.approx(minutes)
    assert abs(b["total_piasters"] - expected * 100) <= 25
    assert b["total_piasters"] % CFG["round_to_piasters"] == 0
    assert b["base_piasters"] + b["distance_piasters"] + b["time_piasters"] == pytest.approx(b["subtotal_piasters"], abs=2)


def test_minimum_fare_applies_to_very_short_trips():
    b = pricing.breakdown(500, 60, "shared", SUNDAY_NOON, CFG)
    assert b["minimum_applied"] and b["total_piasters"] == int(CFG["modes"]["shared"]["minimum_egp"] * 100)


def test_peak_only_on_working_days_and_only_for_instant():
    peak = pricing.breakdown(10_000, 900, "instant", SUNDAY_8AM, CFG)
    weekend = pricing.breakdown(10_000, 900, "instant", FRIDAY_8AM, CFG)
    shared_peak = pricing.breakdown(10_000, 900, "shared", SUNDAY_8AM, CFG)
    assert peak["is_peak"] and peak["peak_multiplier"] == CFG["peak"]["multiplier"]
    assert not weekend["is_peak"]
    assert not shared_peak["is_peak"] and shared_peak["peak_multiplier"] == 1
    assert CFG["peak"]["multiplier"] <= CFG["peak"]["max_multiplier"]


def test_shared_contribution_is_cheaper_than_the_instant_fare():
    for km in (2, 8, 25):
        assert (pricing.price_piasters(km * 1000, km * 120, "shared", SUNDAY_NOON, CFG)
                < pricing.price_piasters(km * 1000, km * 120, "instant", SUNDAY_NOON, CFG))


def test_price_grows_with_distance():
    prices = [pricing.price_piasters(km * 1000, km * 100, "instant", SUNDAY_NOON, CFG) for km in (5, 10, 20, 40)]
    assert prices == sorted(prices) and len(set(prices)) == 4


@pytest.mark.parametrize("distance,duration", [(0, 100), (-5, 100), (100, 0), (None, 10)])
def test_invalid_inputs_are_rejected(distance, duration):
    with pytest.raises(ValueError):
        pricing.breakdown(distance, duration, "shared", SUNDAY_NOON, CFG)


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError):
        pricing.breakdown(1000, 100, "helicopter", SUNDAY_NOON, CFG)
