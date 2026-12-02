"""Build the v2 travel-time matrix: more stored points, so more of the map is supported.

    venv\\Scripts\\python -m tools.build_travel_matrix --dry-run     # print the plan, no network
    venv\\Scripts\\python -m tools.build_travel_matrix               # fetch, validate, write

Why: with 23 points and a 1 km snap limit only about 6% of the Cairo-Giza box is supported (docs/ai/TRAVEL_TIME.md).
Adding points keeps the snap error small while covering more of the city.

What it does, in order:
1. Points: the 23 existing public points first (same ids, same coordinates), then 4 "ring" candidates around the
   centre of each of the 14 zones (north, east, south, west at RING_RADIUS_KM). A candidate is dropped if it is
   closer than MIN_SPACING_KM to a point already kept (fixed order: zones as in the catalog, then N, E, S, W).
2. Road check: each kept candidate is moved onto the road network with OSRM "nearest". It is kept only if it moved
   by at most MAX_MOVE_M metres; otherwise it is dropped and the reason is printed.
3. Matrix: OSRM "table" in small blocks (BLOCK_SIZE sources by BLOCK_SIZE destinations), at most one request per
   MIN_INTERVAL_S seconds, with retries and exponential backoff. Every response is cached on disk
   (tools/.cache/, git-ignored), so an interrupted run resumes without repeating requests.
4. Validation, then the files app/ai/data/travel_points_v2.json, travel_matrix_v2.json and
   travel_matrix_v2.meta.json are written. They are written ONLY when every block is present and valid, through a
   temporary file and an atomic rename, so the code never reads a half-written matrix.

Network rules (OSRM demo server, https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server, read 2026-11-28):
"Do not exceed 1 request per second", reasonable non-commercial use, a User-Agent that identifies the application.
The docs give no maximum table size, so blocks are kept small; a "TooBig" answer stops the run (nothing is written).

Standard library only. Importing this module never touches the network: only main() without --dry-run does.
"""

import argparse
import hashlib
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ZONE_CATALOG = PROJECT_ROOT / "simulation" / "zones_cairo_giza.json"          # read only
OLD_MATRIX = PROJECT_ROOT / "simulation" / "reference" / "zone_routes.json"   # read only: the 23 point ids
OUT_DIR = PROJECT_ROOT / "app" / "ai" / "data"
POINTS_FILE = OUT_DIR / "travel_points_v2.json"
MATRIX_FILE = OUT_DIR / "travel_matrix_v2.json"
META_FILE = OUT_DIR / "travel_matrix_v2.meta.json"
CACHE_DIR = PROJECT_ROOT / "tools" / ".cache" / "osrm"

DEFAULT_SERVER = "https://router.project-osrm.org"   # same default as app/config.py ROUTING_URL
# Same default as app/config.py MAP_USER_AGENT (a test checks they stay equal).
DEFAULT_USER_AGENT = "Wnesny/1.0 (student project; set MAP_USER_AGENT in .env)"

# Ring geometry. The 23 existing points sit near their zone centres, with a median nearest-neighbour spacing of
# 1.95 km. A ring at 1.3 km puts each new point about 1.3 km from its centre and 1.8 km (1.3 x sqrt 2) from the next
# ring point, so the spacing in the populated zones becomes roughly 1.0 to 1.5 km, as asked.
RING_RADIUS_KM = 1.3
BEARINGS = (("N", 0.0), ("E", 90.0), ("S", 180.0), ("W", 270.0))
MIN_SPACING_KM = 0.6
MAX_MOVE_M = 150.0

BLOCK_SIZE = 20          # 20 sources x 20 destinations: at most 40 coordinates per request
MIN_INTERVAL_S = 1.1     # a little above the demo server's 1 request per second
MAX_ATTEMPTS = 4         # one try plus three retries
BACKOFF_FIRST_S = 2.0    # 2, 4, 8 seconds between attempts
TIMEOUT_S = 30
EARTH_RADIUS_KM = 6371.0088
TRIANGLE_TOLERANCE = 0.05   # report pairs where T(a,c) is more than 5% above T(a,b) + T(b,c)


