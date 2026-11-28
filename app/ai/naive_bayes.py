"""Naive Bayes scoring for the app: P(good trip | the evidence that is present). Standard library only.

    log_odds    = log(P(good) / P(not good)) + sum over PRESENT evidence of log(P(bin | good) / P(bin | not good))
    probability = 1 / (1 + exp(-log_odds))

Why log space: multiplying many probabilities below 1 underflows to 0; adding their logarithms never does.
Why "present": a missing value (hidden by the user, or None) is simply left out. In Naive Bayes that is exactly the
same as a model without that variable, so hiding information never counts against anyone.

The learned numbers live in a small JSON file (app/ai/data/nb_params_v1.json) written by ai_lab/naive_bayes.py.
The file carries its own checksum (64-bit FNV-1a, written by hand below); load_params refuses a modified file or an
incompatible version. The checksum catches damage and hand edits; it is not a cryptographic signature.
The percentage means "expected probability of a good trip according to the model", nothing more.
Deterministic: no clock, no network.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.ai.nb_explanations import phrase

PARAMS_PATH = Path(__file__).resolve().parent / "data" / "nb_params_v1.json"
FORMAT = "wnesny-naive-bayes/1"
SUPPORTED_PROTOCOL_VERSIONS = ("1.1",)
MAX_REASONS = 3


class ParamsRefused(ValueError):
    """The parameter file is corrupted, edited by hand, or made for another format or protocol version."""


@dataclass(frozen=True)
class Contribution:
    variable: str
    bin: str
    log_odds: float           # log(P(bin | good) / P(bin | not good)); positive helps


@dataclass(frozen=True)
class Prediction:
    probability: float
    log_odds: float
    contributions: tuple      # every present variable, sorted by absolute contribution (largest first)
    reasons: tuple            # at most three plain sentences


# ---- The parameter file -----------------------------------------------------------------------------------------


FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3


def fnv1a_64(data: bytes) -> str:
    """64-bit FNV-1a: for every byte, XOR it into the hash, then multiply by a fixed prime (mod 2^64).
    Any changed byte changes the result. Written by hand so the app needs no extra module."""
    value = FNV_OFFSET
    for byte in data:
        value = ((value ^ byte) * FNV_PRIME) % 2 ** 64
    return f"{value:016x}"


def checksum(params: dict) -> str:
    """Checksum of the parameters without the checksum field, written in one fixed way (sorted keys, no spaces)."""
    body = {key: value for key, value in params.items() if key != "checksum"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return fnv1a_64(text.encode("utf-8"))


def check_params(params: dict) -> dict:
    """Refuse anything we cannot use; return the parameters unchanged otherwise."""
    if params.get("format") != FORMAT:
        raise ParamsRefused(f"Unknown parameter format {params.get('format')!r}; expected {FORMAT!r}.")
    if str(params.get("protocol_version")) not in SUPPORTED_PROTOCOL_VERSIONS:
        raise ParamsRefused(f"Parameters made for protocol version {params.get('protocol_version')!r}; this scorer "
                            f"supports {', '.join(SUPPORTED_PROTOCOL_VERSIONS)}.")
    if params.get("checksum") != checksum(params):
        raise ParamsRefused("The parameter file does not match its checksum: it was changed or damaged.")
    return params


def load_params(path: Path = PARAMS_PATH) -> dict:
    return check_params(json.loads(Path(path).read_text(encoding="utf-8")))


# ---- Bins ---------------------------------------------------------------------------------------------------------


def is_missing(value) -> bool:
    """None, or a float NaN (how pandas writes an empty cell), means the evidence is not there."""
    return value is None or (isinstance(value, float) and math.isnan(value))


def bin_of(spec: dict, value) -> str:
    """The bin label of a present value, by the variable's rule.

    quantile: "b0", "b1", ...: b0 is below the first edge, bk is at or above the k-th edge.
    count:    "0", "1", "2", "3+" (values at or above the cap share the last bin).
    category: the value itself as text (1.0 and 1 are the same category "1").
    """
    if spec["kind"] == "quantile":
        return f"b{sum(1 for edge in spec['edges'] if float(value) >= edge)}"     # edges at or below the value
    if spec["kind"] == "count":
        cap = spec["cap"]
        return f"{cap}+" if int(value) >= cap else str(int(value))
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


# ---- Scoring ------------------------------------------------------------------------------------------------------


def contribution(spec: dict, label: str) -> float:
    """log(P(bin | good) / P(bin | not good)); a bin never seen in training uses the Laplace floor of each class."""
    p_good = spec["p_good"].get(label, spec["floor_good"])
    p_bad = spec["p_not_good"].get(label, spec["floor_not_good"])
    return math.log(p_good / p_bad)


def sigmoid(x: float) -> float:
    """1 / (1 + e^-x), written two ways so that neither branch can overflow."""
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def prior_log_odds(params: dict) -> float:
    p = params["prior_good"]
    return math.log(p / (1 - p))


def contributions_for(params: dict, evidence: dict) -> list[Contribution]:
    """One Contribution per model variable that is PRESENT in the evidence. Absent variables add nothing."""
    found = []
    for name in params["evidence"]:
        value = evidence.get(name)
        if is_missing(value):
            continue
        spec = params["variables"][name]
        label = bin_of(spec, value)
        found.append(Contribution(name, label, contribution(spec, label)))
    return found


def reasons_for(params: dict, contributions: list[Contribution]) -> tuple:
    """Up to three sentences, strongest first. Only clearly positive evidence gives a helpful sentence and only
    clearly negative evidence gives a "lowers the match" sentence: |contribution| must be above the
    explanation_threshold stored in the parameter file."""
    threshold = params["explanation_threshold"]
    sentences = []
    for item in contributions:
        if abs(item.log_odds) <= threshold:
            continue
        spec = params["variables"][item.variable]
        sentences.append(phrase(item.variable, spec, item.bin, helps=item.log_odds > 0))
        if len(sentences) == MAX_REASONS:
            break
    return tuple(sentences)


def predict(params: dict, evidence: dict) -> Prediction:
    """The probability of a good trip, its log-odds, every contribution, and up to three reasons."""
    found = sorted(contributions_for(params, evidence), key=lambda c: (-abs(c.log_odds), c.variable))
    log_odds = prior_log_odds(params) + sum(c.log_odds for c in found)
    return Prediction(probability=sigmoid(log_odds), log_odds=log_odds, contributions=tuple(found),
                      reasons=reasons_for(params, found))


def match_percentage(prediction: Prediction) -> int:
    """The number shown to users: the expected probability of a good trip according to the model, in percent."""
    return round(prediction.probability * 100)
