"""Geocoding and routing. This is the ONLY module that talks to the network.

Uses the standard library only (urllib). Providers are configured by URL (see config.py / docs/development-guide.md "Maps").
Every network problem becomes BusinessRuleError(UNAVAILABLE_MESSAGE), never an unhandled error.
"""

import json
import threading
import time
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from flask import current_app

from app.exceptions import BusinessRuleError
from app.services.validation import COORDINATE_DECIMALS, clean_point

UNAVAILABLE_MESSAGE = "The map service is unavailable. You can still type the address manually."
QUERY_MIN_LENGTH = 3
QUERY_MAX_LENGTH = 200
CACHE_MAX_ENTRIES = 500

# Indirection so tests can control time without sleeping.
_clock = time.monotonic
_sleep = time.sleep

_cache: dict[tuple, tuple[float, object]] = {}
_cache_lock = threading.Lock()
_last_call: dict[str, float] = {}  # service name -> time of last network call
_rate_lock = threading.Lock()


def clear_cache() -> None:
    """Forget cached answers and rate-limit history (used by tests)."""
    with _cache_lock:
        _cache.clear()
    with _rate_lock:
        _last_call.clear()


def _cache_get(key: tuple):
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        expires, value = entry
        if expires < _clock():
            del _cache[key]
            return None
        return value


def _cache_set(key: tuple, value) -> None:
    ttl = current_app.config["GEO_CACHE_TTL_SECONDS"]
    with _cache_lock:
        if len(_cache) >= CACHE_MAX_ENTRIES:
            _cache.pop(next(iter(_cache)))  # drop the oldest entry
        _cache[key] = (_clock() + ttl, value)


def _wait_for_turn(service: str) -> None:
    """Server-side limit: at most one request per second to each service, across all users."""
    interval = current_app.config["GEO_MIN_INTERVAL_SECONDS"]
    with _rate_lock:  # held while waiting, so concurrent requests queue up instead of bursting
        last = _last_call.get(service)
        now = _clock()
        if last is not None and now - last < interval:
            _sleep(interval - (now - last))
            now = _clock()
        _last_call[service] = now


def _fetch_json(url: str):
    request = Request(url, headers={
        "User-Agent": current_app.config["MAP_USER_AGENT"],
        "Accept": "application/json",
        "Accept-Language": "en",
    })
    try:
        with urlopen(request, timeout=current_app.config["GEO_TIMEOUT_SECONDS"]) as response:
            return json.loads(response.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, ValueError):  # HTTPError and socket.timeout are subclasses
        raise BusinessRuleError(UNAVAILABLE_MESSAGE) from None


def _number(value) -> float:
    number = float(value)
    if number != number:
        raise ValueError("NaN")
    return number


def geocode(query: str, limit: int = 5) -> list[dict]:
    """Search for places. Returns [{"label", "lat", "lng"}, ...] (possibly empty)."""
    query = " ".join((query or "").split())
    if len(query) < QUERY_MIN_LENGTH:
        raise BusinessRuleError(f"Please type at least {QUERY_MIN_LENGTH} characters to search.")
    if len(query) > QUERY_MAX_LENGTH:
        raise BusinessRuleError(f"Search text must be at most {QUERY_MAX_LENGTH} characters.")
    limit = max(1, min(int(limit), 10))
    countries = current_app.config["GEOCODER_COUNTRY_CODES"]

    key = ("geocode", query.casefold(), limit, countries)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    params = {"q": query, "format": "jsonv2", "limit": limit}
    if countries:
        params["countrycodes"] = countries
    _wait_for_turn("geocoder")
    data = _fetch_json(f"{current_app.config['GEOCODER_URL'].rstrip('/')}/search?{urlencode(params)}")
    if not isinstance(data, list):
        raise BusinessRuleError(UNAVAILABLE_MESSAGE)

    results = []
    for item in data:
        try:
            label = str(item["display_name"]).strip()
            lat, lng = _number(item["lat"]), _number(item["lon"])
            _, lat, lng = clean_point(label[:255], lat, lng, "Result")
        except (KeyError, TypeError, ValueError, BusinessRuleError):
            continue  # skip malformed entries instead of failing the whole search
        results.append({"label": label, "lat": lat, "lng": lng})
    _cache_set(key, results)
    return results


def reverse_geocode(lat, lng) -> str | None:
    """A readable label for a point, or None if the service knows no place there."""
    _, lat, lng = clean_point("point", lat, lng, "Point")
    if lat is None:
        raise BusinessRuleError("Point: both latitude and longitude are needed.")

    key = ("reverse", lat, lng)
    cached = _cache_get(key)
    if cached is not None:
        return cached or None  # "" is cached to remember "no place here"

    params = {"lat": lat, "lon": lng, "format": "jsonv2", "zoom": 17}
    _wait_for_turn("geocoder")
    data = _fetch_json(f"{current_app.config['GEOCODER_URL'].rstrip('/')}/reverse?{urlencode(params)}")
    if not isinstance(data, dict):
        raise BusinessRuleError(UNAVAILABLE_MESSAGE)
    label = str(data.get("display_name") or "").strip() if "error" not in data else ""
    _cache_set(key, label)
    return label or None


TABLE_MAX_POINTS = 60  # keep one table request small and polite on the public demo server


