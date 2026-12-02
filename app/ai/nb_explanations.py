"""Explanation templates for the Naive Bayes match: ONE file, to be reviewed by the project owner.

Each variable has one plain sentence per bin class. A sentence is shown as a helpful reason only when that
evidence clearly raises the estimate, and with ", which lowers the match." only when it clearly lowers it
("clearly" = the threshold stored in the parameter file). So evidence that lowers the estimate can never produce a
helpful-sounding sentence.

Bin classes: quantile variables use "low" (first bin), "mid" and "high" (last bin); counts use "0", "1" and "2+";
categories use their own values. The text never describes the match as a guarantee about the person or the trip.
"""

TEMPLATES = {
    "jaccard": {"low": "You share few interests.", "mid": "You share some interests.",
                "high": "You share many interests."},
    "shared_interest_count": {"0": "You share no listed interests.", "1": "You share one interest.",
                              "2+": "You share several interests."},
    "detour_min": {"low": "The driver's detour is short.", "mid": "The driver's detour is moderate.",
                   "high": "The driver's detour is long."},
    "arrival_gap_abs_min": {"low": "The pickup time matches closely.", "mid": "The pickup time is a few minutes off.",
                            "high": "The pickup time is far from the wanted time."},
    "arrival_gap_min": {"low": "The driver would arrive before the wanted time.",
                        "mid": "The driver would arrive close to the wanted time.",
                        "high": "The driver would arrive after the wanted time."},
    "peak_flag": {"1": "The trip is at a busy hour.", "0": "The trip is outside the busy hours."},
    "hour_of_day": {"low": "The trip is early in the day.", "mid": "The trip is in the middle of the day.",
                    "high": "The trip is late in the day."},
    "conversation_pair": {"same": "You both like the same amount of conversation.",
                          "one_depends": "One of you is flexible about conversation.",
                          "talkative_quiet": "One of you likes to talk and the other prefers quiet."},
    "education_match": {"1": "You have a similar study background.", "0": "Your study backgrounds differ."},
    "ride_distance_km": {"low": "The trip is short.", "mid": "The trip is of medium length.",
                         "high": "The trip is long."},
}

LOWERS_SUFFIX = ", which lowers the match."


def bin_class(spec: dict, label: str) -> str:
    """Map a bin label to the template key of its variable."""
    if spec["kind"] == "quantile":
        index, last = int(label[1:]), len(spec["edges"])
        return "low" if index == 0 else "high" if index == last else "mid"
    if spec["kind"] == "count":
        return label if label in ("0", "1") else "2+"
    return label


def phrase(variable: str, spec: dict, label: str, helps: bool) -> str:
    """The sentence for one piece of evidence; helps=False turns it into a "lowers the match" sentence."""
    text = TEMPLATES.get(variable, {}).get(bin_class(spec, label))
    if text is None:                                  # a variable or bin without a template: a neutral sentence
        return "This detail of the trip fits well." if helps else "This detail of the trip lowers the match."
    return text if helps else text[:-1] + LOWERS_SUFFIX
