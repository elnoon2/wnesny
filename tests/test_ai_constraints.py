"""Tests for app/ai/constraints.py: every hard constraint, check_all, first_violation, and the module rules.

No network, no database, fixed datetimes. The travel times come from tiny hand-made matrices:

- GRID: points on a grid where one unit is 0.01 degree (about 1.1 km) and the travel time is 5 minutes per unit of
  straight distance. That is a proper distance, so a rider exactly on the driver's line has a detour of 0.
- four(...): four points A, B, C, D with travel times typed in by hand, for exact boundary cases.
"""

import ast
import math
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai import constraints as c
from app.ai.travel_time import TravelTimeModel
from app.services import gender_service

UNIT = 0.01
T0 = datetime(2030, 3, 4, 8, 0)
NOW = datetime(2030, 3, 4, 6, 0)
LIMITS = c.Limits(now=NOW, max_snap_km=0.5)


def at(row: float, col: float) -> tuple[float, float]:
    return (row * UNIT, col * UNIT)


GRID_POINTS = {"P0": (0, 0), "P1": (0, 1), "P2": (0, 2), "P3": (0, 3), "O1": (1, 1), "O2": (2, 1)}


def grid_model() -> TravelTimeModel:
    points = [(pid, *at(*rc)) for pid, rc in GRID_POINTS.items()]
    pairs = {}
    for a, (ra, ca) in GRID_POINTS.items():
        for b, (rb, cb) in GRID_POINTS.items():
            if a != b:
                units = math.hypot(ra - rb, ca - cb)
                pairs[(a, b)] = (5 * units, 1.1 * units)
    return TravelTimeModel.from_data(points, pairs)


def four(ab, bc, cd, ad, ac=None, cb=None, bd=None) -> TravelTimeModel:
    """A, B, C, D at grid columns 0..3. Unless given, the reverse order A, C, B, D is made clearly worse."""
    ac = ab + bc if ac is None else ac
    cb = bc if cb is None else cb
    bd = bc + cd if bd is None else bd
    forward = {("A", "B"): ab, ("B", "C"): bc, ("C", "D"): cd, ("A", "D"): ad,
               ("A", "C"): ac, ("C", "B"): cb, ("B", "D"): bd}
    pairs = {}
    for (x, y), minutes in forward.items():
        pairs[(x, y)] = (minutes, minutes / 2)
        pairs.setdefault((y, x), (minutes, minutes / 2))
    points = [(pid, *at(0, col)) for col, pid in enumerate("ABCD")]
    return TravelTimeModel.from_data(points, pairs)


def offer(**changes) -> c.RideOffer:
    values = dict(id=1, driver_id=10, origin=at(0, 0), destination=at(0, 3), departure=T0)
    values.update(changes)
    return c.RideOffer(**values)


def request(**changes) -> c.RideRequest:
    values = dict(rider_id=20, pickup=at(0, 1), dropoff=at(0, 2), wanted=None)
    values.update(changes)
    return c.RideRequest(**values)


def result(report: c.FeasibilityReport, name: str) -> c.ConstraintResult:
    return next(r for r in report.results if r.name == name)


# ---- Detour ------------------------------------------------------------------------------------------------


def test_detour_is_zero_for_a_rider_exactly_on_the_drivers_line():
    report = c.check_all(offer(), request(), grid_model(), LIMITS)
    # T(P0,P1) + T(P1,P2) + T(P2,P3) - T(P0,P3) = 5 + 5 + 5 - 15 = 0
    assert report.detour_min == pytest.approx(0.0)
    assert report.feasible


def test_detour_grows_as_the_pickup_moves_off_the_line():
    model = grid_model()
    on_line = c.check_all(offer(), request(pickup=at(0, 1)), model, LIMITS).detour_min
    one_off = c.check_all(offer(), request(pickup=at(1, 1)), model, LIMITS).detour_min
    two_off = c.check_all(offer(), request(pickup=at(2, 1)), model, LIMITS).detour_min
    # One unit off: 5*sqrt(2) + 5*sqrt(2) + 5 - 15 = 4.142...; two units off: 5*sqrt(5) * 2 + 5 - 15 = 12.36...
    assert on_line < one_off < two_off
    assert one_off == pytest.approx(10 * math.sqrt(2) - 10)
    assert two_off == pytest.approx(10 * math.sqrt(5) - 10)