class FetchStopped(RuntimeError):
    """The server refused or failed in a way we must not work around. Nothing is written."""


@dataclass(frozen=True)
class TravelPoint:
    id: str
    zone: str
    lat: float
    lng: float
    source: str          # "existing" or "generated"
    moved_m: float       # how far OSRM "nearest" moved it onto a road (0 for existing points)


# ---- Geometry (pure) -------------------------------------------------------------------------------------------


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    h = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def destination_point(lat: float, lng: float, bearing_deg: float, distance_km: float) -> tuple[float, float]:
    """The point reached by going distance_km from (lat, lng) on a fixed compass bearing (great circle)."""
    phi, lam = math.radians(lat), math.radians(lng)
    theta, delta = math.radians(bearing_deg), distance_km / EARTH_RADIUS_KM
    phi2 = math.asin(math.sin(phi) * math.cos(delta) + math.cos(phi) * math.sin(delta) * math.cos(theta))
    lam2 = lam + math.atan2(math.sin(theta) * math.sin(delta) * math.cos(phi),
                            math.cos(delta) - math.sin(phi) * math.sin(phi2))
    return round(math.degrees(phi2), 5), round(math.degrees(lam2), 5)


def too_close(lat: float, lng: float, kept: list[TravelPoint], min_km: float = MIN_SPACING_KM) -> Optional[str]:
    """The id of a kept point closer than min_km, or None."""
    for point in kept:
        if haversine_km(lat, lng, point.lat, point.lng) < min_km:
            return point.id
    return None


# ---- Point selection (pure, the "nearest" call is injected) ---------------------------------------------------


def load_existing_points() -> list[TravelPoint]:
    """The 23 points of the old matrix, in their stored order, with their zone."""
    data = json.loads(OLD_MATRIX.read_text(encoding="utf-8"))
    return [TravelPoint(p["id"], p["zone"], p["lat"], p["lng"], "existing", 0.0) for p in data["points"]]


def zone_centres() -> list[tuple[str, float, float]]:
    """(slug, lat, lng) for every zone, in catalog order. A centre is the mean of the zone's points (as the catalog
    defines it)."""
    catalog = json.loads(ZONE_CATALOG.read_text(encoding="utf-8"))
    centres = []
    for zone in catalog["zones"]:
        points = zone["points"]
        centres.append((zone["slug"], sum(p["lat"] for p in points) / len(points),
                        sum(p["lng"] for p in points) / len(points)))
    return centres


def ring_candidates() -> list[tuple[str, str, float, float]]:
    """(id, zone, lat, lng) for every ring candidate, in the fixed order: zones, then N, E, S, W."""
    candidates = []
    for slug, lat, lng in zone_centres():
        for label, bearing in BEARINGS:
            c_lat, c_lng = destination_point(lat, lng, bearing, RING_RADIUS_KM)
            candidates.append((f"{slug}:{label}", slug, c_lat, c_lng))
    return candidates


NearestFn = Callable[[float, float], tuple[float, float]]


def select_points(nearest: NearestFn, log: Callable[[str], None] = print) -> list[TravelPoint]:
    """Existing points first, then each ring candidate that is far enough from every kept point, moved onto a road
    by `nearest` (lat, lng) -> (road_lat, road_lng), and kept only if it moved at most MAX_MOVE_M.

    The spacing is checked before the road check (so no request is wasted) and again after it (the move can bring
    a point closer to another)."""
    kept = load_existing_points()
    for point_id, zone, lat, lng in ring_candidates():
        clash = too_close(lat, lng, kept)
        if clash:
            log(f"drop {point_id}: closer than {MIN_SPACING_KM} km to {clash}")
            continue
        road_lat, road_lng = nearest(lat, lng)
        moved_m = haversine_km(lat, lng, road_lat, road_lng) * 1000
        if moved_m > MAX_MOVE_M:
            log(f"drop {point_id}: the nearest road is {moved_m:.0f} m away (limit {MAX_MOVE_M:.0f} m)")
            continue
        clash = too_close(road_lat, road_lng, kept)
        if clash:
            log(f"drop {point_id}: after moving onto the road it is closer than {MIN_SPACING_KM} km to {clash}")
            continue
        kept.append(TravelPoint(point_id, zone, round(road_lat, 5), round(road_lng, 5), "generated",
                                round(moved_m, 1)))
    return kept


