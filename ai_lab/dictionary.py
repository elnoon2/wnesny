"""The data dictionary: the single source of truth for every exported column.

Every column of pairs.csv and hidden_truth.csv is described here once. The generator writes its columns in this
order, the model step reads EVIDENCE_COLUMNS from here, and ai_lab/data_dictionary.md and .csv are generated from
this list (`python -m ai_lab.dictionary`). A test checks that the files contain exactly these columns.

Roles:
- identifier: names a row or a person; never evidence.
- split: which split the row belongs to.
- evidence: what the model may see (already masked: hidden values are missing, never 0).
- outcome: what the model predicts.
- analysis-only: kept for checks, baselines and error analysis; NOT model evidence (gender is here).
- hidden-truth: the true values that generated the outcome; in a separate file on purpose.
"""

import csv
from dataclasses import astuple, dataclass, fields
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROLES = ("identifier", "split", "evidence", "outcome", "analysis-only", "hidden-truth")


@dataclass(frozen=True)
class Column:
    name: str
    file: str            # "pairs.csv" or "hidden_truth.csv"
    type: str
    unit: str
    description: str
    allowed: str
    missing: str
    role: str


P, H = "pairs.csv", "hidden_truth.csv"
NEVER = "never missing"

COLUMNS = (
    # ---- pairs.csv -------------------------------------------------------------------------------------------
    Column("pair_id", P, "text", "", "rider id and ride id joined by '|'", "unique", NEVER, "identifier"),
    Column("scenario_id", P, "text", "", "one rider's request (each rider has one request)", "R0001...", NEVER,
           "identifier"),
    Column("rider_id", P, "text", "", "simulated rider", "R0001...", NEVER, "identifier"),
    Column("driver_id", P, "text", "", "simulated driver", "D0001...", NEVER, "identifier"),
    Column("ride_id", P, "text", "", "one ride offer of the driver", "D0001-1, D0001-2", NEVER, "identifier"),
    Column("split", P, "text", "", "split of BOTH the rider and the driver", "train, validation, test", NEVER,
           "split"),
    Column("shared_interest_count", P, "integer", "interests", "interests the rider and the driver both list",
           "0 to 8", "the rider hides their interests", "evidence"),
    Column("jaccard", P, "decimal", "ratio", "shared interests / all interests of the two people", "0 to 1",
           "the rider hides their interests", "evidence"),
    Column("detour_min", P, "decimal", "free-flow minutes", "T(A,B) + T(B,C) + T(C,D) - T(A,D), at least 0",
           "0 to 10", NEVER, "evidence"),
    Column("arrival_gap_min", P, "decimal", "minutes", "driver's arrival at the pickup minus the wanted time "
           "(positive = late)", "-15 to 15", NEVER, "evidence"),
    Column("arrival_gap_abs_min", P, "decimal", "minutes", "absolute value of arrival_gap_min", "0 to 15", NEVER,
           "evidence"),
    Column("peak_flag", P, "integer", "", "1 if the pickup time is in a peak window (Sunday to Thursday, 07-10 and "
           "16-20)", "0 or 1", NEVER, "evidence"),
    Column("hour_of_day", P, "integer", "hour", "hour of the driver's arrival at the pickup (analysis-only since "
           "protocol v1.1: peak_flag carries the same concept)", "6 to 23", NEVER, "analysis-only"),
    Column("conversation_pair", P, "text", "", "the two conversation preferences", "same, one_depends, "
           "talkative_quiet", NEVER, "evidence"),
    Column("education_match", P, "integer", "", "1 if same field of study or same institution", "0 or 1",
           "either person's education is not public", "evidence"),
    Column("ride_distance_km", P, "decimal", "road km", "the rider's own trip, pickup to drop-off (snapped)",
           "> 0", NEVER, "evidence"),
    Column("rating", P, "integer", "stars", "simulated rating of the trip", "1 to 5", NEVER, "outcome"),
    Column("good", P, "integer", "", "1 if rating >= 4 (the target)", "0 or 1", NEVER, "outcome"),
    Column("interests_hidden", P, "integer", "", "1 if the rider hides their interests", "0 or 1", NEVER,
           "analysis-only"),
    Column("education_hidden", P, "integer", "", "1 if education_match is missing because of visibility",
           "0 or 1", NEVER, "analysis-only"),
    Column("driver_to_pickup_min", P, "decimal", "free-flow minutes", "T(A,B): input of the nearest-driver "
           "baseline", ">= 0", NEVER, "analysis-only"),
    Column("snap_max_km", P, "decimal", "km", "largest snap distance of A, B, C, D (error analysis)", "0 to 1.5",
           NEVER, "analysis-only"),
    Column("rider_gender", P, "text", "", "self-declared; ONLY for the fairness check, never evidence",
           "female, male", NEVER, "analysis-only"),
    Column("driver_gender", P, "text", "", "self-declared; ONLY for the fairness check, never evidence",
           "female, male", NEVER, "analysis-only"),
    Column("rider_same_gender_only", P, "integer", "", "rider's same-gender preference (to re-check feasibility)",
           "0 or 1", NEVER, "analysis-only"),
    Column("driver_same_gender_only", P, "integer", "", "driver's same-gender preference (to re-check "
           "feasibility)", "0 or 1", NEVER, "analysis-only"),
    Column("rider_conversation", P, "text", "", "rider's conversation preference (weighted-engine baseline)",
           "talkative, quiet, depends", NEVER, "analysis-only"),
    Column("driver_conversation", P, "text", "", "driver's conversation preference (weighted-engine baseline)",
           "talkative, quiet, depends", NEVER, "analysis-only"),
    Column("rider_interests_shown", P, "text", "", "rider's interests as shown, ';'-separated "
           "(weighted-engine baseline)", "app interests", "the rider hides their interests", "analysis-only"),
    Column("driver_interests", P, "text", "", "driver's interests, ';'-separated (weighted-engine baseline)",
           "app interests", NEVER, "analysis-only"),
    Column("departure_time", P, "text", "ISO time", "driver leaves A", "on the anchor Monday", NEVER,
           "analysis-only"),
    Column("wanted_time", P, "text", "ISO time", "rider's wanted pickup time", "on the anchor Monday", NEVER,
           "analysis-only"),
    Column("arrival_time", P, "text", "ISO time", "driver reaches B: departure + T(A,B)", "on the anchor Monday",
           NEVER, "analysis-only"),
    Column("origin_lat", P, "decimal", "degrees", "A, driver's start", "Cairo and Giza", NEVER, "analysis-only"),
    Column("origin_lng", P, "decimal", "degrees", "A, driver's start", "Cairo and Giza", NEVER, "analysis-only"),
    Column("destination_lat", P, "decimal", "degrees", "D, driver's destination", "Cairo and Giza", NEVER,
           "analysis-only"),
    Column("destination_lng", P, "decimal", "degrees", "D, driver's destination", "Cairo and Giza", NEVER,
           "analysis-only"),
    Column("pickup_lat", P, "decimal", "degrees", "B, rider's pickup", "Cairo and Giza", NEVER, "analysis-only"),
    Column("pickup_lng", P, "decimal", "degrees", "B, rider's pickup", "Cairo and Giza", NEVER, "analysis-only"),
    Column("dropoff_lat", P, "decimal", "degrees", "C, rider's drop-off", "Cairo and Giza", NEVER,
           "analysis-only"),
    Column("dropoff_lng", P, "decimal", "degrees", "C, rider's drop-off", "Cairo and Giza", NEVER,
           "analysis-only"),
    # ---- hidden_truth.csv ------------------------------------------------------------------------------------
    Column("pair_id", H, "text", "", "joins to pairs.csv", "unique", NEVER, "identifier"),
    Column("true_jaccard", H, "decimal", "ratio", "Jaccard before masking", "0 to 1", NEVER, "hidden-truth"),
    Column("true_shared_count", H, "integer", "interests", "shared interests before masking", "0 to 8", NEVER,
           "hidden-truth"),
    Column("true_education_match", H, "integer", "", "education match before masking", "0 or 1", NEVER,
           "hidden-truth"),
    Column("conversation_match", H, "decimal", "", "1 same, 0.5 one depends, 0 talkative with quiet",
           "0, 0.5, 1", NEVER, "hidden-truth"),
    Column("both_talkative", H, "integer", "", "1 if both prefer talking (the interaction)", "0 or 1", NEVER,
           "hidden-truth"),
    Column("rider_community", H, "integer", "", "latent interest community of the rider", "0 to 4", NEVER,
           "hidden-truth"),
    Column("driver_community", H, "integer", "", "latent interest community of the driver", "0 to 4", NEVER,
           "hidden-truth"),
    Column("driver_effect", H, "decimal", "latent units", "hidden per-driver quality", "normal", NEVER,
           "hidden-truth"),
    Column("rider_effect", H, "decimal", "latent units", "hidden per-rider pickiness", "normal", NEVER,
           "hidden-truth"),
    Column("noise", H, "decimal", "latent units", "per-trip noise", "normal", NEVER, "hidden-truth"),
    Column("b0", H, "decimal", "latent units", "calibrated intercept (same for every row)", "", NEVER,
           "hidden-truth"),
    Column("latent_u", H, "decimal", "latent units", "the latent satisfaction u", "", NEVER, "hidden-truth"),
)


