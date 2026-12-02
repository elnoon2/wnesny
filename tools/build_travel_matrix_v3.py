"""Build the v3 travel-time matrix for the SITE: the 66 v2 points unchanged, plus points for the other Cairo and
Giza areas the site must cover (EXTRA_AREAS).

    venv\\Scripts\\python -m tools.build_travel_matrix_v3 --dry-run     # print the plan, no network
    venv\\Scripts\\python -m tools.build_travel_matrix_v3               # fetch, validate, write

Why a new version: the one-time final evaluation (protocol v1.2) was run on the v2 matrix, so v2 stays exactly as it
is and ai_lab keeps reading it. The site reads v3 (app/services/ai_matching.travel_model).

What it does:
1. Points: every v2 point first (same order, ids and coordinates), then for each extra area its centre and four ring
   candidates (N, E, S, W at RING_RADIUS_KM), with the same spacing and road checks as v2 (tools/build_travel_matrix).
2. Matrix: the v2 x v2 part is COPIED from travel_matrix_v2.json (no request, no change). Only the new rows and the
   new columns are fetched with OSRM "table", in blocks, one request per MIN_INTERVAL_S, cached in tools/.cache/.
3. New points with no route to or from the others are removed (whole row and column). Validation as in v2, then travel_points_v3.json, travel_matrix_v3.json and travel_matrix_v3.meta.json are written
   atomically, only when every block is present and valid.

Standard library only. Importing this module never touches the network: only main() without --dry-run does.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from tools import build_travel_matrix as v2b

POINTS_V2 = v2b.OUT_DIR / "travel_points_v2.json"
MATRIX_V2 = v2b.OUT_DIR / "travel_matrix_v2.json"
POINTS_FILE = v2b.OUT_DIR / "travel_points_v3.json"
MATRIX_FILE = v2b.OUT_DIR / "travel_matrix_v3.json"
META_FILE = v2b.OUT_DIR / "travel_matrix_v3.meta.json"

# (zone slug, label, centre lat, centre lng). The first two are public squares read from OpenStreetMap; the rest are
# approximate district centres. A centre or ring point that is not within MAX_MOVE_M of a road is dropped, and a point
# closer than MIN_SPACING_KM to one already kept is dropped, so overlapping areas only add what is missing.
# The order is fixed: new areas go at the END so the points already in v3 keep their place.
EXTRA_AREAS = (
    ("matareya", "El Matareya", 30.12130, 31.31400),   # El Matareya Square
    ("ain_shams", "Ain Shams", 30.13110, 31.31860),    # Ain Shams station
    # Cairo
    ("shubra", "Shubra", 30.08500, 31.24500),
    ("rod_el_farag", "Rod El Farag", 30.08000, 31.23500),
    ("shubra_el_kheima", "Shubra El Kheima", 30.12500, 31.24300),
    ("ramses", "Ramses", 30.06250, 31.24700),
    ("bulaq", "Bulaq", 30.06100, 31.23200),
    ("sayeda_zeinab", "El Sayeda Zeinab", 30.03000, 31.23700),
    ("manial", "El Manial", 30.02000, 31.22900),
    ("old_cairo", "Old Cairo", 30.00600, 31.23000),
    ("khalifa", "El Khalifa / Citadel", 30.02900, 31.26100),
    ("azhar", "El Azhar / Gamaleya", 30.04600, 31.26200),
    ("hadayek_el_qobba", "Hadayek El Qobba", 30.08800, 31.28300),
    ("zawya_hamra", "El Zawya El Hamra", 30.11800, 31.26500),
    ("zeitoun", "El Zeitoun", 30.10500, 31.31000),
    ("ezbet_el_nakhl", "Ezbet El Nakhl", 30.14000, 31.32400),
    ("marg", "El Marg", 30.15200, 31.33600),
    ("salam_city", "El Salam City", 30.17000, 31.42000),
    ("nozha", "El Nozha / Sheraton", 30.10400, 31.37200),
    ("nasr_city_east", "Nasr City (10th District)", 30.05000, 31.36500),
    ("katameya", "El Katameya", 29.99500, 31.40800),
    ("rehab", "El Rehab", 30.05900, 31.49300),
    ("madinaty", "Madinaty", 30.10000, 31.64000),
    ("shorouk", "El Shorouk", 30.14300, 31.62900),
    ("dar_el_salam", "Dar El Salam", 29.98500, 31.24200),
    ("basatin", "El Basatin", 29.98500, 31.27000),
    ("zahraa_maadi", "Zahraa El Maadi", 29.96400, 31.31200),
    ("tora", "Tora", 29.93300, 31.27700),
    ("maasara", "El Maasara", 29.90500, 31.29300),
    ("helwan", "Helwan", 29.85000, 31.33400),
    ("may_15", "15th of May City", 29.85500, 31.38000),
    # Giza
    ("agouza", "El Agouza", 30.05600, 31.21500),
    ("imbaba", "Imbaba", 30.07600, 31.20800),
    ("warraq", "El Warraq", 30.09600, 31.21100),
    ("bulaq_dakrour", "Bulaq El Dakrour", 30.03800, 31.18500),
    ("faisal", "Faisal", 30.00100, 31.16500),
    ("omraneya", "El Omraneya", 29.99300, 31.20100),
    ("mounib", "El Mounib", 29.98000, 31.21200),
    ("hawamdeya", "El Hawamdeya", 29.90000, 31.25800),
    ("hadayek_el_ahram", "Hadayek El Ahram", 29.96500, 31.09000),
    ("smart_village", "Smart Village", 30.07100, 31.01700),
)


def load_v2() -> tuple[list, list, list]:
    """(points, minutes, km) of v2, exactly as stored."""
    points = json.loads(POINTS_V2.read_text(encoding="utf-8"))["points"]
    matrix = json.loads(MATRIX_V2.read_text(encoding="utf-8"))
    if matrix["point_ids"] != [p["id"] for p in points]:
        raise SystemExit("travel_points_v2.json and travel_matrix_v2.json disagree: stop.")
    kept = [v2b.TravelPoint(p["id"], p["zone"], p["lat"], p["lng"], p["source"], p["moved_m"]) for p in points]
    return kept, matrix["minutes"], matrix["km"]


def extra_candidates() -> list[tuple[str, str, float, float]]:
    """(id, zone, lat, lng): each area's centre, then its ring, in a fixed order."""
    found = []
    for slug, _, lat, lng in EXTRA_AREAS:
        found.append((f"{slug}:0", slug, lat, lng))
        for label, bearing in v2b.BEARINGS:
            c_lat, c_lng = v2b.destination_point(lat, lng, bearing, v2b.RING_RADIUS_KM)
            found.append((f"{slug}:{label}", slug, c_lat, c_lng))
    return found


