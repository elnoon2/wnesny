"""The optional interest questionnaire: answers and the suggestions made from them.

Suggestions are never used for matching. Only interests the user accepts are added to user_interests, which is what
matching reads ("confirmed interests").
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db
from app.models.base import local_now

SUGGESTION_STATUSES = ("suggested", "accepted", "removed")


class OnboardingAnswer(db.Model):
    __tablename__ = "onboarding_answers"
    __table_args__ = (UniqueConstraint("user_id", "question_key", name="uq_onboarding_answers_user_question"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    question_key: Mapped[str] = mapped_column(String(40))
    choice: Mapped[str | None] = mapped_column(String(40))
    text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)


class InterestSuggestion(db.Model):
    __tablename__ = "interest_suggestions"
    __table_args__ = (
        CheckConstraint("status IN ('suggested', 'accepted', 'removed')", name="status_valid"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        UniqueConstraint("user_id", "interest_name", name="uq_interest_suggestions_user_interest"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    interest_name: Mapped[str] = mapped_column(String(80))
    confidence: Mapped[float] = mapped_column(Float)
    snippet: Mapped[str | None] = mapped_column(String(200))      # a short quote from the user's own answer
    model: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default="suggested")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
