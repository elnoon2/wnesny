"""The Cairo and Giza zone graph and Dijkstra's shortest path on it.

Graph: one node per zone (its first public point in simulation/zones_cairo_giza.json). The stored road
routes (OSRM, simulation/reference/zone_routes.json, loaded by `flask load-zones`) give every directed pair a
road distance. The graph keeps, for each zone, directed edges to its GRAPH_NEIGHBOURS nearest zones by road distance,
plus the reverse of each of those edges, so it is a sparse "neighbouring zones" network. Edge weight = road distance
in kilometres. Every other stored pair is kept as a direct connection for comparison only.

This is "Shortest path in the zone graph": a path between zone points over neighbouring zones, not a street route.
Street routes for real pickup and drop-off points come from OSRM in the booking flow (fare_service.create_quote).
"""

import heapq
import json
from pathlib import Path

from sqlalchemy import delete, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Zone, ZoneRoute

GRAPH_NEIGHBOURS = 3
PROJECT = Path(__file__).resolve().parents[2]
CATALOG_PATH = PROJECT / "simulation" / "zones_cairo_giza.json"
ROUTES_PATH = PROJECT / "simulation" / "reference" / "zone_routes.json"
LABEL = "Shortest path in the zone graph"


# ---- Pure graph code -------------------------------------------------------------------------------------------


def choose_graph_edges(distances: dict[tuple[str, str], float], neighbours: int = GRAPH_NEIGHBOURS) -> set:
    """Directed edges: each node to its `neighbours` nearest by distance, plus the reverse of each such edge."""
    nodes = {a for a, _ in distances} | {b for _, b in distances}
    edges = set()
    for node in nodes:
        outgoing = sorted(((d, b) for (a, b), d in distances.items() if a == node), key=lambda x: (x[0], x[1]))
        for _, other in outgoing[:neighbours]:
            edges.add((node, other))
    edges |= {(b, a) for a, b in edges if (b, a) in distances}
    return edges


def dijkstra(graph: dict[str, dict[str, float]], source: str, target: str) -> tuple[float, list[str]] | None:
    """Shortest path by total edge weight (non-negative weights). Returns (total, [source, ..., target]) or None
    when the target cannot be reached. Ties are broken by node name, so the answer is deterministic."""
    if source == target:
        return 0.0, [source]
    best = {source: 0.0}
    previous: dict[str, str] = {}
    queue = [(0.0, source)]
    done = set()
    while queue:
        cost, node = heapq.heappop(queue)
        if node in done:
            continue
        done.add(node)
        if node == target:
            path = [target]
            while path[-1] != source:
                path.append(previous[path[-1]])
            return cost, path[::-1]
        for other, weight in sorted(graph.get(node, {}).items()):
            if weight < 0:
                raise ValueError("Dijkstra needs non-negative weights")
            new_cost = cost + weight
            if new_cost < best.get(other, float("inf")):
                best[other] = new_cost
                previous[other] = node
                heapq.heappush(queue, (new_cost, other))
    return None


# ---- Database ---------------------------------------------------------------------------------------------------


def load_zones(catalog_path: Path = CATALOG_PATH, routes_path: Path = ROUTES_PATH) -> dict:
    """Replace the zones and zone routes with the catalog and the stored OSRM matrix (one transaction)."""
    catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
    matrix = json.loads(Path(routes_path).read_text(encoding="utf-8"))
    verified = bool(matrix.get("verified", False))
    source = f"{matrix['source']} (retrieved {matrix.get('retrieved', 'unknown')})"[:255]
    representative = {}  # zone slug -> point id of its first point
    for point in matrix["points"]:
        representative.setdefault(point["zone"], point["id"])
    try:
        db.session.execute(delete(ZoneRoute))
        db.session.execute(delete(Zone))
        zones = {}
        for item in catalog["zones"]:
            if item["slug"] not in representative:
                continue
            first = item["points"][0]
            zone = Zone(slug=item["slug"], name_en=item["name_en"], name_ar=item["name_ar"],
                        governorate=item["governorate"], point_name=first["name"], lat=first["lat"], lng=first["lng"],
                        source=f"{first['source']['provider']}: {first['source']['query']}"[:255])
            db.session.add(zone)
            zones[item["slug"]] = zone
        db.session.flush()
        wanted = {pid: slug for slug, pid in representative.items() if slug in zones}
        distances = {}
        rows = {}
        for route in matrix["routes"]:
            a, b = wanted.get(route["from"]), wanted.get(route["to"])
            if a and b and a != b:
                distances[(a, b)] = route["distance_m"]
                rows[(a, b)] = route
        edges = choose_graph_edges(distances)
        for (a, b), route in rows.items():
            db.session.add(ZoneRoute(from_zone_id=zones[a].id, to_zone_id=zones[b].id, distance_m=route["distance_m"],
                                     duration_s=route["duration_s"], is_graph_edge=(a, b) in edges,
                                     verified=verified, source=source))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {"zones": len(zones), "routes": len(rows), "graph_edges": len(edges)}


def list_zones() -> list[Zone]:
    return list(db.session.scalars(select(Zone).order_by(Zone.name_en)))


def _routes() -> list[ZoneRoute]:
    return list(db.session.scalars(select(ZoneRoute)))


def shortest_path(from_slug: str, to_slug: str) -> dict:
    """Dijkstra on the zone graph (weights in km), with the direct connection for comparison when there is one."""
    zones = {z.slug: z for z in list_zones()}
    if not zones:
        raise BusinessRuleError("No zones are loaded yet. Run `flask load-zones`.")
    if from_slug not in zones or to_slug not in zones:
        raise BusinessRuleError("Choose two zones from the list.")
    if from_slug == to_slug:
        raise BusinessRuleError("Choose two different zones.")
    by_id = {z.id: z for z in zones.values()}
    graph: dict[str, dict[str, float]] = {}
    routes = {}
    for route in _routes():
        a, b = by_id[route.from_zone_id].slug, by_id[route.to_zone_id].slug
        routes[(a, b)] = route
        if route.is_graph_edge:
            graph.setdefault(a, {})[b] = route.distance_m / 1000
    found = dijkstra(graph, from_slug, to_slug)
    direct = routes.get((from_slug, to_slug))
    result = {
        "label": LABEL,
        "from": zones[from_slug], "to": zones[to_slug],
        "found": found is not None,
        "path": [], "legs": [], "total_km": None, "total_min": None,
        "direct_km": round(direct.distance_m / 1000, 2) if direct else None,
        "direct_min": round(direct.duration_s / 60) if direct else None,
        "direct_is_edge": bool(direct and direct.is_graph_edge),
        "verified": all(r.verified for r in routes.values()),
        "source": next(iter(routes.values())).source if routes else None,
        "edge_count": sum(len(v) for v in graph.values()),
    }
    if found is not None:
        total, path = found
        legs = []
        for a, b in zip(path, path[1:]):
            route = routes[(a, b)]
            legs.append({"from": zones[a], "to": zones[b], "km": round(route.distance_m / 1000, 2),
                         "min": round(route.duration_s / 60)})
        result.update(path=[zones[s] for s in path], legs=legs, total_km=round(total, 2),
                      total_min=sum(leg["min"] for leg in legs))
        if direct:
            result["difference_km"] = round(result["total_km"] - result["direct_km"], 2)
    return result
