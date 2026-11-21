import socket
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from app.exceptions import BusinessRuleError
from app.services import geo_service
from app.services.validation import clean_point

NOMINATIM_RESULTS = [
    {"display_name": "Arkan Plaza, Sheikh Zayed, Giza, Egypt", "lat": "30.0225312", "lon": "30.9787654"},
    {"display_name": "Badya University, 6th of October, Egypt", "lat": "29.98", "lon": "30.94"},
    {"display_name": "Broken entry without coordinates"},
    {"display_name": "Out of range", "lat": "123", "lon": "30"},
]

OSRM_ROUTE = {
    "code": "Ok",
    "routes": [{
        "distance": 24123.4,
        "duration": 2101.6,
        "geometry": {"type": "LineString", "coordinates": [[30.97877, 30.02253], [30.95, 30.0], [30.94, 29.98]]},
    }],
}


def query_of(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


# ---- Coordinate validation (shared) --------------------------------------------------------------


@pytest.mark.parametrize(("lat", "lng", "message"), [
    (91, 30, "latitude must be a number between -90 and 90"),
    (-90.0001, 30, "latitude must be a number between -90 and 90"),
    (30, 180.5, "longitude must be a number between -180 and 180"),
    (30, -181, "longitude must be a number between -180 and 180"),
    ("abc", 30, "latitude"),
    (30, "nan", "longitude"),
    ("inf", 30, "latitude"),
    (True, 30, "latitude"),
])
def test_out_of_range_or_invalid_coordinates_are_rejected(lat, lng, message):
    with pytest.raises(BusinessRuleError, match=message):
        clean_point("Arkan Plaza", lat, lng, "Pickup point")


@pytest.mark.parametrize(("lat", "lng"), [(30.1, None), (None, 31.2), ("30.1", ""), ("", "31.2")])
def test_only_one_coordinate_is_rejected(lat, lng):
    with pytest.raises(BusinessRuleError, match="both latitude and longitude are needed"):
        clean_point("Arkan Plaza", lat, lng, "Pickup point")


def test_coordinates_are_rounded_to_5_decimals():
    text, lat, lng = clean_point("  Arkan Plaza  ", "30.0225312987", -31.123456789, "Pickup point")

    assert (text, lat, lng) == ("Arkan Plaza", 30.02253, -31.12346)


def test_boundary_values_are_allowed():
    assert clean_point("Pole", 90, 180, "Point")[1:] == (90.0, 180.0)
    assert clean_point("Pole", -90, -180, "Point")[1:] == (-90.0, -180.0)


def test_point_without_coordinates_is_valid_with_or_without_text():
    assert clean_point("Just text", None, None, "Point") == ("Just text", None, None)
    assert clean_point("", "", "", "Point") == ("", None, None)


def test_coordinates_without_text_are_rejected():
    with pytest.raises(BusinessRuleError, match="type a short description"):
        clean_point("   ", 30, 31, "Pickup point")


def test_point_text_is_limited_to_255_characters():
    with pytest.raises(BusinessRuleError, match="at most 255"):
        clean_point("x" * 256, None, None, "Pickup point")


# ---- geocode -----------------------------------------------------------------------------------


@pytest.mark.parametrize("query", ["", "  ", "ab", " a  ", "\tab\n"])
def test_geocode_rejects_too_short_query(app, query):
    with pytest.raises(BusinessRuleError, match="at least 3 characters"):
        geo_service.geocode(query)


def test_geocode_rejects_too_long_query(app):
    with pytest.raises(BusinessRuleError, match="at most 200 characters"):
        geo_service.geocode("x" * 201)


def test_geocode_parses_response_and_skips_bad_entries(app, fake_urlopen):
    fake_urlopen(lambda url: NOMINATIM_RESULTS)

    results = geo_service.geocode("  arkan   plaza ")

    assert results == [
        {"label": "Arkan Plaza, Sheikh Zayed, Giza, Egypt", "lat": 30.02253, "lng": 30.97877},
        {"label": "Badya University, 6th of October, Egypt", "lat": 29.98, "lng": 30.94},
    ]


def test_geocode_sends_user_agent_timeout_and_country_bias(app, fake_urlopen):
    calls = fake_urlopen(lambda url: [])
    app.config["MAP_USER_AGENT"] = "Wnesny-Test/9.9 (contact: test@example.invalid)"

    geo_service.geocode("Arkan Plaza", limit=3)

    [call] = calls
    request = call["request"]
    assert request.get_header("User-agent") == "Wnesny-Test/9.9 (contact: test@example.invalid)"
    assert call["timeout"] == 5
    assert request.full_url.startswith("https://nominatim.openstreetmap.org/search?")
    params = query_of(request.full_url)
    assert params == {"q": "Arkan Plaza", "format": "jsonv2", "limit": "3", "countrycodes": "eg"}


def test_geocode_country_bias_can_be_changed_or_disabled(app, fake_urlopen):
    calls = fake_urlopen(lambda url: [])
    app.config["GEOCODER_COUNTRY_CODES"] = ""

    geo_service.geocode("Eiffel Tower")

    assert "countrycodes" not in query_of(calls[0]["request"].full_url)


def test_second_identical_query_is_served_from_cache(app, fake_urlopen):
    calls = fake_urlopen(lambda url: NOMINATIM_RESULTS)

    first = geo_service.geocode("Arkan Plaza")
    second = geo_service.geocode("  ARKAN plaza ")  # same query after normalising

    assert first == second
    assert len(calls) == 1
    geo_service.geocode("Badya University")
    assert len(calls) == 2


def test_cache_entries_expire(app, fake_urlopen, monkeypatch):
    calls = fake_urlopen(lambda url: [])
    now = [1000.0]
    monkeypatch.setattr(geo_service, "_clock", lambda: now[0])

    geo_service.geocode("Arkan Plaza")
    now[0] += app.config["GEO_CACHE_TTL_SECONDS"] + 1
    geo_service.geocode("Arkan Plaza")

    assert len(calls) == 2


def test_empty_result_list_is_valid_and_cached(app, fake_urlopen):
    calls = fake_urlopen(lambda url: [])

    assert geo_service.geocode("Nowhere at all") == []
    assert geo_service.geocode("Nowhere at all") == []
    assert len(calls) == 1


# ---- reverse_geocode ---------------------------------------------------------------------------


def test_reverse_geocode_returns_label(app, fake_urlopen):
    calls = fake_urlopen(lambda url: {"display_name": "Arkan Plaza, Sheikh Zayed"})

    assert geo_service.reverse_geocode("30.0225312", "30.9787654") == "Arkan Plaza, Sheikh Zayed"
    params = query_of(calls[0]["request"].full_url)
    assert (params["lat"], params["lon"]) == ("30.02253", "30.97877")  # rounded before sending


def test_reverse_geocode_unknown_place_returns_none_and_is_cached(app, fake_urlopen):
    calls = fake_urlopen(lambda url: {"error": "Unable to geocode"})

    assert geo_service.reverse_geocode(10, 10) is None
    assert geo_service.reverse_geocode(10, 10) is None
    assert len(calls) == 1


@pytest.mark.parametrize(("lat", "lng"), [(95, 30), (30, None), ("x", "y")])
def test_reverse_geocode_validates_coordinates(app, lat, lng):
    with pytest.raises(BusinessRuleError):
        geo_service.reverse_geocode(lat, lng)


# ---- get_route ---------------------------------------------------------------------------------


def test_get_route_converts_coordinate_order_and_returns_distance_and_time(app, fake_urlopen):
    calls = fake_urlopen(lambda url: OSRM_ROUTE)

    route = geo_service.get_route(30.02253, 30.97877, 29.98, 30.94)

    assert route["points"] == [[30.02253, 30.97877], [30.0, 30.95], [29.98, 30.94]]  # [lat, lng]
    assert route["distance_m"] == 24123
    assert route["duration_s"] == 2102
    url = calls[0]["request"].full_url
    assert "/route/v1/driving/30.97877,30.02253;30.94,29.98?" in url  # OSRM wants lng,lat
    assert query_of(url) == {"overview": "simplified", "geometries": "geojson"}


def test_get_route_is_cached(app, fake_urlopen):
    calls = fake_urlopen(lambda url: OSRM_ROUTE)

    geo_service.get_route(30.02253, 30.97877, 29.98, 30.94)
    geo_service.get_route(30.02253, 30.97877, 29.98, 30.94)

    assert len(calls) == 1


@pytest.mark.parametrize("payload", [
    {"code": "NoRoute", "routes": []},
    {"code": "Ok", "routes": []},
    {"code": "Ok", "routes": [{"distance": 1, "duration": 1, "geometry": {"coordinates": [[1, 2]]}}]},
    {"code": "Ok", "routes": [{"geometry": {"coordinates": [[1, 2], [3, 4]]}}]},
    ["not", "a", "dict"],
])
def test_get_route_bad_response_becomes_business_rule_error(app, fake_urlopen, payload):
    fake_urlopen(lambda url: payload)

    with pytest.raises(BusinessRuleError, match="The map service is unavailable"):
        geo_service.get_route(30.0, 31.0, 30.1, 31.1)


def test_get_route_needs_both_points(app):
    with pytest.raises(BusinessRuleError, match="both points"):
        geo_service.get_route(30.0, 31.0, None, None)


# ---- Network failures --------------------------------------------------------------------------


@pytest.mark.parametrize("error", [
    URLError("Name or service not known"),
    socket.timeout("timed out"),
    TimeoutError("timed out"),
    ConnectionResetError("reset"),
    HTTPError("https://nominatim.openstreetmap.org/search", 429, "Too Many Requests", {}, None),
])
@pytest.mark.parametrize("call", [
    lambda: geo_service.geocode("Arkan Plaza"),
    lambda: geo_service.reverse_geocode(30, 31),
    lambda: geo_service.get_route(30, 31, 30.1, 31.1),
])
def test_network_errors_and_timeouts_become_business_rule_error(app, fake_urlopen, error, call):
    def fail(url):
        raise error

    fake_urlopen(fail)

    with pytest.raises(BusinessRuleError, match="The map service is unavailable. You can still type the address manually."):
        call()


def test_invalid_json_becomes_business_rule_error(app, fake_urlopen):
    fake_urlopen(lambda url: b"<html>Service down</html>")

    with pytest.raises(BusinessRuleError, match="The map service is unavailable"):
        geo_service.geocode("Arkan Plaza")


def test_errors_are_not_cached(app, fake_urlopen):
    state = {"fail": True}

    def responder(url):
        if state["fail"]:
            raise URLError("down")
        return []

    calls = fake_urlopen(responder)
    with pytest.raises(BusinessRuleError):
        geo_service.geocode("Arkan Plaza")
    state["fail"] = False

    assert geo_service.geocode("Arkan Plaza") == []
    assert len(calls) == 2


# ---- Server-side rate limit --------------------------------------------------------------------


def test_geocoder_is_limited_to_one_request_per_second(app, fake_urlopen, monkeypatch):
    fake_urlopen(lambda url: {"display_name": "Somewhere"} if "/reverse?" in url else [])
    now = [100.0]
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(round(seconds, 3))
        now[0] += seconds

    monkeypatch.setattr(geo_service, "_clock", lambda: now[0])
    monkeypatch.setattr(geo_service, "_sleep", fake_sleep)

    geo_service.geocode("First place")       # t=100.0: no wait
    now[0] += 0.3
    geo_service.geocode("Second place")      # t=100.3: must wait 0.7 s
    geo_service.reverse_geocode(30, 31)      # immediately after: waits a full second (same service)
    now[0] += 5
    geo_service.geocode("Third place")       # long after: no wait
    geo_service.geocode("Third place")       # cached: no request, no wait

    assert sleeps == [0.7, 1.0]


def test_routing_has_its_own_rate_limit(app, fake_urlopen, monkeypatch):
    fake_urlopen(lambda url: OSRM_ROUTE if "/route/" in url else [])
    sleeps = []
    monkeypatch.setattr(geo_service, "_clock", lambda: 50.0)
    monkeypatch.setattr(geo_service, "_sleep", lambda s: sleeps.append(s))

    geo_service.geocode("Some place")
    geo_service.get_route(30, 31, 30.1, 31.1)  # different service: no wait
    geo_service.get_route(30, 31, 30.2, 31.2)  # same service, same instant: waits

    assert sleeps == [1.0]