def columns_of(file: str) -> list[str]:
    """Column names of one file, in export order."""
    return [c.name for c in COLUMNS if c.file == file]


EVIDENCE_COLUMNS = [c.name for c in COLUMNS if c.role == "evidence"]
PAIRS_COLUMNS = columns_of(P)
HIDDEN_COLUMNS = columns_of(H)


def write_dictionary(directory: Path = PACKAGE_DIR) -> tuple[Path, Path]:
    """Write data_dictionary.md and data_dictionary.csv next to this module."""
    names = [f.name for f in fields(Column)]
    csv_path, md_path = directory / "data_dictionary.csv", directory / "data_dictionary.md"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(names)
        writer.writerows(astuple(c) for c in COLUMNS)
    lines = ["# Data dictionary (generated by `python -m ai_lab.dictionary`; do not edit by hand)", "",
             f"Model evidence columns ({len(EVIDENCE_COLUMNS)}): " + ", ".join(f"`{n}`" for n in EVIDENCE_COLUMNS),
             "", "| " + " | ".join(names) + " |", "|" + "---|" * len(names)]
    lines += ["| " + " | ".join(str(v).replace("|", "\\|") for v in astuple(c)) + " |" for c in COLUMNS]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return md_path, csv_path


if __name__ == "__main__":
    for path in write_dictionary():
        print("wrote", path)
