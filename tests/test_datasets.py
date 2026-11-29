"""Dataset pipeline and fare experiment (analysis environment only; skipped without pandas or scikit-learn)."""

import json

import pytest

pd = pytest.importorskip("pandas")
pytest.importorskip("sklearn")

from simulation import generate_egypt, paths, profile_boston  # noqa: E402
from evaluation.pricing import run_pricing  # noqa: E402


def _tiny_boston(tmp_path):
    rows = []
    base = {"source": "Back Bay", "destination": "Fenway", "cab_type": "Uber", "surge_multiplier": 1.0}
    for i in range(40):
        rows.append({**base, "id": f"id{i}", "timestamp": 1543284023 + i * 600, "product_id": "x", "name": "UberX",
                     "price": 7 + i % 5, "distance": 1 + (i % 4)})
        rows.append({**base, "id": f"pool{i}", "timestamp": 1543284023 + i * 600, "product_id": "p",
                     "name": "UberPool", "price": 5 + i % 3, "distance": 1 + (i % 4)})
        rows.append({**base, "cab_type": "Lyft", "id": f"ly{i}", "timestamp": 1543284023 + i * 600, "product_id": "l",
                     "name": "Lyft", "price": 8 + i % 4, "distance": 1 + (i % 4), "surge_multiplier": 1.25 if i % 9 == 0 else 1.0})
    rows.append(dict(rows[0]))                                   # exact duplicate
    rows.append({**rows[1], "id": "copy-of-pool0"})              # same offer, different id
    rows.append({**rows[2], "id": "bad", "price": None})         # missing price
    rows.append({**rows[2], "id": "neg", "price": -3})           # non-positive price
    frame = pd.DataFrame(rows)
    return frame


def test_cleaning_rules_and_row_counts(tmp_path):
    clean, stages = profile_boston.clean(_tiny_boston(tmp_path))
    counts = [s["rows"] for s in stages]
    assert counts[0] == 124 and counts[-1] == 120 and counts == sorted(counts, reverse=True)
    assert clean["id"].is_unique and (clean["distance_km"] > clean["distance"]).all()
    assert set(clean["category"]) == {"standard", "shared"}


def test_generator_is_reproducible_and_valid():
    config, matrix, profile = generate_egypt.load_inputs()
    a, _ = generate_egypt.generate(config, matrix, profile, 600, 7)
    b, _ = generate_egypt.generate(config, matrix, profile, 600, 7)
    assert a.equals(b)
    checks = generate_egypt.validate(a)
    assert checks["unique_trip_ids"] and checks["all_marked_synthetic"]
    assert set(generate_egypt.FIELDS) <= set(a.columns)
    assert set(a["ride_mode"]) == {"shared", "instant"}


def test_samples_do_not_overlap_and_spread_out():
    config, matrix, profile = generate_egypt.load_inputs()
    frame, _ = generate_egypt.generate(config, matrix, profile, 3000, 11)
    samples, manifest = generate_egypt.make_samples(frame, 4, 120, 11)
    ids = [set(s["trip_id"]) for s in samples]
    assert all(not (ids[i] & ids[j]) for i in range(4) for j in range(i + 1, 4))
    for item in manifest["samples"]:
        assert len(item["distance_bands"]) == 3 and len(item["time_periods"]) == 4
        assert item["pickup_zones_covered"] >= 8


def test_fare_features_exclude_identifiers_and_the_target():
    config, matrix, profile = generate_egypt.load_inputs()
    frame, _ = generate_egypt.generate(config, matrix, profile, 200, 3)
    features = run_pricing.features(frame)
    assert not {"fare_egp", "trip_id", "pricing_version", "is_synthetic"} & set(features.columns)
    assert set(features.columns) == set(run_pricing.NUMERIC + run_pricing.CATEGORICAL)


def test_route_matrix_is_complete_and_verified():
    matrix = json.loads(paths.ROUTE_MATRIX.read_text(encoding="utf-8"))
    n = len(matrix["points"])
    assert matrix["verified"] and not matrix["failures"] and len(matrix["routes"]) == n * (n - 1)
