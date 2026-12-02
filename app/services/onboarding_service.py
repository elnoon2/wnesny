"""The optional interest questionnaire and the review of its suggestions. The interface is English; answers may be
written in English, Egyptian Arabic or Franco (interest_ai understands all three).

- Offered right after registration and any time from the profile. Skipping is always allowed.
- Five indirect questions in English: a mix of choices and short free text. The conversation question is an EXPLICIT choice that
  sets the conversation preference directly; it is never inferred.
- Suggestions come from interest_ai (local model by default, optional embedding model with a local fallback). Low
  evidence means no suggestion (the model abstains). Each suggestion shows a short snippet of the user's own words.
- Only interests the user ACCEPTS (or adds themselves) become their interests, and only those are used for matching.
- The field of study can be confirmed here, with its visibility (the existing education visibility setting).
"""

from flask import current_app
from sqlalchemy import delete, select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import EDUCATION_VISIBILITIES, Interest, InterestSuggestion, OnboardingAnswer, User
from app.models.base import local_now
from app.services import interest_ai

TEXT_MAX_LENGTH = 300
CUSTOM_MAX = 5
CUSTOM_NAME_MAX = 40

QUESTIONS = [
    {"key": "free_day", "kind": "choice_text",
     "text": "If you had a whole free day, how would you spend it?",
     "hint": "Pick the closest option, and add details if you like.",
     "choices": [("outdoors", "Outdoors or on the move"), ("explore", "Going somewhere new"),
                 ("create", "Making something with my hands"), ("screen", "Watching something or playing"),
                 ("build", "Working on an idea or a project"), ("read", "Sitting down with a book")]},
    {"key": "long_talk", "kind": "text",
     "text": "What could you talk about for hours and still enjoy it?",
     "hint": "For example matches, films, travel, coding: anything."},
    {"key": "last_activity", "kind": "text",
     "text": "What was the last activity you tried and enjoyed?",
     "hint": "Something you did, learned or visited recently."},
    {"key": "video", "kind": "choice_text",
     "text": "If a friend sent you one video, what would you want it to be about?",
     "hint": "Pick one, and write something else if it is not listed.",
     "choices": [("sports", "A match or sports"), ("music", "A song or music"), ("film", "A scene from a film or series"),
                 ("food", "A dish or a recipe"), ("travel", "A beautiful place to travel"), ("tech", "Technology"),
                 ("games", "A game"), ("art", "Drawing or art"), ("nature", "Nature"), ("business", "Business or a project"),
                 ("photos", "Great photos"), ("books", "A book or a novel")]},
    {"key": "ride_chat", "kind": "choice",
     "text": "During a long ride, would you rather chat, listen to something, or keep it quiet?",
     "hint": "This is an explicit choice, saved as your conversation preference.",
     "choices": [("talkative", "I like to chat"), ("depends", "It depends, maybe listen to something"),
                 ("quiet", "I prefer it quiet")]},
]
QUESTION_KEYS = [q["key"] for q in QUESTIONS]
CHAT_KEY = "ride_chat"


def _choice_label(question: dict, choice: str | None) -> str | None:
    return dict(question.get("choices", [])).get(choice)


def _clean_answers(form) -> list[dict]:
    answers = []
    for question in QUESTIONS:
        choice = (form.get(f"{question['key']}_choice") or "").strip() or None
        text = " ".join((form.get(f"{question['key']}_text") or "").split()) or None
        if choice is not None and choice not in dict(question.get("choices", [])):
            raise BusinessRuleError("Please choose one of the options.")
        if text is not None and len(text) > TEXT_MAX_LENGTH:
            raise BusinessRuleError(f"Each answer must be at most {TEXT_MAX_LENGTH} characters.")
        if question["kind"] == "choice":
            text = None
        answers.append({"question_key": question["key"], "choice": choice, "text": text,
                        "choice_label": _choice_label(question, choice)})
    if not any(a["choice"] or a["text"] for a in answers):
        raise BusinessRuleError("Answer at least one question, or skip the questionnaire.")
    return answers


def suggester():
    cfg = current_app.config
    return interest_ai.get_suggester(cfg["INTEREST_MODEL"], cfg["INTEREST_EMBEDDING_MODEL_NAME"])


