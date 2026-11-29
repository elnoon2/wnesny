"""The v3 travel-time matrix the site uses: v2 unchanged inside it, plus the other Cairo and Giza areas. No network."""

import hashlib
import json

import pytest

from app.ai import travel_time as tt
from tools import build_travel_matrix_v3 as v3b
from app.services import ai_matching
from tests.factories import make_user


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def v2():
    return read(tt.V2_POINTS_PATH)["points"], read(tt.V2_MATRIX_PATH)


@pytest.fixture(scope="module")
def v3():
    return read(tt.V3_POINTS_PATH)["points"], read(tt.V3_MATRIX_PATH)


def test_v3_keeps_every_v2_point_and_time_unchanged(v2, v3):
    (p2, m2), (p3, m3) = v2, v3
    n = len(p2)
    assert p3[:n] == p2 and m3["point_ids"][:n] == m2["point_ids"]
    for i in range(n):
        assert m3["minutes"][i][:n] == m2["minutes"][i] and m3["km"][i][:n] == m2["km"][i]


def test_v3_adds_the_new_areas_and_is_complete(v2, v3):
    (p2, _), (p3, m3) = v2, v3
    new = p3[len(p2):]
    zones = {slug for slug, *_ in v3b.EXTRA_AREAS}
    assert new and {p["zone"] for p in new} <= zones and all(p["source"] == "generated_v3" for p in new)
    assert {"matareya", "ain_shams", "shubra", "imbaba", "faisal", "helwan"} <= {p["zone"] for p in new}
    n = len(p3)
    for i in range(n):
        for j in range(n):
            assert m3["minutes"][i][j] is not None and m3["km"][i][j] is not None
            assert (m3["minutes"][i][j] == 0) == (i == j)


def test_v3_files_match_their_recorded_checksums():
    meta = read(tt.V3_META_PATH)
    for path in (tt.V3_POINTS_PATH, tt.V3_MATRIX_PATH):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == meta["sha256"][path.name]
    assert meta["validation"]["ok"] is True and meta["version"] == 3


def test_site_uses_v3_and_the_evaluation_keeps_v2(v2, v3):
    assert len(ai_matching.travel_model().point_ids()) == len(v3[0])
    assert len(tt.TravelTimeModel.from_files().point_ids()) == len(v2[0])   # ai_lab's default


@pytest.mark.parametrize("place", [(30.1213, 31.3140), (30.1311, 31.3186), (30.1200, 31.3150)])
def test_el_matareya_and_ain_shams_are_now_supported(place):
    assert ai_matching.travel_model().nearest(*place).snap_km <= 1.5


@pytest.mark.parametrize("slug", [slug for slug, *_ in v3b.EXTRA_AREAS])
def test_every_listed_area_centre_is_covered(slug):
    _, _, lat, lng = next(area for area in v3b.EXTRA_AREAS if area[0] == slug)
    assert ai_matching.travel_model().nearest(lat, lng).snap_km <= 1.5


def test_pickers_get_the_covered_area(app, client_for):
    page = client_for(make_user()).get("/rides/new").get_data(as_text=True)
    config = json.loads(page.split('<script type="application/json" id="map-config">', 1)[1].split("</script>", 1)[0])
    assert config["coverage"]["radiusKm"] == 1.5
    assert len(config["coverage"]["points"]) == len(ai_matching.travel_model().point_ids())
    assert "The shaded circles are the area Wnesny covers." in page