def test_detour_formula_on_a_hand_computed_example():
    # detour = T(A,B) + T(B,C) + T(C,D) - T(A,D) = 7 + 12 + 9 - 20 = 8 minutes
    report = c.check_all(offer(), request(), four(ab=7, bc=12, cd=9, ad=20), LIMITS)
    assert report.detour_min == pytest.approx(8.0)
    assert result(report, "detour_within_limit").satisfied


def test_detour_is_never_negative_even_if_the_matrix_breaks_the_triangle_rule():
    # 3 + 2 + 3 - 10 = -2 would be negative; it is reported as 0.
    report = c.check_all(offer(), request(), four(ab=3, bc=2, cd=3, ad=10), LIMITS)
    assert report.detour_min == 0.0


def test_detour_of_exactly_ten_passes():
    # 5 + 10 + 5 - 10 = 10
    report = c.check_all(offer(), request(), four(ab=5, bc=10, cd=5, ad=10), LIMITS)
    assert report.detour_min == pytest.approx(10.0)
    assert result(report, "detour_within_limit").satisfied


def test_detour_of_ten_point_zero_one_fails_with_a_plain_reason():
    # 5.01 + 10 + 5 - 10 = 10.01
    report = c.check_all(offer(), request(), four(ab=5.01, bc=10, cd=5, ad=10), LIMITS)
    detour = result(report, "detour_within_limit")
    assert not detour.satisfied
    assert detour.reason == "The driver would detour 10.01 minutes; the limit is 10."
    big = result(c.check_all(offer(), request(), four(ab=9, bc=10, cd=5, ad=10), LIMITS), "detour_within_limit")
    assert big.reason == "The driver would detour 14 minutes; the limit is 10."


# ---- Direction -----------------------------------------------------------------------------------------------


def test_wrong_direction_rider_is_rejected():
    # Driver P0 -> P3. Rider P2 -> P1 goes backwards: forward detour 10 + 5 + 10 - 15 = 10, reverse 0.
    report = c.check_all(offer(), request(pickup=at(0, 2), dropoff=at(0, 1)), grid_model(), LIMITS)
    direction = result(report, "direction_valid")
    assert not direction.satisfied
    assert direction.reason == "The rider is travelling the opposite way to the driver."


def test_right_direction_rider_is_accepted():
    report = c.check_all(offer(), request(pickup=at(0, 1), dropoff=at(0, 2)), grid_model(), LIMITS)
    assert result(report, "direction_valid").satisfied


def test_direction_tie_is_valid():
    # Pickup and drop-off snap to the same point: both orders cost 5 + 0 + 10 - 15 = 0. A tie counts as valid.
    # (Since step B2 this pair is refused anyway by pickup_dropoff_distinct; the tie rule itself is unchanged.)
    report = c.check_all(offer(), request(pickup=at(0, 1), dropoff=at(0, 1)), grid_model(), LIMITS)
    direction = result(report, "direction_valid")
    assert direction.value == direction.limit
    assert direction.satisfied


# ---- Pickup and drop-off must be different stored points (step B2) ---------------------------------------------


def test_pickup_and_dropoff_on_the_same_point_are_refused():
    report = c.check_all(offer(), request(pickup=at(0, 1), dropoff=at(0, 1)), grid_model(), LIMITS)
    distinct = result(report, "pickup_dropoff_distinct")
    assert not distinct.satisfied
    assert distinct.reason == "Pickup and drop-off are too close together."
    assert not report.feasible
    assert c.first_violation(offer(), request(pickup=at(0, 1), dropoff=at(0, 1)), grid_model(),
                             LIMITS).name == "pickup_dropoff_distinct"


def test_pickup_and_dropoff_that_snap_to_one_point_are_refused():
    near_p1 = (0.0, 0.0102)          # about 0.02 km from P1, so both ends snap to P1
    report = c.check_all(offer(), request(pickup=at(0, 1), dropoff=near_p1), grid_model(), LIMITS)
    assert "pickup_dropoff_distinct" in report.violated


