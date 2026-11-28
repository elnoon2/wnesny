"""Tests for the protocol freeze (ai_lab/protocol.py) and the locked test split (ai_lab/splits.py).

They run on temporary copies, so the real protocol, config and data are never touched.
"""

import shutil

import pytest

pd = pytest.importorskip("pandas")

from ai_lab import protocol, splits  # noqa: E402


@pytest.fixture
def frozen(tmp_path):
    proto, config, record = tmp_path / "PROTOCOL.md", tmp_path / "config.py", tmp_path / "freeze.json"
    proto.write_bytes(b"# Protocol\n\nVersion: 1\n\nRule one.\n")     # LF endings, as committed
    config.write_bytes(b"SEED = 2026\n")
    protocol.freeze("2026-11-28", 2026, proto, config, record)
    return proto, config, record


def test_freeze_verifies_when_nothing_changed(frozen):
    record = protocol.verify(*frozen)
    assert record["version"] == 1 and record["date"] == "2026-11-28" and record["seed"] == 2026


def test_freeze_fails_when_the_protocol_changes_without_a_new_version(frozen):
    proto, config, record = frozen
    proto.write_text(proto.read_text(encoding="utf-8") + "Rule two, added later.\n", encoding="utf-8")
    with pytest.raises(protocol.ProtocolChanged, match="still 1"):
        protocol.verify(proto, config, record)


def test_freeze_fails_when_the_config_changes_without_a_new_version(frozen):
    proto, config, record = frozen
    config.write_text("SEED = 7\n", encoding="utf-8")
    with pytest.raises(protocol.ProtocolChanged, match="config"):
        protocol.verify(proto, config, record)


def test_a_new_version_needs_a_new_freeze(frozen):
    proto, config, record = frozen
    proto.write_text("# Protocol\n\nVersion: 2\n\nRule one, changed.\n", encoding="utf-8")
    with pytest.raises(protocol.FreezeOutdated):
        protocol.verify(proto, config, record)
    protocol.freeze("2026-12-01", 2026, proto, config, record)
    assert protocol.verify(proto, config, record)["version"] == 2


def test_line_endings_do_not_change_the_hash(frozen, tmp_path):
    proto, config, record = frozen
    proto.write_bytes(proto.read_bytes().replace(b"\n", b"\r\n"))
    assert protocol.verify(proto, config, record)["version"] == 1


def test_the_real_protocol_freeze_verifies():
    if not protocol.FREEZE_PATH.exists():
        pytest.skip("docs/ai/protocol_freeze.json has not been written.")
    assert protocol.verify()["version"] == protocol.protocol_version()


# ---- The locked test split -------------------------------------------------------------------------------------


@pytest.fixture
def data_dir(tmp_path):
    rows = pd.DataFrame({"pair_id": ["a", "b", "c"], "split": ["train", "validation", "test"], "good": [1, 0, 1]})
    rows.to_csv(tmp_path / "pairs.csv", index=False)
    return tmp_path


def test_train_and_validation_load_freely(data_dir):
    assert list(splits.load_train(data_dir)["pair_id"]) == ["a"]
    assert list(splits.load_validation(data_dir)["pair_id"]) == ["b"]
    assert not (data_dir / splits.ACCESS_LOG).exists()


def test_test_split_raises_without_final(data_dir):
    with pytest.raises(splits.TestSplitLocked):
        splits.load_test(data_dir=data_dir)
    with pytest.raises(splits.TestSplitLocked):
        splits.load_test(final=False, caller="me", when="2026-11-28 12:00", data_dir=data_dir)
    assert not (data_dir / splits.ACCESS_LOG).exists()


def test_test_split_opens_with_final_and_logs_the_access(data_dir):
    test = splits.load_test(final=True, caller="final evaluation", when="2026-12-10 09:00", data_dir=data_dir)
    assert list(test["pair_id"]) == ["c"]
    splits.load_test(final=True, caller="second look", when="2026-12-10 09:05", data_dir=data_dir)
    log = (data_dir / splits.ACCESS_LOG).read_text(encoding="utf-8").splitlines()
    assert log == ["2026-12-10 09:00\tfinal evaluation", "2026-12-10 09:05\tsecond look"]


def test_test_split_needs_a_caller_and_a_time(data_dir):
    with pytest.raises(ValueError):
        splits.load_test(final=True, data_dir=data_dir)