def select_points(base: list, nearest: v2b.NearestFn, log: Callable[[str], None] = print) -> list:
    """v2 points, then every extra candidate that passes the spacing check, moves at most MAX_MOVE_M onto a road,
    and still passes the spacing check after the move (same rules as v2)."""
    kept = list(base)
    for point_id, zone, lat, lng in extra_candidates():
        clash = v2b.too_close(lat, lng, kept)
        if clash:
            log(f"drop {point_id}: closer than {v2b.MIN_SPACING_KM} km to {clash}")
            continue
        road_lat, road_lng = nearest(lat, lng)
        moved_m = v2b.haversine_km(lat, lng, road_lat, road_lng) * 1000
        if moved_m > v2b.MAX_MOVE_M:
            log(f"drop {point_id}: the nearest road is {moved_m:.0f} m away (limit {v2b.MAX_MOVE_M:.0f} m)")
            continue
        clash = v2b.too_close(road_lat, road_lng, kept)
        if clash:
            log(f"drop {point_id}: after moving onto the road it is closer than {v2b.MIN_SPACING_KM} km to {clash}")
            continue
        kept.append(v2b.TravelPoint(point_id, zone, round(road_lat, 5), round(road_lng, 5), "generated_v3",
                                    round(moved_m, 1)))
    return kept


def new_blocks(old_count: int, total: int, size: int) -> list[tuple[range, range]]:
    """Blocks covering the new rows (all columns) and the new columns of the old rows: nothing of v2 x v2."""
    new = range(old_count, total)
    if not new:
        return []
    every = [range(s, min(s + size, total)) for s in range(0, total, size)]
    old = [range(s, min(s + size, old_count)) for s in range(0, old_count, size)]
    new_parts = [range(s, min(s + size, total)) for s in range(old_count, total, size)]
    return [(rows, cols) for rows in new_parts for cols in every] + \
           [(rows, cols) for rows in old for cols in new_parts]


def merge(old_minutes: list, old_km: list, total: int, answers: list) -> tuple[list, list]:
    """The full matrices: v2 values copied, fetched blocks on top of the empty new rows and columns."""
    minutes, km = v2b.assemble(total, answers)
    for i, row in enumerate(old_minutes):
        for j, value in enumerate(row):
            minutes[i][j] = value
            km[i][j] = old_km[i][j]
    return minutes, km