def test_two_different_points_are_accepted():
    report = c.check_all(offer(), request(pickup=at(0, 1), dropoff=at(0, 2)), grid_model(), LIMITS)
    assert result(report, "pickup_dropoff_distinct").satisfied


# ---- Time rule: arrival at the pickup ------------------------------------------------------------------------


def test_old_departure_rule_would_pass_but_arrival_rule_fails():
    model = four(ab=25, bc=5, cd=5, ad=35)
    wanted = T0 + timedelta(minutes=5)
    old_gap = abs((T0 - wanted).total_seconds()) / 60          # departure vs wanted: 5 minutes, old rule passes
    report = c.check_all(offer(), request(wanted=wanted), model, LIMITS)
    time_rule = result(report, "arrival_time_ok")
    assert old_gap <= 15
    assert report.arrival == T0 + timedelta(minutes=25)         # arrival 25 minutes after departure
    assert time_rule.value == pytest.approx(20.0)               # signed gap: 20 minutes late
    assert not time_rule.satisfied
    assert time_rule.reason == "The driver would reach the pickup 20 minutes after the wanted time; the limit is 15."


def test_old_departure_rule_would_fail_but_arrival_rule_passes():
    model = four(ab=25, bc=5, cd=5, ad=35)
    departure = T0 - timedelta(minutes=25)
    old_gap = abs((departure - T0).total_seconds()) / 60       # 25 minutes, old rule fails
    report = c.check_all(offer(departure=departure), request(wanted=T0), model, LIMITS)
    assert old_gap > 15
    assert result(report, "arrival_time_ok").value == pytest.approx(0.0)
    assert result(report, "arrival_time_ok").satisfied


def test_time_gap_of_exactly_fifteen_passes_on_both_sides():
    late = c.check_all(offer(), request(wanted=T0), four(ab=15, bc=5, cd=5, ad=25), LIMITS)
    early = c.check_all(offer(), request(wanted=T0 + timedelta(minutes=20)), four(ab=5, bc=5, cd=5, ad=15), LIMITS)
    assert result(late, "arrival_time_ok").value == pytest.approx(15.0)
    assert result(late, "arrival_time_ok").satisfied
    assert result(early, "arrival_time_ok").value == pytest.approx(-15.0)
    assert result(early, "arrival_time_ok").satisfied


def test_time_gap_of_fifteen_point_zero_one_fails():
    report = c.check_all(offer(), request(wanted=T0), four(ab=15.01, bc=5, cd=5, ad=25), LIMITS)
    assert not result(report, "arrival_time_ok").satisfied


# ---- Overlaps ------------------------------------------------------------------------------------------------
# With four(ab=10, bc=20, cd=10, ad=40) and departure 08:00:
#   driver busy [08:00, 08:40)   rider in the car [08:10, 08:30)

OVERLAP_MODEL = dict(ab=10, bc=20, cd=10, ad=40)


def hm(hour: int, minute: int) -> datetime:
    return datetime(2030, 3, 4, hour, minute)


def test_driver_overlap_is_rejected():
    report = c.check_all(offer(driver_busy=((hm(8, 30), hm(9, 0)),)), request(), four(**OVERLAP_MODEL), LIMITS)
    clash = result(report, "no_overlap_driver")
    assert not clash.satisfied
    assert clash.reason == "The driver already has a confirmed trip at that time."


def test_driver_touching_intervals_are_accepted():
    busy = ((hm(7, 0), hm(8, 0)), (hm(8, 40), hm(9, 0)))
    report = c.check_all(offer(driver_busy=busy), request(), four(**OVERLAP_MODEL), LIMITS)
    assert result(report, "no_overlap_driver").satisfied


def test_rider_overlap_is_rejected_and_touching_is_accepted():
    model = four(**OVERLAP_MODEL)
    clash = c.check_all(offer(), request(rider_busy=((hm(8, 25), hm(8, 50)),)), model, LIMITS)
    touch = c.check_all(offer(), request(rider_busy=((hm(8, 30), hm(9, 0)), (hm(7, 0), hm(8, 10)))), model, LIMITS)
    assert not result(clash, "no_overlap_rider").satisfied
    assert result(clash, "no_overlap_rider").reason == "You already have a confirmed trip at that time."
    assert result(touch, "no_overlap_rider").satisfied


