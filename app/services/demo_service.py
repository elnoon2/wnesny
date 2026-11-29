"""'Try the model' on the Results dashboard: score a made-up pair with the Naive Bayes model the site uses.

No database writes, no network: the form is validated into the model's evidence and scored by
app.ai.naive_bayes.predict, exactly as Find a ride scores a real pair. Anything left blank is MISSING evidence and is
skipped by the model, never counted as a zero.
"""

from types import SimpleNamespace

from app.ai import naive_bayes as nb
from app.exceptions import BusinessRuleError
from app.models import CONVERSATION_PREFERENCES
from app.services import ai_matching

NAME_MAX = 60
MAX_INTERESTS = 20
VARIABLE_LABELS = {"shared_interest_count": "Shared interests", "jaccard": "Interest overlap",
                   "detour_min": "Driver's detour", "arrival_gap_abs_min": "Pickup time difference",
                   "arrival_gap_min": "Pickup time difference (signed)", "peak_flag": "Busy hour",
                   "conversation_pair": "Conversation preferences", "education_match": "Study background",
                   "ride_distance_km": "Trip length", "hour_of_day": "Hour of the day"}
EDUCATION_CHOICES = {"same": "Same field or institution", "different": "Different", "hidden": "Not shared (private)"}


def _person(form, prefix: str, label: str, allowed_interests: set) -> SimpleNamespace:
    name = (form.get(f"{prefix}_name") or "").strip() or label
    if len(name) > NAME_MAX:
        raise BusinessRuleError(f"{label}: the name must be at most {NAME_MAX} characters.")
    interests = [i.strip() for i in form.getlist(f"{prefix}_interests") if i.strip()]
    if any(i not in allowed_interests for i in interests):
        raise BusinessRuleError(f"{label}: please choose interests from the list.")
    if len(interests) > MAX_INTERESTS:
        raise BusinessRuleError(f"{label}: choose at most {MAX_INTERESTS} interests.")
    preference = (form.get(f"{prefix}_preference") or "").strip()
    if preference not in CONVERSATION_PREFERENCES:
        raise BusinessRuleError(f"{label}: please choose a valid conversation preference.")
    return SimpleNamespace(name=name, interests=sorted(set(interests)), conversation_preference=preference)


def _number(form, name: str, label: str, low: float, high: float, required: bool):
    """A number in [low, high], or None when left blank and not required."""
    text = (form.get(name) or "").strip()
    if not text:
        if required:
            raise BusinessRuleError(f"Please enter the {label}.")
        return None
    try:
        value = float(text)
    except ValueError:
        raise BusinessRuleError(f"The {label} must be a number.") from None
    if not low <= value <= high:
        raise BusinessRuleError(f"The {label} must be between {low:g} and {high:g}.")
    return value


def evidence_from_form(form, a, b) -> dict:
    """The model's evidence from the form. Blank fields and private education stay None (skipped)."""
    shared = len(set(a.interests) & set(b.interests)) if a.interests and b.interests else None
    education = (form.get("education") or "hidden").strip()
    if education not in EDUCATION_CHOICES:
        raise BusinessRuleError("Please choose a valid study background option.")
    peak = (form.get("peak") or "").strip()
    if peak not in ("", "yes", "no"):
        raise BusinessRuleError("Please choose whether the trip is at a busy hour.")
    return {
        "shared_interest_count": shared,
        "detour_min": _number(form, "detour_min", "driver's detour in minutes", 0, 10, required=True),
        "arrival_gap_abs_min": _number(form, "gap_min", "pickup time difference in minutes", 0, 15, required=False),
        "peak_flag": None if not peak else int(peak == "yes"),
        "conversation_pair": ai_matching.conversation_pair(a.conversation_preference, b.conversation_preference),
        "education_match": {"same": 1, "different": 0, "hidden": None}[education],
        "ride_distance_km": _number(form, "trip_km", "trip length in km", 0.5, 80, required=False),
    }


def try_model(form, interest_names) -> dict:
    """Validate the form and score person B as a driver for person A with the site's Naive Bayes model."""
    allowed = set(interest_names)
    a = _person(form, "a", "Person A", allowed)
    b = _person(form, "b", "Person B", allowed)
    params = ai_matching.model_params()
    evidence = evidence_from_form(form, a, b)
    prediction = nb.predict(params, evidence)
    by_variable = {c.variable: c for c in prediction.contributions}
    rows = [{"label": VARIABLE_LABELS.get(name, name), "used": name in by_variable,
             "bin": by_variable[name].bin if name in by_variable else None,
             "log_odds": round(by_variable[name].log_odds, 3) if name in by_variable else None}
            for name in params["evidence"]]
    return {"a": a, "b": b, "score": nb.match_percentage(prediction), "probability": prediction.probability,
            "prior": params["prior_good"], "rows": rows, "reasons": list(prediction.reasons)}
