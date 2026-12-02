"""Zone graph: Dijkstra (pure), graph edges, loading the stored OSRM matrix (offline) and the page."""

import json

import pytest

from app.exceptions import BusinessRuleError
from app.models import Zone, ZoneRoute
from app.services import zone_service


def test_dijkstra_finds_the_cheapest_path_not_the_fewest_hops():
    graph = {"A": {"B": 1, "C": 10}, "B": {"C": 2}, "C": {}}
    assert zone_service.dijkstra(graph, "A", "C") == (3, ["A", "B", "C"])


def test_dijkstra_respects_direction_and_reports_unreachable():
    graph = {"A": {"B": 1}, "B": {}}
    assert zone_service.dijkstra(graph, "B", "A") is None
    assert zone_service.dijkstra(graph, "A", "A") == (0.0, ["A"])


def test_dijkstra_refuses_negative_weights():
    with pytest.raises(ValueError):
        zone_service.dijkstra({"A": {"B": -1}}, "A", "B")


def test_graph_edges_are_nearest_neighbours_plus_reverse():
    d = {("A", "B"): 1, ("A", "C"): 5, ("A", "D"): 9, ("B", "A"): 1, ("B", "C"): 2, ("B", "D"): 8,
         ("C", "A"): 5, ("C", "B"): 2, ("C", "D"): 3, ("D", "A"): 9, ("D", "B"): 8, ("D", "C"): 3}
    edges = zone_service.choose_graph_edges(d, neighbours=1)
    assert ("A", "B") in edges and ("C", "B") in edges and ("D", "C") in edges and ("C", "D") in edges
    assert ("A", "D") not in edges


def _fixture_files(tmp_path):
    """A labelled UNVERIFIED fixture (hand-made numbers, not OSRM) with three zones on a line."""
    zones = {"zones": [
        {"slug": s, "name_en": s.title(), "name_ar": s, "governorate": "Cairo",
         "points": [{"name": f"{s} point", "lat": 30.0, "lng": 31.0 + i / 10,
                     "source": {"provider": "test fixture", "query": "none"}}]}
        for i, s in enumerate(("west", "middle", "east"))]}
    points = [{"id": f"{s}:0", "zone": s, "name": f"{s} point", "lat": 30.0, "lng": 31.0} for s in ("west", "middle", "east")]
    d = {("west", "middle"): 4000, ("middle", "east"): 5000, ("west", "east"): 12000}
    routes = []
    for (a, b), m in d.items():
        routes += [{"from": f"{a}:0", "to": f"{b}:0", "distance_m": m, "duration_s": m // 10},
                   {"from": f"{b}:0", "to": f"{a}:0", "distance_m": m, "duration_s": m // 10}]
    matrix = {"source": "UNVERIFIED test fixture", "retrieved": "n/a", "verified": False, "points": points,
              "routes": routes}
    (tmp_path / "zones.json").write_text(json.dumps(zones), encoding="utf-8")
    (tmp_path / "routes.json").write_text(json.dumps(matrix), encoding="utf-8")
    return tmp_path / "zones.json", tmp_path / "routes.json"


def test_shortest_path_with_an_unverified_fixture(app, tmp_path):
    counts = zone_service.load_zones(*_fixture_files(tmp_path))
    assert counts == {"zones": 3, "routes": 6, "graph_edges": 6}  # 2 neighbours each, both ways
    result = zone_service.shortest_path("west", "east")
    assert [z.slug for z in result["path"]] == ["west", "middle", "east"]
    assert result["total_km"] == 9.0 and result["direct_km"] == 12.0
    assert result["label"] == "Shortest path in the zone graph" and result["verified"] is False


def test_loading_the_stored_osrm_matrix_covers_the_requested_areas(app):
    counts = zone_service.load_zones()
    slugs = {z.slug for z in zone_service.list_zones()}
    assert {"haram", "dokki", "mohandessin", "downtown", "nasr_city", "maadi", "new_cairo", "sixth_october",
            "sheikh_zayed"} <= slugs
    assert counts["routes"] == len(slugs) * (len(slugs) - 1)
    # Every pair is connected in the graph.
    for target in slugs - {"dokki"}:
        assert zone_service.shortest_path("dokki", target)["found"]
    result = zone_service.shortest_path("sheikh_zayed", "new_cairo")
    assert result["verified"] and result["total_km"] >= result["direct_km"] - 0.01
    assert Zone.query.count() == len(slugs) and ZoneRoute.query.filter_by(is_graph_edge=True).count() > 0
    # Loading twice replaces, never duplicates.
    zone_service.load_zones()
    assert Zone.query.count() == len(slugs)


def test_bad_zone_choices(app, tmp_path):
    with pytest.raises(BusinessRuleError, match="No zones"):
        zone_service.shortest_path("a", "b")
    zone_service.load_zones(*_fixture_files(tmp_path))
    with pytest.raises(BusinessRuleError, match="two different"):
        zone_service.shortest_path("west", "west")
    with pytest.raises(BusinessRuleError, match="from the list"):
        zone_service.shortest_path("west", "mars")


def test_page_shows_sequence_and_comparison(app, client, tmp_path):
    zone_service.load_zones(*_fixture_files(tmp_path))
    page = client.get("/zones/shortest-path?from=west&to=east").get_data(as_text=True)
    assert "Shortest path in the zone graph" in page and 'id="zone-sequence"' in page
    assert 'id="direct-comparison"' in page and "unverified" in page.lower()