def test_driver_and_rider_overlaps_are_reported_separately():
    report = c.check_all(offer(driver_busy=((hm(8, 30), hm(9, 0)),)),
                         request(rider_busy=((hm(8, 25), hm(8, 50)),)), four(**OVERLAP_MODEL), LIMITS)
    assert "no_overlap_driver" in report.violated
    assert "no_overlap_rider" in report.violated


def test_rider_busy_interval_starts_at_min_of_wanted_and_arrival():
    plan = c.plan_trip(offer(), request(), four(**OVERLAP_MODEL), LIMITS)[0]
    # The driver arrives at 08:10 and drops off at 08:30.
    late_wish = c.rider_interval(plan, offer(), request(wanted=hm(8, 20)))
    early_wish = c.rider_interval(plan, offer(), request(wanted=hm(8, 0)))
    no_wish = c.rider_interval(plan, offer(), request(wanted=None))
    assert late_wish == (hm(8, 10), hm(8, 30))     # min(08:20, 08:10) = 08:10
    assert early_wish == (hm(8, 0), hm(8, 30))     # min(08:00, 08:10) = 08:00: the rider already waits
    assert no_wish == (hm(8, 10), hm(8, 30))


def test_documented_example_driver_ten_minutes_late_counts_the_riders_wait():
    # CONSTRAINTS.md: the rider wants 08:00, the driver arrives at 08:10 (10 minutes late), drop-off at 08:30.
    # Rider busy = [min(08:00, 08:10), 08:30) = [08:00, 08:30): the 10-minute wait at the pickup is counted.
    # Under the step B rule the interval started at 08:10, so a booking from 07:50 to 08:05 did not clash.
    booking = ((hm(7, 50), hm(8, 5)),)
    report = c.check_all(offer(), request(wanted=hm(8, 0), rider_busy=booking), four(**OVERLAP_MODEL), LIMITS)
    assert "no_overlap_rider" in report.violated
    old_interval = (hm(8, 10), hm(8, 30))
    assert not c.intervals_overlap(old_interval, booking[0])


def test_driver_ten_minutes_early_changes_nothing():
    # The rider wants 08:20 and the driver arrives at 08:10: min(08:20, 08:10) = 08:10, the same start as before.
    plan = c.plan_trip(offer(), request(), four(**OVERLAP_MODEL), LIMITS)[0]
    assert c.rider_interval(plan, offer(), request(wanted=hm(8, 20)))[0] == hm(8, 10)


def test_empty_busy_lists_pass():
    report = c.check_all(offer(), request(), four(**OVERLAP_MODEL), LIMITS)
    assert result(report, "no_overlap_driver").satisfied
    assert result(report, "no_overlap_rider").satisfied


@pytest.mark.parametrize("first, second, expected", [
    ((hm(8, 0), hm(9, 0)), (hm(8, 30), hm(9, 30)), True),
    ((hm(8, 0), hm(9, 0)), (hm(9, 0), hm(9, 30)), False),   # touching
    ((hm(8, 0), hm(9, 0)), (hm(8, 10), hm(8, 20)), True),   # inside
    ((hm(8, 0), hm(8, 0)), (hm(7, 0), hm(9, 0)), False),    # an empty interval overlaps nothing
])
def test_intervals_overlap(first, second, expected):
    assert c.intervals_overlap(first, second) is expected
    assert c.intervals_overlap(second, first) is expected


