import pytest
from urllib.error import URLError

from tests.factories import make_user


@pytest.mark.parametrize("url", ["/api/geocode?q=Arkan", "/api/reverse?lat=30&lng=31"])
def test_api_endpoints_need_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_geocode_endpoint_returns_results(app, client_for, fake_urlopen):
    fake_urlopen(lambda url: [{"display_name": "Arkan Plaza", "lat": "30.02", "lon": "30.97"}])

    response = client_for(make_user()).get("/api/geocode?q=Arkan Plaza")

    assert response.status_code == 200
    assert response.get_json() == {"results": [{"label": "Arkan Plaza", "lat": 30.02, "lng": 30.97}]}


def test_geocode_endpoint_short_query_is_400_with_message(app, client_for):
    response = client_for(make_user()).get("/api/geocode?q=ab")

    assert response.status_code == 400
    assert "at least 3 characters" in response.get_json()["error"]


def test_geocode_endpoint_network_error_is_400_with_message(app, client_for, fake_urlopen):
    def fail(url):
        raise URLError("down")

    fake_urlopen(fail)

    response = client_for(make_user()).get("/api/geocode?q=Arkan Plaza")

    assert response.status_code == 400
    assert response.get_json() == {"error": "The map service is unavailable. You can still type the address manually."}


def test_reverse_endpoint_returns_label_or_null(app, client_for, fake_urlopen):
    fake_urlopen(lambda url: {"display_name": "Badya University"} if "lat=30.0" in url else {"error": "none"})
    c = client_for(make_user())

    assert c.get("/api/reverse?lat=30&lng=31").get_json() == {"label": "Badya University"}
    assert c.get("/api/reverse?lat=10&lng=10").get_json() == {"label": None}


@pytest.mark.parametrize("query", ["lat=100&lng=31", "lat=30", "lat=abc&lng=1", ""])
def test_reverse_endpoint_invalid_coordinates_are_400(app, client_for, query):
    response = client_for(make_user()).get(f"/api/reverse?{query}")

    assert response.status_code == 400
    assert "error" in response.get_json()


def test_reverse_endpoint_timeout_is_400(app, client_for, fake_urlopen):
    def fail(url):
        raise TimeoutError("slow")

    fake_urlopen(fail)

    response = client_for(make_user()).get("/api/reverse?lat=30&lng=31")

    assert response.status_code == 400
    assert "unavailable" in response.get_json()["error"]
