from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now

REPORT_REASONS = ("harassment", "unsafe_driving", "no_show", "inappropriate_messages", "fake_profile", "other")
REPORT_STATUSES = ("open", "reviewed", "closed")


class Block(db.Model):
    """blocker no longer wants contact with blocked. Silent: the blocked user is never told."""

    __tablename__ = "blocks"
    __table_args__ = (
        UniqueConstraint("blocker_id", "blocked_id", name="uq_blocks_blocker_blocked"),
        CheckConstraint("blocker_id <> blocked_id", name="not_self_block"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    blocker_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    blocked_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)

    blocker: Mapped["User"] = relationship(foreign_keys=[blocker_id])
    blocked: Mapped["User"] = relationship(foreign_keys=[blocked_id])


class Report(db.Model):
    """Stored for human review only: never changes ratings, never hides or bans anyone, never notifies."""

    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("reporter_id <> reported_id", name="not_self_report"),
        CheckConstraint(
            "reason IN ('harassment', 'unsafe_driving', 'no_show', 'inappropriate_messages', 'fake_profile', 'other')",
            name="reason_valid",
        ),
        CheckConstraint("status IN ('open', 'reviewed', 'closed')", name="status_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    reported_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    ride_id: Mapped[int | None] = mapped_column(ForeignKey("rides.id"))
    reason: Mapped[str] = mapped_column(String(40))
    details: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    # Admin review (admin_service): who handled it, when, and a note. Never shown to the reported user.
    resolved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(String(500))

    reporter: Mapped["User"] = relationship(foreign_keys=[reporter_id])
    reported: Mapped["User"] = relationship(foreign_keys=[reported_id])
    ride: Mapped["Ride | None"] = relationship()
    resolved_by: Mapped["User | None"] = relationship(foreign_keys=[resolved_by_id])