# ---- The simple rules ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("make_offer, make_request, blocked, name, reason", [
    (lambda: offer(driver_id=20), request, frozenset(), "not_own_ride", "You cannot request your own ride."),
    (offer, request, frozenset({(10, 20)}), "not_blocked", "This ride is not available for this request."),
    (offer, request, frozenset({(20, 10)}), "not_blocked", "This ride is not available for this request."),
    (lambda: offer(is_open=False), request, frozenset(), "ride_is_open_and_future", "This ride is no longer open."),
    (lambda: offer(departure=NOW), request, frozenset(), "ride_is_open_and_future",
     "This ride has already departed."),
    (lambda: offer(seat_free=False), request, frozenset(), "seat_is_free",
     "This ride already has an accepted passenger."),
])
def test_simple_rules_reject_with_the_right_reason(make_offer, make_request, blocked, name, reason):
    report = c.check_all(make_offer(), make_request(), grid_model(), LIMITS, blocked)
    assert name in report.violated
    assert result(report, name).reason == reason
    assert c.first_violation(make_offer(), make_request(), grid_model(), LIMITS, blocked).name == name


def test_unsupported_location_is_refused_and_travel_constraints_are_not_checked():
    far_pickup = request(pickup=at(30, 30))     # far from every grid point
    report = c.check_all(offer(), far_pickup, grid_model(), LIMITS)
    location = result(report, "locations_supported")
    assert not location.satisfied
    assert location.reason.startswith("The pickup: this location is ")
    assert location.reason.endswith("the limit is 0.5 km.")
    assert report.violated == ("locations_supported",)
    assert not report.feasible
    assert all(not r.checked for r in report.results if r.name in c.TRAVEL_CONSTRAINTS)
    assert c.first_violation(offer(), far_pickup, grid_model(), LIMITS).name == "locations_supported"


# ---- Gender preference (mirrors app/services/gender_service exactly) -----------------------------------------

GENDER_VALUES = ("female", "male", None)


@pytest.mark.parametrize("driver_gender", GENDER_VALUES)
@pytest.mark.parametrize("driver_pref", (False, True))
@pytest.mark.parametrize("rider_gender", GENDER_VALUES)
@pytest.mark.parametrize("rider_pref", (False, True))
def test_gender_rule_matches_the_app_for_every_combination(driver_gender, driver_pref, rider_gender, rider_pref):
    driver = SimpleNamespace(gender=driver_gender, same_gender_only=driver_pref)
    rider = SimpleNamespace(gender=rider_gender, same_gender_only=rider_pref)
    outcome = c.gender_preference_ok(driver_gender, driver_pref, rider_gender, rider_pref)
    assert outcome.satisfied == gender_service.pair_allowed(driver, rider)
    assert outcome.value is None and outcome.limit is None
    for word in ("female", "male", "gender", "same", "preference"):
        assert word not in outcome.reason.lower()


@pytest.mark.parametrize("driver_gender, driver_pref, rider_gender, rider_pref, allowed", [
    ("female", False, "male", False, True),     # nobody asked for it
    (None, False, None, False, True),           # genders not set, nobody asked for it
    ("female", True, "female", False, True),    # driver's preference met
    ("female", True, "male", False, False),     # driver's preference not met
    ("female", True, None, False, False),       # unknown gender never meets a preference
    ("male", False, "female", True, False),     # rider's preference not met
    ("female", True, "female", True, True),     # both have it and match
])
def test_gender_rule_named_cases(driver_gender, driver_pref, rider_gender, rider_pref, allowed):
    assert c.gender_preference_ok(driver_gender, driver_pref, rider_gender, rider_pref).satisfied is allowed


def test_gender_refusal_inside_check_all_reveals_nothing():
    report = c.check_all(offer(driver_gender="female", driver_same_gender_only=True),
                         request(rider_gender="male"), grid_model(), LIMITS)
    refusal = result(report, "gender_preference_ok")
    assert not refusal.satisfied
    assert refusal.reason == "This ride is not available for this request."


# ---- check_all and first_violation ---------------------------------------------------------------------------


def test_check_all_reports_every_violation_not_only_the_first():
    report = c.check_all(offer(is_open=False, seat_free=False), request(wanted=T0 + timedelta(hours=2)),
                         four(ab=9, bc=10, cd=5, ad=10), LIMITS)
    assert report.violated == ("ride_is_open_and_future", "seat_is_free", "detour_within_limit", "arrival_time_ok")
    assert [r.name for r in report.results] == [
        "ride_is_open_and_future", "seat_is_free", "not_own_ride", "not_blocked", "gender_preference_ok",
        "locations_supported", "pickup_dropoff_distinct", "direction_valid", "detour_within_limit",
        "arrival_time_ok", "no_overlap_driver", "no_overlap_rider"]
    assert c.first_violation(offer(is_open=False, seat_free=False), request(), four(ab=9, bc=10, cd=5, ad=10),
                             LIMITS).name == "ride_is_open_and_future"