# ---- Plan -----------------------------------------------------------------------------------------------------


def blocks(point_count: int, block_size: int = BLOCK_SIZE) -> list[tuple[range, range]]:
    """Source and destination index ranges covering the whole point_count x point_count matrix."""
    starts = range(0, point_count, block_size)
    return [(range(s, min(s + block_size, point_count)), range(d, min(d + block_size, point_count)))
            for s in starts for d in starts]


def plan_text(candidate_count: int, point_upper_bound: int, block_size: int) -> str:
    table_requests = len(blocks(point_upper_bound, block_size))
    total = candidate_count + table_requests
    return (f"Plan: {point_upper_bound} points at most (23 existing + up to {candidate_count} ring points after the "
            f"spacing check); {candidate_count} 'nearest' requests at most; {table_requests} table blocks of "
            f"{block_size} x {block_size}; at most {total} requests, one per {MIN_INTERVAL_S} s, so at least "
            f"{total * MIN_INTERVAL_S / 60:.1f} minutes. Cached responses are not requested again.")


def dry_run_counts() -> tuple[int, int]:
    """(ring candidates that pass the spacing check without moving, upper bound on the point count). No network."""
    kept = load_existing_points()
    count = 0
    for point_id, zone, lat, lng in ring_candidates():
        if not too_close(lat, lng, kept):
            kept.append(TravelPoint(point_id, zone, lat, lng, "generated", 0.0))
            count += 1
    return count, len(kept)


# ---- Network (only used by main without --dry-run) -----------------------------------------------------------


def user_agent() -> str:
    """MAP_USER_AGENT from the environment, else from the project's .env file, else the app's default."""
    if os.environ.get("MAP_USER_AGENT"):
        return os.environ["MAP_USER_AGENT"]
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("MAP_USER_AGENT="):
                return line.split("=", 1)[1].strip()
    return DEFAULT_USER_AGENT


class PoliteClient:
    """GET JSON with one request per MIN_INTERVAL_S, retries with exponential backoff, and a request counter."""

    def __init__(self, server: str, agent: str):
        self.server = server.rstrip("/")
        self.agent = agent
        self.requests = 0
        self.last_request = None
        self.data_version = None

    def _wait(self) -> None:
        if self.last_request is not None:
            pause = MIN_INTERVAL_S - (time.monotonic() - self.last_request)
            if pause > 0:
                time.sleep(pause)
        self.last_request = time.monotonic()

    def get(self, path: str) -> dict:
        url = f"{self.server}{path}"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait()
            self.requests += 1
            try:
                with urlopen(Request(url, headers={"User-Agent": self.agent, "Accept": "application/json"}),
                             timeout=TIMEOUT_S) as response:
                    data = json.loads(response.read().decode("utf-8"))
            except HTTPError as error:
                body = error.read().decode("utf-8", "replace")[:300]
                if '"TooBig"' in body:
                    raise FetchStopped(f"The server says the request is too big (TooBig): {body}") from None
                if error.code in (429, 500, 502, 503, 504) and attempt < MAX_ATTEMPTS:
                    self._back_off(attempt, f"HTTP {error.code}")
                    continue
                raise FetchStopped(f"HTTP {error.code} for {path[:80]}...: {body}") from None
            except (URLError, TimeoutError, OSError, ValueError) as error:
                if attempt < MAX_ATTEMPTS:
                    self._back_off(attempt, type(error).__name__)
                    continue
                raise FetchStopped(f"Network error after {MAX_ATTEMPTS} attempts: {error}") from None
            if data.get("code") != "Ok":
                raise FetchStopped(f"The server answered {data.get('code')}: {data.get('message')}")
            self.data_version = data.get("data_version", self.data_version)
            return data
        raise FetchStopped("Unreachable")

    def _back_off(self, attempt: int, why: str) -> None:
        pause = BACKOFF_FIRST_S * 2 ** (attempt - 1)
        print(f"  {why}: retrying in {pause:.0f} s (attempt {attempt + 1} of {MAX_ATTEMPTS})")
        time.sleep(pause)


