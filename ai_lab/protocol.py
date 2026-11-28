"""Freeze the evaluation protocol: record SHA-256 hashes of the protocol text and of the data-generation config.

    venv-analysis\\Scripts\\python -m ai_lab.protocol freeze 2026-11-28
    venv-analysis\\Scripts\\python -m ai_lab.protocol verify

Why: pre-registration only means something if nobody can quietly change the rules after seeing results. verify()
fails when the protocol or the config changed but the protocol's version number did not.

Hashes are taken over the text with line endings normalised to '\\n', so a Windows checkout (CRLF) hashes the same
as the committed file. The date is passed in by the caller: nothing here reads the clock.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = PROJECT_ROOT / "docs" / "ai" / "EVALUATION_PROTOCOL.md"
CONFIG_PATH = PROJECT_ROOT / "ai_lab" / "config.py"
FREEZE_PATH = PROJECT_ROOT / "docs" / "ai" / "protocol_freeze.json"
VERSION_PATTERN = re.compile(r"^Version:\s*(\d+(?:\.\d+)*)\s*$", re.MULTILINE)


class ProtocolChanged(RuntimeError):
    """The protocol or the config changed while the version number stayed the same."""


class FreezeOutdated(RuntimeError):
    """The protocol has a new version number that was never frozen."""


def text_hash(path: Path) -> str:
    """SHA-256 of the file's text with '\\r\\n' turned into '\\n'."""
    text = Path(path).read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def protocol_version(path: Path = PROTOCOL_PATH) -> int | str:
    """The version on the protocol's 'Version: N' line: a whole number stays an int (1), an amendment stays text
    ("1.1"), so two versions compare exactly as written."""
    match = VERSION_PATTERN.search(Path(path).read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{path} has no 'Version: N' line.")
    text = match.group(1)
    return int(text) if text.isdigit() else text


def freeze(date_text: str, seed: int = 2026, protocol_path: Path = PROTOCOL_PATH, config_path: Path = CONFIG_PATH,
           freeze_path: Path = FREEZE_PATH) -> dict:
    """Write the freeze record and return it."""
    record = {"version": protocol_version(protocol_path), "date": date_text, "seed": seed,
              "protocol_file": Path(protocol_path).name, "protocol_sha256": text_hash(protocol_path),
              "config_file": Path(config_path).name, "config_sha256": text_hash(config_path)}
    Path(freeze_path).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    return record


def verify(protocol_path: Path = PROTOCOL_PATH, config_path: Path = CONFIG_PATH,
           freeze_path: Path = FREEZE_PATH) -> dict:
    """Return the freeze record if nothing changed; raise a clear error otherwise."""
    record = json.loads(Path(freeze_path).read_text(encoding="utf-8"))
    changed = [name for name, path, key in (("protocol", protocol_path, "protocol_sha256"),
                                            ("config", config_path, "config_sha256"))
               if text_hash(path) != record[key]]
    if not changed:
        return record
    version = protocol_version(protocol_path)
    if version == record["version"]:
        raise ProtocolChanged(f"The {' and '.join(changed)} changed after the freeze of version {version}, but the "
                              f"protocol version is still {version}. Undo the change, or raise the version, "
                              f"document why, and freeze again.")
    raise FreezeOutdated(f"The protocol is now version {version}, but the freeze is for version "
                         f"{record['version']}. Run the freeze again for the new version.")


# ---- The model freeze (protocol v1.2 section 6a) ----------------------------------------------------------------

MODEL_FREEZE_PATH = PROJECT_ROOT / "docs" / "ai" / "model_freeze.json"
NB_PARAMS_PATH = PROJECT_ROOT / "app" / "ai" / "data" / "nb_params_v1.json"
LOGISTIC_PATH = PROJECT_ROOT / "ai_lab" / "results" / "logistic_models_v1.json"
ANALYSIS_PATH = PROJECT_ROOT / "ai_lab" / "results" / "validation_analysis.json"


class ModelFreezeMismatch(RuntimeError):
    """A frozen model file, the Platt parameters, the config or the protocol differ from the model freeze."""


def file_fnv1a(path: Path) -> str:
    """64-bit FNV-1a (the app's checksum) of a text file with line endings normalised to '\\n'."""
    from app.ai.naive_bayes import fnv1a_64
    return fnv1a_64(Path(path).read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8"))


def model_freeze_record(date_text: str, nb_path: Path = NB_PARAMS_PATH, logistic_path: Path = LOGISTIC_PATH,
                        analysis_path: Path = ANALYSIS_PATH, protocol_path: Path = PROTOCOL_PATH,
                        config_path: Path = CONFIG_PATH) -> dict:
    """Everything the final run must find unchanged. The Platt parameters are copied from the validation analysis
    (fitted on the whole validation split from the TRAIN-only model's outputs)."""
    platt = json.loads(Path(analysis_path).read_text(encoding="utf-8"))["calibration"]["platt_final_for_test_run"]
    return {"protocol_version": protocol_version(protocol_path), "protocol_sha256": text_hash(protocol_path),
            "config_sha256": text_hash(config_path), "date": date_text,
            "nb_params_file": "app/ai/data/nb_params_v1.json", "nb_params_fnv1a": file_fnv1a(nb_path),
            "logistic_models_file": "ai_lab/results/logistic_models_v1.json",
            "logistic_models_fnv1a": file_fnv1a(logistic_path),
            "platt": {"a": platt["a"], "b": platt["b"], "fitted_on": platt["fitted_on"]}}


def write_model_freeze(date_text: str, path: Path = MODEL_FREEZE_PATH, **paths) -> dict:
    record = model_freeze_record(date_text, **paths)
    Path(path).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    return record


def verify_model_freeze(path: Path = MODEL_FREEZE_PATH, **paths) -> dict:
    """Return the model freeze if every checksum, the Platt parameters and the versions still match; raise
    ModelFreezeMismatch naming what changed otherwise."""
    frozen = json.loads(Path(path).read_text(encoding="utf-8"))
    now = model_freeze_record(frozen["date"], **paths)
    changed = [key for key in now if key != "date" and now[key] != frozen[key]]
    if changed:
        raise ModelFreezeMismatch(f"The model freeze does not match: {', '.join(changed)} changed. The final run "
                                  f"refuses to start.")
    return frozen


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "freeze":
        print(json.dumps(freeze(sys.argv[2]), indent=1))
    elif len(sys.argv) == 2 and sys.argv[1] == "verify":
        print("Protocol freeze verified:", json.dumps(verify()))
    elif len(sys.argv) >= 3 and sys.argv[1] == "freeze-models":
        print(json.dumps(write_model_freeze(sys.argv[2]), indent=1))
    elif len(sys.argv) == 2 and sys.argv[1] == "verify-models":
        print("Model freeze verified:", json.dumps(verify_model_freeze()))
    else:
        print("usage: python -m ai_lab.protocol freeze <date> | verify | freeze-models <date> | verify-models")
        sys.exit(2)