def drop_unreachable(old_count: int, points: list, minutes: list, km: list,
                     log: Callable[[str], None] = print) -> tuple[list, list, list]:
    """Remove NEW points that OSRM could not route to or from any other point (a road piece with no way in or out).
    Only whole rows and columns are removed, so every kept value is exactly as fetched and v2 is untouched."""
    n = len(points)
    dead = [i for i in range(old_count, n)
            if all(minutes[i][j] is None for j in range(n) if j != i)
            or all(minutes[j][i] is None for j in range(n) if j != i)]
    for i in dead:
        log(f"drop {points[i].id}: no route to or from the other points")
    keep = [i for i in range(n) if i not in set(dead)]
    return ([points[i] for i in keep], [[minutes[i][j] for j in keep] for i in keep],
            [[km[i][j] for j in keep] for i in keep])


def versioned(text: str) -> str:
    data = json.loads(text)
    data["version"] = 3
    return json.dumps(data, indent=1) + "\n" if "points" in data else json.dumps(data, separators=(",", ":")) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the v3 travel-time matrix (see the module docstring).")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and stop (no network)")
    parser.add_argument("--server", default=os.environ.get("ROUTING_URL", v2b.DEFAULT_SERVER))
    parser.add_argument("--block-size", type=int, default=v2b.BLOCK_SIZE)
    args = parser.parse_args(argv)

    base, old_minutes, old_km = load_v2()
    candidates = extra_candidates()
    upper = len(base) + len(candidates)
    requests = len(candidates) + len(new_blocks(len(base), upper, args.block_size))
    print(f"Plan: {len(base)} v2 points kept as they are, up to {len(candidates)} new points; at most {requests} "
          f"requests, one per {v2b.MIN_INTERVAL_S} s (about {requests * v2b.MIN_INTERVAL_S / 60:.1f} minutes).")
    if args.dry_run:
        return 0

    started = time.monotonic()
    client = v2b.PoliteClient(args.server, v2b.user_agent())
    try:
        points = select_points(base, v2b.osrm_nearest(client))
        added = len(points) - len(base)
        print(f"{len(points)} points ({added} new).")
        digest = v2b.point_set_digest(points)
        answers = []
        for number, (rows, cols) in enumerate(new_blocks(len(base), len(points), args.block_size), start=1):
            print(f"  block {number}: sources {rows.start}-{rows.stop - 1}, destinations {cols.start}-{cols.stop - 1}")
            answers.append((rows, cols, v2b.fetch_block(client, points, rows, cols, digest)))
    except v2b.FetchStopped as error:
        print(f"STOPPED: {error}\nNothing was written. Cached responses are kept in {v2b.CACHE_DIR}.")
        return 2

    minutes, km = merge(old_minutes, old_km, len(points), answers)
    points, minutes, km = drop_unreachable(len(base), points, minutes, km)
    report = v2b.validate(minutes, km)
    print("Validation:", json.dumps(report))
    if not report["ok"]:
        print("STOPPED: the matrix failed validation. Nothing was written.")
        return 3

    v2b.write_atomically(POINTS_FILE, versioned(v2b.points_json(points)))
    v2b.write_atomically(MATRIX_FILE, versioned(v2b.matrix_json(points, minutes, km)))
    meta = {"version": 3, "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "server": args.server, "osrm_data_version": client.data_version, "profile": "driving",
            "requests_this_run": client.requests, "block_size": args.block_size, "point_count": len(points),
            "v2_points_copied": len(base), "new_points": len(points) - len(base),
            "extra_areas": [{"zone": s, "label": label, "lat": lat, "lng": lng} for s, label, lat, lng in EXTRA_AREAS],
            "v2_part": "copied unchanged from travel_matrix_v2.json",
            "ring_radius_km": v2b.RING_RADIUS_KM, "min_spacing_km": v2b.MIN_SPACING_KM, "max_move_m": v2b.MAX_MOVE_M,
            "validation": report,
            "sha256": {POINTS_FILE.name: v2b.sha256_of(POINTS_FILE), MATRIX_FILE.name: v2b.sha256_of(MATRIX_FILE)}}
    v2b.write_atomically(META_FILE, json.dumps(meta, indent=1) + "\n")
    print(f"Done in {(time.monotonic() - started) / 60:.1f} minutes, {client.requests} requests this run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