def test_check_all_is_deterministic():
    args = (offer(driver_busy=((hm(8, 30), hm(9, 0)),)), request(wanted=T0), four(**OVERLAP_MODEL), LIMITS)
    assert c.check_all(*args) == c.check_all(*args)
    assert repr(c.check_all(*args)) == repr(c.check_all(*args))


def test_feasible_pair_has_no_first_violation_and_all_derived_numbers():
    report = c.check_all(offer(), request(wanted=T0 + timedelta(minutes=5)), grid_model(), LIMITS)
    assert report.feasible and report.violated == ()
    assert c.first_violation(offer(), request(wanted=T0 + timedelta(minutes=5)), grid_model(), LIMITS) is None
    assert report.arrival == T0 + timedelta(minutes=5)
    assert report.gap_min == pytest.approx(0.0)
    assert report.driver_trip_min == pytest.approx(15.0)
    assert set(report.snap_km) == {"A", "B", "C", "D"}


def test_missing_optional_information_is_never_a_violation():
    # No wanted time, no gender, no preference, no bookings, no blocks: nothing is held against the pair.
    report = c.check_all(offer(driver_gender=None), request(wanted=None, rider_gender=None), grid_model(), LIMITS)
    assert report.feasible
    assert result(report, "arrival_time_ok").reason == "No wanted time was given, so the time rule does not apply."
    assert report.gap_min is None


# ---- Module rules: standard library only, no clock, no network ---------------------------------------------

AI_DIR = Path(__file__).resolve().parents[1] / "app" / "ai"
ALLOWED_MODULES = {"math", "json", "dataclasses", "datetime", "pathlib", "functools", "typing", "enum",
                   "__future__"}


def ai_sources() -> list[Path]:
    files = sorted(AI_DIR.glob("*.py"))
    assert files, "app/ai/ has no modules"
    return files


@pytest.mark.parametrize("path", ai_sources(), ids=lambda p: p.name)
def test_ai_modules_import_only_the_standard_library_or_app_ai(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: use absolute imports (app.ai...)"
            names = [node.module]
        else:
            continue
        for name in names:
            top = name.split(".")[0]
            assert top in ALLOWED_MODULES or name == "app.ai" or name.startswith("app.ai."), \
                f"{path.name} imports {name}"


@pytest.mark.parametrize("path", ai_sources(), ids=lambda p: p.name)
def test_ai_modules_never_read_the_clock_or_use_randomness_or_the_network(path):
    source = path.read_text(encoding="utf-8")
    for forbidden in ("datetime.now", ".now(", "utcnow", "time.time", "date.today", ".today(", "import random",
                      "random.", "socket", "urllib", "http.client", "requests."):
        assert forbidden not in source, f"{path.name} contains {forbidden!r}"


def test_flask_app_starts_without_pandas_numpy_or_scipy():
    # Run in a fresh interpreter that refuses to import the analysis libraries, as if they were not installed.
    code = (
        "import sys, importlib.abc\n"
        "class Block(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in ('pandas', 'numpy', 'scipy'):\n"
        "            raise ImportError('blocked for this test: ' + name)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Block())\n"
        "from app import create_app\n"
        "import app.ai.constraints, app.ai.travel_time\n"
        "create_app('testing')\n"
        "print('ok')\n"
    )
    project = Path(__file__).resolve().parents[1]
    finished = subprocess.run([sys.executable, "-c", code], cwd=project, capture_output=True, text=True, timeout=120)
    assert finished.returncode == 0, finished.stderr
    assert finished.stdout.strip().endswith("ok")


def test_default_snap_limit_is_one_point_five_km():
    # Decision of step C (docs/ai/COVERAGE.md): 1.5 km with the 66 stored points.
    assert c.Limits(now=NOW).max_snap_km == 1.5
    assert c.DEFAULT_MAX_SNAP_KM == 1.5
