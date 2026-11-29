"""The documented Egyptian pricing formula (PURE: plain values in and out, no Flask, no database).

    expected_minutes = osrm_minutes x traffic_factor (peak or off-peak)
    subtotal         = base + per_km x km + per_min x expected_minutes
    total            = max(minimum, subtotal x peak_multiplier), rounded to round_to_piasters (halves up)

The peak multiplier applies only to modes with peak_applies (the instant fare), only on working days in the peak
hours, and is capped at max_multiplier. Every number comes from config["PRICING"] (see app/config.py). The booking
flow (fare_service.create_quote) and the synthetic dataset generator (simulation/) both call this function,
so the dataset and the app always use the same formula. Money is integer piasters.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal


def _piasters(egp) -> int:
    return int((Decimal(str(egp)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def is_peak(when: datetime | None, cfg: dict) -> bool:
    if when is None:
        return False
    peak = cfg["peak"]
    if when.weekday() not in peak["workdays_python"]:
        return False
    return any(start <= when.hour < end for start, end in peak["hours"])


def expected_minutes(duration_s: float, when: datetime | None, cfg: dict) -> float:
    factor = cfg["traffic_factor"]["peak" if is_peak(when, cfg) else "off_peak"]
    return duration_s / 60 * factor


def breakdown(distance_m: float, duration_s: float, mode: str, when: datetime | None, cfg: dict) -> dict:
    """Every part of the price, in piasters, plus the inputs (for the quote breakdown on screen)."""
    if mode not in cfg["modes"]:
        raise ValueError(f"unknown ride mode {mode!r}")
    if distance_m is None or duration_s is None or distance_m <= 0 or duration_s <= 0:
        raise ValueError("distance and duration must be positive")
    m = cfg["modes"][mode]
    km = Decimal(str(distance_m)) / 1000
    minutes = Decimal(str(expected_minutes(duration_s, when, cfg)))
    base = Decimal(str(m["base_egp"]))
    distance_part = km * Decimal(str(m["per_km_egp"]))
    time_part = minutes * Decimal(str(m["per_min_egp"]))
    subtotal = base + distance_part + time_part
    peak = is_peak(when, cfg) and m.get("peak_applies", False)
    multiplier = Decimal(str(min(cfg["peak"]["multiplier"], cfg["peak"]["max_multiplier"]))) if peak else Decimal(1)
    after_peak = subtotal * multiplier
    minimum = Decimal(str(m["minimum_egp"]))
    minimum_applied = after_peak < minimum
    raw = max(after_peak, minimum)
    step = Decimal(cfg["round_to_piasters"])
    total = int(((raw * 100) / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step)
    return {
        "pricing_version": cfg["version"],
        "mode": mode,
        "mode_label": m["label"],
        "distance_km": float(round(km, 2)),
        "osrm_minutes": round(duration_s / 60, 1),
        "expected_minutes": float(round(minutes, 1)),
        "is_peak": peak,
        "base_piasters": _piasters(base),
        "distance_piasters": _piasters(distance_part),
        "time_piasters": _piasters(time_part),
        "subtotal_piasters": _piasters(subtotal),
        "peak_multiplier": float(multiplier),
        "minimum_piasters": _piasters(minimum),
        "minimum_applied": minimum_applied,
        "total_piasters": total,
        "rates": {"base_egp": m["base_egp"], "per_km_egp": m["per_km_egp"], "per_min_egp": m["per_min_egp"]},
    }


def price_piasters(distance_m: float, duration_s: float, mode: str, when: datetime | None, cfg: dict) -> int:
    return breakdown(distance_m, duration_s, mode, when, cfg)["total_piasters"]
