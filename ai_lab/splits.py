"""Loaders for the three splits. The TEST split is locked: it opens only with final=True, and every opening is logged.

Why: the protocol (docs/ai/EVALUATION_PROTOCOL.md) says the test split is used exactly once, for the final run. A
loader that refuses by default makes an accidental peek impossible, and the log makes every real opening visible.
The log line's time is passed in by the caller: nothing here reads the clock.
"""

from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"
ACCESS_LOG = "test_access.log"


class TestSplitLocked(PermissionError):
    """The test split was requested without final=True."""


def _load(split: str, data_dir: Path) -> pd.DataFrame:
    pairs = pd.read_csv(Path(data_dir) / "pairs.csv")
    return pairs[pairs["split"] == split].reset_index(drop=True)


def load_train(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    return _load("train", data_dir)


def load_validation(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    return _load("validation", data_dir)


def load_test(*, final: bool = False, caller: str = "", when: str = "", data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """The test split, only for the final run. Appends 'when<TAB>caller' to test_access.log before returning."""
    if not final:
        raise TestSplitLocked("The test split is locked. Pass final=True only for the single final evaluation run "
                              "(docs/ai/EVALUATION_PROTOCOL.md, rule 8).")
    if not caller or not when:
        raise ValueError("Opening the test split needs a caller name and a time text for the access log.")
    with (Path(data_dir) / ACCESS_LOG).open("a", encoding="utf-8", newline="\n") as log:
        log.write(f"{when}\t{caller}\n")
    return _load("test", data_dir)
