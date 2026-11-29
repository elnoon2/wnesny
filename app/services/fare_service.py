"""Suggested contribution for a shared ride (simulated payments; see docs/development-guide.md, "Payments (simulated)").

The amount is ALWAYS computed here from the ride (and, for an instant request, the request's points): the client
never sends an amount. Money is integer piasters. Weights and prices come from config (FARE_*).
"""

import json
import math
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from flask import current_app

from app.exceptions import BusinessRuleError
from app.services import pricing

EARTH_RADIUS_M = 6_371_000


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in metres between two (lat, lng) points (standard library only)."""
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def trip_distance_m(ride, request=None) -> float | None:
    """The ride's route distance; for an instant request without a route, the straight line between the
    request's pickup and drop-off times FARE_DETOUR_FACTOR; otherwise None."""
    if ride.distance_m:
        return float(ride.distance_m)
    if (request is not None and request.is_instant
            and None not in (request.pickup_lat, request.pickup_lng, request.dropoff_lat, request.dropoff_lng)):
        straight = haversine_m((request.pickup_lat, request.pickup_lng), (request.dropoff_lat, request.dropoff_lng))
        return straight * current_app.config["FARE_DETOUR_FACTOR"]
    return None


def contribution_for_distance(distance_m: float, cfg=None) -> int:
    """Integer piasters: km x cost per km / share count, rounded to the nearest FARE_ROUND_TO_EGP (halves up),
    never below FARE_MIN_EGP."""
    cfg = cfg or current_app.config
    egp = (Decimal(str(distance_m)) / 1000) * Decimal(str(cfg["FARE_COST_PER_KM_EGP"])) / Decimal(cfg["FARE_SHARE_COUNT"])
    step = Decimal(cfg["FARE_ROUND_TO_EGP"])
    rounded = (egp / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step
    return int(max(rounded, Decimal(cfg["FARE_MIN_EGP"])) * 100)


def suggest_contribution(ride, request=None) -> int | None:
    """Suggested contribution in piasters, or None when there is no distance to base it on (then the interface says
    "Agree on the contribution in the chat" and no payment can be created)."""
    distance = trip_distance_m(ride, request)
    return None if distance is None else contribution_for_distance(distance)


def egp_label(piasters: int | None) -> str | None:
    """'45 EGP' (or '45.50 EGP'). Display only."""
    if piasters is None:
        return None
    pounds, rest = divmod(int(piasters), 100)
    return f"{pounds} EGP" if rest == 0 else f"{pounds}.{rest:02d} EGP"


# ---- Pre-booking quotes (Egyptian pricing formula, app/services/pricing.py) --------------------------------------

QUOTE_ROUTE_UNAVAILABLE = ("We couldn't calculate the road route for this trip right now, so there is no price yet. "
                           "Try again, or send the request without a price and agree on the contribution in the chat.")
QUOTE_NO_ROUTE = ("The contribution can't be calculated for this ride because it has no map route. You can still send "
                  "a request and agree on the contribution in the chat.")
QUOTE_POINTS_MESSAGE = "Choose your pickup and drop-off on the map to see the price."
QUOTE_NOT_FOUND = "Quote not found. Get a new quote."
QUOTE_EXPIRED = "This price has expired. Check the new price before you send the request."
QUOTE_USED = "This quote was already used."
QUOTE_CHANGED = "Your pickup or drop-off changed since the price was calculated. Check the new price first."
QUOTE_OTHER_RIDE = "This quote is for another ride. Get a new quote."
SYNTHETIC_NOTE = ("Estimated with Wnesny's documented pricing assumptions for Cairo and Giza (version {version}). "
                  "Demo only: not a real market price.")
# What the amount IS, by ride type: never call a shared-ride contribution a fare, or the other way round.
PRICE_KIND = {"shared": "Shared-ride contribution", "instant": "Instant ride fare"}
UNPRICED_MESSAGE = "No price was calculated for this request. Agree on the contribution in the chat."
LEGACY_NOTE = "this request was sent before prices were confirmed in advance"


def _pricing_cfg() -> dict:
    return current_app.config["PRICING"]


def mode_for_ride(ride) -> str:
    return "instant" if ride is not None and ride.mode == "instant" else "shared"


def quote_price(distance_m, duration_s, mode, when) -> dict:
    """The formula's breakdown for one trip (pure wrapper with the app's config)."""
    return pricing.breakdown(distance_m, duration_s, mode, when, _pricing_cfg())


def trip_points(ride, pickup, dropoff):
    """The trip to price: (pickup, dropoff, defaulted) or None when it cannot be priced.

    On a scheduled ride the passenger's points are optional: a missing pickup is the ride's start and a missing
    drop-off is its destination ("defaulted" lists which). A trip without a ride ("Ride now") needs both points.
    """
    defaulted = []
    if ride is not None and ride.mode == "scheduled":
        if pickup is None:
            if ride.origin_lat is None:
                return None
            pickup, defaulted = (ride.origin_lat, ride.origin_lng), defaulted + ["pickup"]
        if dropoff is None:
            if ride.destination_lat is None:
                return None
            dropoff, defaulted = (ride.destination_lat, ride.destination_lng), defaulted + ["dropoff"]
    elif pickup is None or dropoff is None:
        return None
    return pickup, dropoff, defaulted


def can_price(ride, pickup=None, dropoff=None) -> bool:
    return trip_points(ride, pickup, dropoff) is not None


def _route_for(ride, pickup, dropoff, defaulted) -> dict:
    """The road route of the trip. The whole ride reuses its stored route (no network); anything else asks OSRM."""
    from app.services import geo_service, ride_service

    if ride is not None and set(defaulted) == {"pickup", "dropoff"} and ride.distance_m and ride.duration_s:
        return {"points": ride_service.route_points(ride) or [list(pickup), list(dropoff)],
                "distance_m": ride.distance_m, "duration_s": ride.duration_s}
    try:
        return geo_service.get_route(pickup[0], pickup[1], dropoff[0], dropoff[1])
    except BusinessRuleError:
        raise BusinessRuleError(QUOTE_ROUTE_UNAVAILABLE) from None


def create_quote(user, ride_id=None, pickup_text=None, pickup_lat=None, pickup_lng=None,
                 dropoff_text=None, dropoff_lat=None, dropoff_lng=None, mode=None):
    """Compute a quote on the server from the road route of the passenger's trip and save it with an expiry.

    For a ride: the mode follows the ride (scheduled = shared-ride contribution, instant = instant-ride fare) and the
    passenger must be allowed to request it; missing points default to the ride's start or destination. Without a
    ride: an instant-fare quote for "Ride now" (both points needed). The client never sends an amount. When no price
    can be calculated, a BusinessRuleError says why (no map route, or routing unavailable); nothing is saved.
    """
    from app.extensions import db
    from app.models import FareQuote
    from app.models.base import local_now
    from app.services import request_service, ride_service, validation

    ride = None
    if ride_id not in (None, ""):
        try:
            ride_number = int(ride_id)
        except (TypeError, ValueError):
            raise BusinessRuleError("Ride not found.") from None
        ride = ride_service.get_ride(ride_number)
        request_service.check_can_request(ride, user)
        mode = mode_for_ride(ride)
    else:
        mode = mode or "instant"
        if mode not in _pricing_cfg()["modes"]:
            raise BusinessRuleError("Choose a valid ride mode.")
    pickup_text, p_lat, p_lng = validation.clean_point(pickup_text, pickup_lat, pickup_lng, "Pickup point")
    dropoff_text, d_lat, d_lng = validation.clean_point(dropoff_text, dropoff_lat, dropoff_lng, "Drop-off point")
    trip = trip_points(ride, (p_lat, p_lng) if p_lat is not None else None, (d_lat, d_lng) if d_lat is not None else None)
    if trip is None:
        raise BusinessRuleError(QUOTE_NO_ROUTE if ride is not None and ride.mode == "scheduled" else QUOTE_POINTS_MESSAGE)
    pickup, dropoff, defaulted = trip
    if pickup == dropoff:
        raise BusinessRuleError("Pickup and drop-off must be different.")
    route = _route_for(ride, pickup, dropoff, defaulted)

    now = local_now()
    when = ride.departure_time if ride is not None and ride.mode == "scheduled" else now
    main = quote_price(route["distance_m"], route["duration_s"], mode, when)
    other_mode = "instant" if mode == "shared" else "shared"
    other = quote_price(route["distance_m"], route["duration_s"], other_mode, when)
    main["comparison"] = {"mode": other_mode, "mode_label": other["mode_label"], "total_piasters": other["total_piasters"]}
    main["priced_for"] = when.isoformat()
    main["defaulted"] = defaulted
    quote = FareQuote(
        user_id=user.id, ride_id=ride.id if ride else None, ride_mode=mode,
        pickup_text=(ride.origin if "pickup" in defaulted else pickup_text) or None,
        pickup_lat=pickup[0], pickup_lng=pickup[1],
        dropoff_text=(ride.destination if "dropoff" in defaulted else dropoff_text) or None,
        dropoff_lat=dropoff[0], dropoff_lng=dropoff[1],
        distance_m=route["distance_m"], duration_s=route["duration_s"],
        route_geometry=json.dumps(route["points"], separators=(",", ":")),
        breakdown_json=json.dumps(main), total_piasters=main["total_piasters"],
        pricing_version=main["pricing_version"], status="active",
        created_at=now, expires_at=now + timedelta(minutes=current_app.config["QUOTE_TTL_MIN"]),
    )
    db.session.add(quote)
    db.session.commit()
    return quote


def _same_point(a_lat, a_lng, b_lat, b_lng) -> bool:
    return a_lat is not None and b_lat is not None and round(a_lat, 5) == round(b_lat, 5) \
        and round(a_lng, 5) == round(b_lng, 5)


def _defaulted(quote) -> list[str]:
    return json.loads(quote.breakdown_json).get("defaulted", [])


def claim_quote(quote_id, user, ride, pickup: tuple, dropoff: tuple):
    """Check a quote at confirmation and mark it confirmed (no commit; the caller commits).

    Ownership, expiry, single use, the same ride (None for a "Ride now" quote) and the same trip are all checked here,
    on the server. An end the quote filled from the ride must still be left empty on the request.
    """
    from app.extensions import db
    from app.models import FareQuote
    from app.models.base import local_now

    try:
        quote = db.session.get(FareQuote, int(quote_id))
    except (TypeError, ValueError):
        quote = None
    if quote is None or quote.user_id != getattr(user, "id", None):
        raise BusinessRuleError(QUOTE_NOT_FOUND)   # someone else's quote looks exactly like a missing one
    if quote.status != "active":
        raise BusinessRuleError(QUOTE_USED)
    if quote.ride_id != (ride.id if ride is not None else None):
        raise BusinessRuleError(QUOTE_OTHER_RIDE)
    if quote.expires_at <= local_now():
        raise BusinessRuleError(QUOTE_EXPIRED)
    defaulted = _defaulted(quote)
    for name, given, (lat, lng) in (("pickup", pickup, (quote.pickup_lat, quote.pickup_lng)),
                                    ("dropoff", dropoff, (quote.dropoff_lat, quote.dropoff_lng))):
        given = given if given is not None and given[0] is not None else None
        same = given is None if name in defaulted else (given is not None and _same_point(lat, lng, *given))
        if not same:
            raise BusinessRuleError(QUOTE_CHANGED)
    quote.status = "confirmed"
    quote.confirmed_at = local_now()
    return quote


def amount_for_request(ride, request=None) -> int | None:
    """What the demo payment charges, decided BEFORE acceptance: the confirmed amount both people saw. A request sent
    knowingly without a price has none (agree in the chat). Requests from before prices were confirmed in advance
    (price_status NULL) keep the older suggested contribution, which the pages label as an estimate."""
    if request is not None and request.confirmed_amount_piasters:
        return request.confirmed_amount_piasters
    if request is not None and request.price_status == "unpriced":
        return None
    return suggest_contribution(ride, request)


def price_view(request) -> dict:
    """The amount of a request as the passenger AND the driver see it before anyone commits (one source)."""
    kind = PRICE_KIND[mode_for_ride(request.ride)]
    if request.confirmed_amount_piasters:
        label = egp_label(request.confirmed_amount_piasters)
        return {"status": "quoted", "kind": kind, "amount": request.confirmed_amount_piasters, "amount_label": label,
                "text": f"{kind}: {label}"}
    if request.price_status == "unpriced":
        return {"status": "unpriced", "kind": kind, "amount": None, "amount_label": None, "text": UNPRICED_MESSAGE}
    estimate = suggest_contribution(request.ride, request)
    if estimate is None:
        return {"status": "unpriced", "kind": kind, "amount": None, "amount_label": None, "text": UNPRICED_MESSAGE}
    label = egp_label(estimate)
    return {"status": "legacy", "kind": kind, "amount": estimate, "amount_label": label,
            "text": f"Estimated contribution: {label} ({LEGACY_NOTE})"}


def _basis_text(quote, defaulted) -> str:
    if set(defaulted) == {"pickup", "dropoff"}:
        return f"For the whole ride, {quote.pickup_text} to {quote.dropoff_text}."
    if "pickup" in defaulted:
        return f"From the ride's start ({quote.pickup_text}) to your drop-off."
    if "dropoff" in defaulted:
        return f"From your pickup to the ride's destination ({quote.dropoff_text})."
    return "From your pickup to your drop-off."


def quote_view(quote, viewer) -> dict | None:
    """A quote for display, for its owner only (the points in it are private)."""
    from app.models.base import local_now

    if quote is None or getattr(viewer, "id", None) != quote.user_id:
        return None
    data = json.loads(quote.breakdown_json)
    defaulted = data.get("defaulted", [])
    seconds_left = max(0, int((quote.expires_at - local_now()).total_seconds()))
    return {
        "id": quote.id, "ride_id": quote.ride_id, "mode": quote.ride_mode, "mode_label": data["mode_label"],
        "kind": PRICE_KIND[quote.ride_mode], "basis": _basis_text(quote, defaulted), "defaulted": defaulted,
        "status": quote.status, "expired": seconds_left == 0, "seconds_left": seconds_left,
        "expires_at": quote.expires_at, "total_piasters": quote.total_piasters,
        "total_label": egp_label(quote.total_piasters), "breakdown": data,
        "lines": [
            ("Base", egp_label(data["base_piasters"])),
            (f"Distance ({data['distance_km']:.1f} km at {data['rates']['per_km_egp']:.2f} EGP per km)",
             egp_label(data["distance_piasters"])),
            (f"Time (about {round(data['expected_minutes'])} min in traffic at {data['rates']['per_min_egp']:.2f} "
             f"EGP per min)", egp_label(data["time_piasters"])),
        ],
        "peak": data["is_peak"], "peak_multiplier": data["peak_multiplier"],
        "minimum_applied": data["minimum_applied"], "minimum_label": egp_label(data["minimum_piasters"]),
        "comparison": dict(data["comparison"], total_label=egp_label(data["comparison"]["total_piasters"])),
        "points": {"pickup": {"label": quote.pickup_text or "Pickup", "lat": quote.pickup_lat, "lng": quote.pickup_lng},
                   "dropoff": {"label": quote.dropoff_text or "Drop-off", "lat": quote.dropoff_lat,
                               "lng": quote.dropoff_lng}},
        # The request form sends these back: empty for an end that was filled from the ride.
        "request_points": {name: None if name in defaulted else {
            "label": getattr(quote, f"{name}_text") or "", "lat": getattr(quote, f"{name}_lat"),
            "lng": getattr(quote, f"{name}_lng")} for name in ("pickup", "dropoff")},
        "route": json.loads(quote.route_geometry) if quote.route_geometry else None,
        "note": SYNTHETIC_NOTE.format(version=quote.pricing_version),
    }


def quote_json(quote, viewer) -> dict | None:
    view = quote_view(quote, viewer)
    if view is None:
        return None
    view = dict(view)
    view["expires_at"] = quote.expires_at.isoformat()
    view["lines"] = [{"label": label, "amount": amount} for label, amount in view["lines"]]
    return view


def estimate_offer(ride, pickup, dropoff) -> dict | None:
    """An ESTIMATED shared contribution and pickup time for one ride and the passenger's points (no network).

    The passenger's own trip (pickup to drop-off) is read from the stored travel-time matrix (app/ai/travel_time.py,
    the same model the matching constraints use) and priced with the shared formula at the ride's departure. The
    pickup time is the departure plus the driver's time from the start to the pickup. None for a Ride now ride, a
    ride without map points, or points outside the supported area.
    """
    from app.services import ai_matching

    if ride.mode != "scheduled":
        return None
    plan = ai_matching.plan_for(ai_matching.offer_shape(ride), pickup, dropoff)
    if plan is None or plan.b_id == plan.c_id:
        return None
    part_m = ai_matching.travel_model().km(plan.b_id, plan.c_id) * 1000
    part_s = max(60.0, plan.bc_min * 60)
    price = quote_price(max(part_m, 100.0), part_s, "shared", ride.departure_time)
    pickup_at = ride.departure_time + timedelta(minutes=plan.ab_min)
    return {"total_piasters": price["total_piasters"], "total_label": egp_label(price["total_piasters"]),
            "minutes": round(price["expected_minutes"]), "distance_km": price["distance_km"],
            "pickup_at": pickup_at.replace(microsecond=0)}


def mark_best_value(results: list[dict], query) -> dict | None:
    """Best Value = the lowest estimated total contribution among the eligible offers of THIS search (same trip,
    same time window, same service type: shared rides), ties broken by the earlier estimated pickup, then the ride.

    Adds "offer" (or None) to every result and "best_value": True to the winner. Returns a summary for the page, or
    None when fewer than one ride can be priced (no points, or no routes).
    """
    priced = []
    for result in results:
        result["offer"] = None
        result["best_value"] = False
        if query.pickup is None or query.dropoff is None:
            continue
        offer = estimate_offer(result["ride"], query.pickup, query.dropoff)
        if offer is not None:
            result["offer"] = offer
            priced.append(result)
    if not priced:
        return None
    best = min(priced, key=lambda r: (r["offer"]["total_piasters"], r["offer"]["pickup_at"], r["ride"].id))
    best["best_value"] = True
    tied = [r for r in priced if r["offer"]["total_piasters"] == best["offer"]["total_piasters"]]
    why = (f"Lowest estimated contribution ({best['offer']['total_label']}) of the {len(priced)} "
           f"ride{'s' if len(priced) != 1 else ''} that fit your trip and time")
    if len(tied) > 1:
        why += f", and the earliest pickup (about {best['offer']['pickup_at']:%H:%M}) among the {len(tied)} at that price"
    return {"ride_id": best["ride"].id, "reason": why + ".", "priced_count": len(priced),
            "note": "Estimates from the route on the map. Get a quote on the ride page for the exact amount."}


def latest_active_quote(user, ride):
    """The user's newest unused quote for this ride (for the ride page after "Get a quote"), or None."""
    from sqlalchemy import select

    from app.extensions import db
    from app.models import FareQuote
    if user is None or getattr(user, "id", None) is None or ride is None:
        return None
    return db.session.scalar(select(FareQuote).where(
        FareQuote.user_id == user.id, FareQuote.ride_id == ride.id, FareQuote.status == "active",
    ).order_by(FareQuote.id.desc()))