def cached(name: str, fetch: Callable[[], dict]) -> dict:
    """Return the cached response called `name`, or fetch it and store it before returning."""
    path = CACHE_DIR / name
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    data = fetch()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temporary, path)
    return data


def coordinates_text(points: list[tuple[float, float]]) -> str:
    return quote(";".join(f"{lng:.5f},{lat:.5f}" for lat, lng in points), safe=",;.-")


def osrm_nearest(client: PoliteClient) -> NearestFn:
    def nearest(lat: float, lng: float) -> tuple[float, float]:
        name = f"nearest_{lat:.5f}_{lng:.5f}.json"
        data = cached(name, lambda: client.get(f"/nearest/v1/driving/{coordinates_text([(lat, lng)])}?number=1"))
        road_lng, road_lat = data["waypoints"][0]["location"]
        return road_lat, road_lng
    return nearest


def point_set_digest(points: list[TravelPoint]) -> str:
    """A short fingerprint of the point list, so cached table blocks are never reused for a different point set."""
    text = ";".join(f"{p.id},{p.lat:.5f},{p.lng:.5f}" for p in points)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def fetch_block(client: PoliteClient, points: list[TravelPoint], sources: range, destinations: range,
                digest: str) -> dict:
    """One table request for sources x destinations. The coordinate list is the union of both ranges."""
    indices = sorted(set(sources) | set(destinations))
    position = {index: i for i, index in enumerate(indices)}
    query = urlencode({"sources": ";".join(str(position[i]) for i in sources),
                       "destinations": ";".join(str(position[i]) for i in destinations),
                       "annotations": "duration,distance"})
    path = f"/table/v1/driving/{coordinates_text([(points[i].lat, points[i].lng) for i in indices])}?{query}"
    name = f"table_{digest}_{sources.start}_{destinations.start}_{len(sources)}x{len(destinations)}.json"
    data = cached(name, lambda: client.get(path))
    for key in ("durations", "distances"):
        rows = data.get(key)
        if not rows or len(rows) != len(sources) or any(len(row) != len(destinations) for row in rows):
            raise FetchStopped(f"Block {name}: the {key} table has the wrong shape.")
    return data


# ---- Assembly and validation (pure) ---------------------------------------------------------------------------


def assemble(point_count: int, block_answers: list[tuple[range, range, dict]]) -> tuple[list, list]:
    """Full minutes and km matrices from the blocks. A missing route (null) stays None, for validation to catch."""
    minutes = [[None] * point_count for _ in range(point_count)]
    km = [[None] * point_count for _ in range(point_count)]
    for sources, destinations, data in block_answers:
        for r, i in enumerate(sources):
            for c, j in enumerate(destinations):
                duration, distance = data["durations"][r][c], data["distances"][r][c]
                minutes[i][j] = None if duration is None else round(duration / 60, 2)
                km[i][j] = None if distance is None else round(distance / 1000, 3)
    return minutes, km


def validate(minutes: list, km: list) -> dict:
    """Checks every rule the AI code relies on. 'ok' is False if any hard rule fails. The triangle count is a
    report only: it is not fixed or hidden."""
    n = len(minutes)
    missing = [(i, j) for i in range(n) for j in range(n) if minutes[i][j] is None or km[i][j] is None]
    negative = [(i, j) for i in range(n) for j in range(n)
                if (minutes[i][j] or 0) < 0 or (km[i][j] or 0) < 0]
    diagonal = [i for i in range(n) if minutes[i][i] != 0 or km[i][i] != 0]
    zero_off_diagonal = [(i, j) for i in range(n) for j in range(n) if i != j and minutes[i][j] == 0]
    triangle = 0
    if not missing:
        for i in range(n):
            for j in range(n):
                for k in range(n):
                    if len({i, j, k}) < 3:
                        continue
                    if minutes[i][k] > (minutes[i][j] + minutes[j][k]) * (1 + TRIANGLE_TOLERANCE):
                        triangle += 1
    return {"ok": not missing and not negative and not diagonal, "points": n, "pairs": n * (n - 1),
            "missing": len(missing), "negative": len(negative), "bad_diagonal": len(diagonal),
            "zero_minutes_off_diagonal": len(zero_off_diagonal),
            "triangle_violations_over_5_percent": triangle, "triangle_triples_checked": n * (n - 1) * (n - 2)}