def get_route_table(points) -> dict:
    """Road distances and durations between every ordered pair of points in ONE routing request (OSRM table).

    points: [(lat, lng), ...] (2 to TABLE_MAX_POINTS). Returns {"distance_m": [[int | None]], "duration_s":
    [[int | None]]}, where row i, column j is the trip from point i to point j and None means no route was found for
    that pair (callers may retry it with get_route). Used by the dataset builder and the zone graph, never per page.
    """
    cleaned = []
    for index, (lat, lng) in enumerate(points or ()):
        _, lat, lng = clean_point(f"point {index + 1}", lat, lng, "Point")
        if lat is None:
            raise BusinessRuleError("Every point needs both coordinates.")
        cleaned.append((lat, lng))
    if not 2 <= len(cleaned) <= TABLE_MAX_POINTS:
        raise BusinessRuleError(f"A route table needs between 2 and {TABLE_MAX_POINTS} points.")

    key = ("table", tuple(cleaned))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    coordinates = quote(";".join(f"{lng},{lat}" for lat, lng in cleaned), safe=",;.-")
    params = urlencode({"annotations": "distance,duration"})
    _wait_for_turn("routing")
    data = _fetch_json(f"{current_app.config['ROUTING_URL'].rstrip('/')}/table/v1/driving/{coordinates}?{params}")

    def matrix(name):
        rows = data[name]
        if len(rows) != len(cleaned) or any(len(row) != len(cleaned) for row in rows):
            raise ValueError("wrong shape")
        return [[None if value is None else int(round(_number(value))) for value in row] for row in rows]

    try:
        if data.get("code") != "Ok":
            raise ValueError(data.get("code"))
        result = {"distance_m": matrix("distances"), "duration_s": matrix("durations")}
    except (AttributeError, KeyError, TypeError, ValueError):
        raise BusinessRuleError(UNAVAILABLE_MESSAGE) from None
    _cache_set(key, result)
    return result


def get_route_via(points) -> dict:
    """Driving route through several stops in order (origin, stops..., destination), ONE routing request.

    Returns {"distance_m", "duration_s", "legs": [{"distance_m", "duration_s"}, ...]} without geometry. Used to
    measure a driver's detour (origin -> pickup -> drop-off -> destination). Errors as get_route.
    """
    cleaned = []
    for index, (lat, lng) in enumerate(points or ()):
        _, lat, lng = clean_point(f"stop {index + 1}", lat, lng, "Stop")
        if lat is None:
            raise BusinessRuleError("Every stop needs both coordinates.")
        cleaned.append((lat, lng))
    if not 2 <= len(cleaned) <= 10:
        raise BusinessRuleError("A route needs between 2 and 10 stops.")

    key = ("via", tuple(cleaned))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    coordinates = quote(";".join(f"{lng},{lat}" for lat, lng in cleaned), safe=",;.-")
    _wait_for_turn("routing")
    data = _fetch_json(f"{current_app.config['ROUTING_URL'].rstrip('/')}/route/v1/driving/{coordinates}?overview=false")
    try:
        if data.get("code") != "Ok":
            raise ValueError(data.get("code"))
        route = data["routes"][0]
        legs = [{"distance_m": int(round(_number(leg["distance"]))), "duration_s": int(round(_number(leg["duration"])))}
                for leg in route["legs"]]
        if len(legs) != len(cleaned) - 1:
            raise ValueError("legs")
        result = {"distance_m": int(round(_number(route["distance"]))),
                  "duration_s": int(round(_number(route["duration"]))), "legs": legs}
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        raise BusinessRuleError(UNAVAILABLE_MESSAGE) from None
    _cache_set(key, result)
    return result


def get_route(origin_lat, origin_lng, dest_lat, dest_lng) -> dict:
    """Driving route: {"points": [[lat, lng], ...], "distance_m": int, "duration_s": int}."""
    _, origin_lat, origin_lng = clean_point("origin", origin_lat, origin_lng, "Origin")
    _, dest_lat, dest_lng = clean_point("destination", dest_lat, dest_lng, "Destination")
    if origin_lat is None or dest_lat is None:
        raise BusinessRuleError("A route needs coordinates for both points.")

    key = ("route", origin_lat, origin_lng, dest_lat, dest_lng)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    # OSRM expects lng,lat order in the URL.
    coordinates = quote(f"{origin_lng},{origin_lat};{dest_lng},{dest_lat}", safe=",;.-")
    params = urlencode({"overview": "simplified", "geometries": "geojson"})
    _wait_for_turn("routing")
    data = _fetch_json(f"{current_app.config['ROUTING_URL'].rstrip('/')}/route/v1/driving/{coordinates}?{params}")
    try:
        if data.get("code") != "Ok":
            raise ValueError(data.get("code"))
        route = data["routes"][0]
        # GeoJSON is [lng, lat]; the app and Leaflet use [lat, lng].
        points = [[round(_number(lat), COORDINATE_DECIMALS), round(_number(lng), COORDINATE_DECIMALS)]
                  for lng, lat in route["geometry"]["coordinates"]]
        result = {"points": points, "distance_m": int(round(_number(route["distance"]))),
                  "duration_s": int(round(_number(route["duration"])))}
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        raise BusinessRuleError(UNAVAILABLE_MESSAGE) from None
    if len(points) < 2:
        raise BusinessRuleError(UNAVAILABLE_MESSAGE)
    _cache_set(key, result)
    return result