def submit_answers(user: User, form) -> list[InterestSuggestion]:
    """Save the answers, set the explicit conversation choice, and store new suggestions (one transaction)."""
    answers = _clean_answers(form)
    model = suggester()
    threshold = current_app.config["INTEREST_SUGGEST_THRESHOLD"]
    found = model.suggest([a for a in answers if a["question_key"] != CHAT_KEY], threshold)
    try:
        db.session.execute(delete(OnboardingAnswer).where(OnboardingAnswer.user_id == user.id))
        for answer in answers:
            if answer["choice"] or answer["text"]:
                db.session.add(OnboardingAnswer(user_id=user.id, question_key=answer["question_key"],
                                                choice=answer["choice"], text=answer["text"]))
        chat = next(a["choice"] for a in answers if a["question_key"] == CHAT_KEY)
        if chat:
            user.conversation_preference = chat  # explicit choice, never inferred
        # Earlier undecided suggestions are replaced; accepted or removed ones are remembered and not re-suggested.
        db.session.execute(delete(InterestSuggestion).where(InterestSuggestion.user_id == user.id,
                                                            InterestSuggestion.status == "suggested"))
        decided = set(db.session.scalars(select(InterestSuggestion.interest_name)
                                         .where(InterestSuggestion.user_id == user.id)))
        own = {i.name for i in user.interests}
        created = []
        for s in found:
            if s.interest_name in decided or s.interest_name in own:
                continue
            row = InterestSuggestion(user_id=user.id, category=s.category, interest_name=s.interest_name,
                                     confidence=s.confidence, snippet=s.snippet or None, model=model.name)
            db.session.add(row)
            created.append(row)
        user.onboarding_status = "completed"
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return created


def skip(user: User) -> None:
    if user.onboarding_status is None:
        user.onboarding_status = "skipped"
        db.session.commit()


def needs_onboarding(user: User | None) -> bool:
    return user is not None and getattr(user, "onboarding_status", "x") is None


def pending_suggestions(user: User) -> list[InterestSuggestion]:
    return list(db.session.scalars(select(InterestSuggestion).where(
        InterestSuggestion.user_id == user.id, InterestSuggestion.status == "suggested")
        .order_by(InterestSuggestion.confidence.desc(), InterestSuggestion.id)))


def saved_answers(user: User) -> dict[str, OnboardingAnswer]:
    return {a.question_key: a for a in db.session.scalars(
        select(OnboardingAnswer).where(OnboardingAnswer.user_id == user.id))}


def _interest_named(name: str, custom: bool) -> Interest:
    existing = db.session.scalar(select(Interest).where(db.func.lower(Interest.name) == name.casefold()))
    if existing is not None:
        return existing
    interest = Interest(name=name, is_custom=custom)
    db.session.add(interest)
    db.session.flush()
    return interest


def clean_custom_name(value: str | None) -> str | None:
    name = " ".join((value or "").split())
    if not name:
        return None
    if len(name) > CUSTOM_NAME_MAX:
        raise BusinessRuleError(f"An interest name must be at most {CUSTOM_NAME_MAX} characters.")
    if not any(ch.isalpha() for ch in name):
        raise BusinessRuleError("An interest name needs letters.")
    return name


def review_suggestions(user: User, decisions: dict[int, str], edits: dict[int, str] | None = None,
                       custom_names=()) -> list[Interest]:
    """Apply the user's choices in one transaction.

    decisions: suggestion id -> "accept" or "remove". edits: suggestion id -> a corrected name (accepting it under
    that name). custom_names: interests the user adds themselves. Returns the interests added.
    """
    edits = edits or {}
    rows = {s.id: s for s in pending_suggestions(user)}
    added = []
    try:
        for sid, decision in decisions.items():
            row = rows.get(sid)
            if row is None:
                raise BusinessRuleError("That suggestion is no longer available.")
            if decision not in ("accept", "remove"):
                raise BusinessRuleError("Choose Keep or Remove for each suggestion.")
            row.decided_at = local_now()
            if decision == "remove":
                row.status = "removed"
                continue
            name = clean_custom_name(edits.get(sid)) or row.interest_name
            interest = _interest_named(name, custom=name != row.interest_name)
            row.status = "accepted"
            if interest not in user.interests:
                user.interests.append(interest)
                added.append(interest)
        names = [clean_custom_name(n) for n in custom_names]
        names = [n for n in names if n]
        if len(names) > CUSTOM_MAX:
            raise BusinessRuleError(f"Add at most {CUSTOM_MAX} interests at a time.")
        for name in names:
            interest = _interest_named(name, custom=True)
            if interest not in user.interests:
                user.interests.append(interest)
                added.append(interest)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return added


def confirm_field(user: User, field_of_study: str | None, visibility: str | None) -> User:
    """Optionally confirm the field of study and who may see it (the education visibility setting)."""
    field = " ".join((field_of_study or "").split()) or None
    if field is not None and len(field) > 150:
        raise BusinessRuleError("Field of study must be at most 150 characters.")
    if visibility not in EDUCATION_VISIBILITIES:
        raise BusinessRuleError("Choose who can see your field of study.")
    user.field_of_study = field
    user.education_visibility = visibility
    db.session.commit()
    return user