# ---- Writing ---------------------------------------------------------------------------------------------------


def write_atomically(path: Path, text: str) -> None:
    """Write next to the target, then rename: a reader sees the old file or the new one, never half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points_json(points: list[TravelPoint]) -> str:
    rows = [{"id": p.id, "zone": p.zone, "lat": p.lat, "lng": p.lng, "source": p.source, "moved_m": p.moved_m}
            for p in points]
    return json.dumps({"version": 2, "points": rows}, indent=1) + "\n"


def matrix_json(points: list[TravelPoint], minutes: list, km: list) -> str:
    """Compact: one id list and two square tables. Row = from, column = to."""
    return json.dumps({"version": 2, "units": {"minutes": "free-flow minutes (OSRM duration / 60, 0.01 precision)",
                                               "km": "road kilometres of the fastest route (0.001 precision)"},
                       "point_ids": [p.id for p in points], "minutes": minutes, "km": km},
                      separators=(",", ":")) + "\n"


# ---- Main ------------------------------------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the v2 travel-time matrix (see the module docstring).")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and stop (no network)")
    parser.add_argument("--server", default=os.environ.get("ROUTING_URL", DEFAULT_SERVER))
    parser.add_argument("--block-size", type=int, default=BLOCK_SIZE)
    args = parser.parse_args(argv)

    candidates, upper_bound = dry_run_counts()
    print(plan_text(candidates, upper_bound, args.block_size))
    if args.dry_run:
        return 0

    started = time.monotonic()
    client = PoliteClient(args.server, user_agent())
    try:
        points = select_points(osrm_nearest(client))
        print(f"{len(points)} points kept ({len(points) - 23} generated). "
              f"Table: {len(blocks(len(points), args.block_size))} blocks.")
        digest = point_set_digest(points)
        answers = []
        for number, (sources, destinations) in enumerate(blocks(len(points), args.block_size), start=1):
            print(f"  block {number}: sources {sources.start}-{sources.stop - 1}, "
                  f"destinations {destinations.start}-{destinations.stop - 1}")
            answers.append((sources, destinations, fetch_block(client, points, sources, destinations, digest)))
    except FetchStopped as error:
        print(f"STOPPED: {error}\nNothing was written to {OUT_DIR}. Cached responses are kept in {CACHE_DIR}.")
        return 2

    minutes, km = assemble(len(points), answers)
    report = validate(minutes, km)
    print("Validation:", json.dumps(report))
    if not report["ok"]:
        print(f"STOPPED: the matrix failed validation. Nothing was written to {OUT_DIR}.")
        return 3

    write_atomically(POINTS_FILE, points_json(points))
    write_atomically(MATRIX_FILE, matrix_json(points, minutes, km))
    meta = {"version": 2, "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "server": args.server, "osrm_data_version": client.data_version, "profile": "driving",
            "requests_this_run": client.requests, "block_size": args.block_size,
            "point_count": len(points), "existing_points": 23, "generated_points": len(points) - 23,
            "ring_radius_km": RING_RADIUS_KM, "min_spacing_km": MIN_SPACING_KM, "max_move_m": MAX_MOVE_M,
            "validation": report,
            "sha256": {POINTS_FILE.name: sha256_of(POINTS_FILE), MATRIX_FILE.name: sha256_of(MATRIX_FILE)}}
    write_atomically(META_FILE, json.dumps(meta, indent=1) + "\n")
    print(f"Done in {(time.monotonic() - started) / 60:.1f} minutes, {client.requests} requests this run. "
          f"Files: {POINTS_FILE.name} ({POINTS_FILE.stat().st_size} B), {MATRIX_FILE.name} "
          f"({MATRIX_FILE.stat().st_size} B), {META_FILE.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
