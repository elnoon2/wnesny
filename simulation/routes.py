"""Road distance and duration for every ordered pair of catalog points, through the app's OSRM integration.

    venv-analysis\\Scripts\\python -m simulation.routes [--retries 2]

One OSRM `table` request covers all pairs (app.services.geo_service.get_route_table, rate-limited to 1 request per
second like every routing call). A pair the table could not route is retried with a single-route request, at most
--retries times; pairs that still fail are logged and left out (the generator skips them). The result is written to
simulation/reference/zone_routes.json and reused by every later step (dataset, zone graph, tests), so the
routing server is not called again until this script is re-run.
"""

import argparse
import json
from datetime import date

from app import create_app
from app.exceptions import BusinessRuleError
from app.services import geo_service
from simulation import paths


def catalog_points(catalog: dict) -> list[dict]:
    points = []
    for zone in catalog["zones"]:
        for index, point in enumerate(zone["points"]):
            points.append({"id": f"{zone['slug']}:{index}", "zone": zone["slug"], "name": point["name"],
                           "lat": point["lat"], "lng": point["lng"]})
    return points


def fetch(points: list[dict], retries: int) -> tuple[list[dict], list[dict]]:
    table = geo_service.get_route_table([(p["lat"], p["lng"]) for p in points])
    routes, failures = [], []
    for i, a in enumerate(points):
        for j, b in enumerate(points):
            if i == j:
                continue
            distance, duration = table["distance_m"][i][j], table["duration_s"][i][j]
            attempts = 0
            while (distance is None or duration is None) and attempts < retries:
                attempts += 1
                try:
                    route = geo_service.get_route(a["lat"], a["lng"], b["lat"], b["lng"])
                    distance, duration = route["distance_m"], route["duration_s"]
                except BusinessRuleError as error:
                    print(f"  retry {attempts} failed for {a['id']} -> {b['id']}: {error.message}")
            if distance is None or duration is None or distance <= 0 or duration <= 0:
                failures.append({"from": a["id"], "to": b["id"], "attempts": attempts + 1})
                continue
            routes.append({"from": a["id"], "to": b["id"], "distance_m": distance, "duration_s": duration})
    return routes, failures


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--retries", type=int, default=2, help="single-route retries per failed pair (bounded)")
    args = parser.parse_args(argv)
    catalog = json.loads(paths.ZONES.read_text(encoding="utf-8"))
    points = catalog_points(catalog)
    app = create_app("development")
    with app.app_context():
        routes, failures = fetch(points, args.retries)
    payload = {
        "source": "OSRM demo server (router.project-osrm.org) via app.services.geo_service.get_route_table; "
                  "car profile, free-flow durations (no live traffic). Map data (c) OpenStreetMap contributors.",
        "retrieved": date.today().isoformat(),
        "verified": True,
        "points": points,
        "routes": routes,
        "failures": failures,
    }
    paths.ROUTE_MATRIX.parent.mkdir(parents=True, exist_ok=True)
    paths.ROUTE_MATRIX.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(routes)} routed pairs, {len(failures)} failed, from {len(points)} points -> {paths.ROUTE_MATRIX}")


if __name__ == "__main__":
    main()
