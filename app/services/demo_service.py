"""'Try the engine' on the Results Dashboard: score two made-up people with the engine's PURE functions.

No database, no network: inputs are validated plain values, and the result comes from
matching_service.score_ride (factor_scores + combine + build_explanation).
"""

from datetime import datetime
from types import SimpleNamespace

from app.exceptions import BusinessRuleError
from app.models import CONVERSATION_PREFERENCES
from app.services import matching_service as ms
from app.services.validation import EDUCATION_LEVEL_LABELS

NAME_MAX = 60
TEXT_MAX = 150
MAX_INTERESTS = 20
FACTOR_LABELS = {"interests": "Shared interests", "route": "Route and time", "education": "Education",
                 "conversation": "Conversation preference"}


def _person(form, prefix: str, label: str, allowed_interests: set) -> SimpleNamespace:
    name = (form.get(f"{prefix}_name") or "").strip() or label
    if len(name) > NAME_MAX:
        raise BusinessRuleError(f"{label}: the name must be at most {NAME_MAX} characters.")

    interests = [i.strip() for i in form.getlist(f"{prefix}_interests") if i.strip()]
    unknown = [i for i in interests if i not in allowed_interests]
    if unknown:
        raise BusinessRuleError(f"{label}: please choose interests from the list.")
    if len(interests) > MAX_INTERESTS:
        raise BusinessRuleError(f"{label}: choose at most {MAX_INTERESTS} interests.")

    preference = (form.get(f"{prefix}_preference") or "").strip()
    if preference not in CONVERSATION_PREFERENCES:
        raise BusinessRuleError(f"{label}: please choose a valid conversation preference.")

    level = (form.get(f"{prefix}_level") or "").strip() or None
    if level is not None and level not in EDUCATION_LEVEL_LABELS:
        raise BusinessRuleError(f"{label}: please choose a valid education level.")
    texts = {}
    for field in ("institution", "field_of_study"):
        value = (form.get(f"{prefix}_{field}") or "").strip()
        if len(value) > TEXT_MAX:
            raise BusinessRuleError(f"{label}: {field.replace('_', ' ')} must be at most {TEXT_MAX} characters.")
        texts[field] = value or None

    return SimpleNamespace(
        name=name,
        interests=sorted(set(interests)),
        conversation_preference=preference,
        education_visibility="public" if form.get(f"{prefix}_public") else "private",
        education_level=level,
        institution=texts["institution"],
        field_of_study=texts["field_of_study"],
    )


def try_engine(form, interest_names, cfg: ms.MatchConfig) -> dict:
    """Validate the form and score person B as a driver for person A (no ride, so no route factor)."""
    allowed = set(interest_names)
    a = _person(form, "a", "Person A", allowed)
    b = _person(form, "b", "Person B", allowed)
    ride = SimpleNamespace(departure_time=datetime(2000, 1, 1), origin="", destination="", driver=b)
    result = ms.score_ride(a, a.interests, ride, b.interests, None, ms.MatchQuery(), cfg)

    rows = []
    for factor in ("interests", "route", "education", "conversation"):
        item = (result["breakdown"] or {}).get(factor)
        rows.append({
            "factor": factor,
            "label": FACTOR_LABELS[factor],
            "used": item is not None,
            "score": round(item["score"] * 100) if item else None,
            "weight": round(item["weight_used"] * 100) if item else None,
            "points": round(item["contribution"], 1) if item else None,
        })
    return {"a": a, "b": b, "score": result["score"], "rows": rows, "reasons": result["reasons"]}
