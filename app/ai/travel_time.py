"""The travel-time model: one deterministic, offline answer to "how many minutes from X to Y?".

Why this exists: the AI constraints (detour, arrival time, overlaps) must give the same answer every time, with no
network. The answers come from a stored point-to-point road matrix (OSRM, fetched once, kept in the repository).

How it works:
- The matrix covers a fixed list of public points. Version 2 (the default, app/ai/data/) has 66 points: the 23
  original public points plus 43 points on rings around the 14 zones (built by tools/build_travel_matrix.py).
  Version 1 (simulation/reference/zone_routes.json, 23 points) still loads, for comparison.
- Minutes and kilometres are stored for every ORDERED pair, because a road trip from X to Y can differ from Y to X
  (one-way streets).
- A point a user clicks on the map is "snapped" to the nearest stored point, measured as a straight line
  (haversine). If the nearest stored point is farther than the snap limit, the location is UNSUPPORTED and the
  caller must refuse the request. We never guess a time for a place we know nothing about.
- The snap limit is NOT stored in the model: the caller passes it (the constraints take it from Limits.max_snap_km,
  the single place where it is set).
- Minutes are FREE-FLOW minutes (empty roads), exactly as stored. Real in-traffic times are longer. The 10- and
  15-minute limits elsewhere are therefore limits in these model units, not promises about real traffic.

Nothing here reads the clock, uses randomness, or opens the network. Loading files is explicit (`from_files`), and
the caller keeps the loaded model; there is no global state.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

# Mean Earth radius in kilometres (IUGG). Any reasonable value works at city scale; we fix one so results repeat.
EARTH_RADIUS_KM = 6371.0088

# Files, located relative to this package so a fresh clone works from any working directory.
DATA_DIR = Path(__file__).resolve().parent / "data"
V2_POINTS_PATH = DATA_DIR / "travel_points_v2.json"
V2_MATRIX_PATH = DATA_DIR / "travel_matrix_v2.json"
V2_META_PATH = DATA_DIR / "travel_matrix_v2.meta.json"
# Version 3, used by the SITE: the 66 v2 points and their times unchanged, plus the other Cairo and Giza areas
# (tools/build_travel_matrix_v3.py). The frozen evaluation (ai_lab) keeps reading v2.
V3_POINTS_PATH = DATA_DIR / "travel_points_v3.json"
V3_MATRIX_PATH = DATA_DIR / "travel_matrix_v3.json"
V3_META_PATH = DATA_DIR / "travel_matrix_v3.meta.json"
# Version 1, found by the audit: the 23-point matrix used by the /zones page (points and routes in one file).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
V1_MATRIX_PATH = PROJECT_ROOT / "simulation" / "reference" / "zone_routes.json"

Pair = tuple[str, str]


class UnsupportedLocation(ValueError):
    """A map point is farther than the snap limit from every stored point, so we have no travel times for it."""


class MissingPair(LookupError):
    """Two stored points have no stored travel time in this direction."""


@dataclass(frozen=True)
class Point:
    """One stored public point. Latitude and longitude are in degrees."""

    id: str
    lat: float
    lng: float


@dataclass(frozen=True)
class Snap:
    """The result of snapping a map point: which stored point it became, and how far that is (km)."""

    point_id: str
    snap_km: float


@dataclass(frozen=True)
class Leg:
    """A trip between two map points after snapping both ends.

    The snap distances are kept so callers can say how approximate the answer is.
    """

    from_id: str
    to_id: str
    minutes: float
    km: float
    from_snap_km: float
    to_snap_km: float


def unsupported_message(snap_km: float, max_snap_km: float) -> str:
    """One plain sentence for a location we cannot serve (used by snap() and by the constraints)."""
    return (f"This location is {snap_km:.1f} km from the nearest supported point; "
            f"the limit is {max_snap_km:.1f} km.")


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line (great-circle) distance in km between two points given in degrees.

    Used ONLY to find the nearest stored point. Travel times never come from a straight line.
    """
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    h = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def _read_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class TravelTimeModel:
    """Stored points plus directed minutes and kilometres between them.

    Build it with `from_files` (v2, the default), `from_v1_file` (the old 23 points) or `from_data` (small
    hand-made data for tests). The dictionaries are private copies made by those constructors; treat the model as
    read-only.
    """

    points: tuple[Point, ...]
    minutes_by_pair: Mapping[Pair, float]
    km_by_pair: Mapping[Pair, float]

    # ---- Construction ------------------------------------------------------------------------------------------

    @classmethod
    def from_data(cls, points: Iterable[tuple[str, float, float]],
                  pairs: Mapping[Pair, tuple[float, float]]) -> "TravelTimeModel":
        """Build a model from plain data: points as (id, lat, lng), pairs as {(from, to): (minutes, km)}.

        It checks the data once here, so every later lookup can trust it: ids are unique, every pair names known
        points, and no time or distance is negative.
        """
        point_list = tuple(Point(str(pid), float(lat), float(lng)) for pid, lat, lng in points)
        ids = [p.id for p in point_list]
        if len(set(ids)) != len(ids):
            raise ValueError("Point ids must be unique.")
        known = set(ids)
        minutes, km = {}, {}
        for (a, b), (pair_minutes, pair_km) in pairs.items():
            if a not in known or b not in known:
                raise ValueError(f"The pair {a} -> {b} names a point that is not in the point list.")
            if pair_minutes < 0 or pair_km < 0:
                raise ValueError(f"The pair {a} -> {b} has a negative time or distance.")
            minutes[(a, b)] = float(pair_minutes)
            km[(a, b)] = float(pair_km)
        return cls(points=point_list, minutes_by_pair=minutes, km_by_pair=km)

    @classmethod
    def from_files(cls, points_path: Path = V2_POINTS_PATH,
                   matrix_path: Path = V2_MATRIX_PATH) -> "TravelTimeModel":
        """Load the v2 matrix (the default): a point file and a compact matrix file.

        Matrix format: {"point_ids": [...], "minutes": [[...]], "km": [[...]]}; row = from, column = to, already in
        minutes and kilometres. The point order in both files must be the same, so a mix-up is caught here.
        """
        point_rows = _read_json(points_path)["points"]
        matrix = _read_json(matrix_path)
        ids = [p["id"] for p in point_rows]
        if matrix["point_ids"] != ids:
            raise ValueError("The point file and the matrix file list different points.")
        pairs = {(a, b): (matrix["minutes"][i][j], matrix["km"][i][j])
                 for i, a in enumerate(ids) for j, b in enumerate(ids) if i != j}
        return cls.from_data([(p["id"], p["lat"], p["lng"]) for p in point_rows], pairs)

    @classmethod
    def for_site(cls) -> "TravelTimeModel":
        """The matrix the site matches with (v3). Evaluation code uses from_files() (v2) so results stay frozen."""
        return cls.from_files(V3_POINTS_PATH, V3_MATRIX_PATH)

    @classmethod
    def from_v1_file(cls, matrix_path: Path = V1_MATRIX_PATH) -> "TravelTimeModel":
        """Load the old 23-point matrix (one JSON file holding both the points and the routes).

        Format: {"points": [{"id", "lat", "lng", ...}], "routes": [{"from", "to", "distance_m", "duration_s"}]}.
        Seconds become minutes and metres become kilometres here, so the rest of the code uses one unit each.
        """
        data = _read_json(matrix_path)
        points = [(p["id"], p["lat"], p["lng"]) for p in data["points"]]
        pairs = {(r["from"], r["to"]): (r["duration_s"] / 60, r["distance_m"] / 1000) for r in data["routes"]}
        return cls.from_data(points, pairs)

    # ---- Lookups -----------------------------------------------------------------------------------------------

    def point_ids(self) -> list[str]:
        return [p.id for p in self.points]

    def missing_pairs(self) -> list[Pair]:
        """Every ordered pair of different stored points with no stored time (should be empty for real data)."""
        ids = self.point_ids()
        return [(a, b) for a in ids for b in ids if a != b and (a, b) not in self.minutes_by_pair]

    def nearest(self, lat: float, lng: float) -> Snap:
        """The nearest stored point to (lat, lng) and its straight-line distance in km, with NO distance limit.

        Ties (two points at exactly the same distance) go to the smaller point id, so the answer never depends on
        the order of the point list.
        """
        if not self.points:
            raise UnsupportedLocation("There are no stored points to snap to.")
        best_km, best_id = min((haversine_km(lat, lng, p.lat, p.lng), p.id) for p in self.points)
        return Snap(point_id=best_id, snap_km=best_km)

    def snap(self, lat: float, lng: float, max_snap_km: float) -> Snap:
        """Like `nearest`, but refuses a point farther than max_snap_km. Exactly equal to the limit is supported.

        The limit is an argument on purpose: the model holds data, the caller holds the rule.
        """
        result = self.nearest(lat, lng)
        if result.snap_km > max_snap_km:
            raise UnsupportedLocation(unsupported_message(result.snap_km, max_snap_km))
        return result

    def minutes(self, from_id: str, to_id: str) -> float:
        """Free-flow minutes from one stored point to another, in the stored direction. 0 for the same point."""
        return self._lookup(self.minutes_by_pair, from_id, to_id)

    def km(self, from_id: str, to_id: str) -> float:
        """Road kilometres from one stored point to another, in the stored direction. 0 for the same point."""
        return self._lookup(self.km_by_pair, from_id, to_id)

    def leg_minutes(self, lat1: float, lng1: float, lat2: float, lng2: float, max_snap_km: float) -> Leg:
        """Snap both map points, then read the stored time and distance between the snapped points.

        Raises UnsupportedLocation if either end is farther than max_snap_km from every stored point.
        """
        start, end = self.snap(lat1, lng1, max_snap_km), self.snap(lat2, lng2, max_snap_km)
        return Leg(from_id=start.point_id, to_id=end.point_id,
                   minutes=self.minutes(start.point_id, end.point_id), km=self.km(start.point_id, end.point_id),
                   from_snap_km=start.snap_km, to_snap_km=end.snap_km)

    def _lookup(self, table: Mapping[Pair, float], from_id: str, to_id: str) -> float:
        if from_id == to_id:
            if not any(p.id == from_id for p in self.points):
                raise MissingPair(f"{from_id} is not a stored point.")
            return 0.0
        try:
            return table[(from_id, to_id)]
        except KeyError:
            raise MissingPair(f"No stored travel time from {from_id} to {to_id}.") from None
