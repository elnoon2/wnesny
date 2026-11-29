"""Simulated payments (a course project: no real money, no provider). See docs/development-guide.md, "Payments (simulated)".

Money is ALWAYS integer piasters (1 EGP = 100 piasters), never a float. Card details are NEVER stored: only the
method and a masked label such as "Demo card".
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now

PAYMENT_METHODS = ("cash", "demo_card", "demo_wallet")
PAYMENT_STATUSES = ("pending", "paid", "failed", "refunded")


class Payment(db.Model):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_piasters > 0", name="amount_positive"),
        CheckConstraint("method IN ('cash', 'demo_card', 'demo_wallet')", name="method_valid"),
        CheckConstraint("status IN ('pending', 'paid', 'failed', 'refunded')", name="status_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("ride_requests.id"), unique=True)  # one payment per request
    payer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    payee_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    amount_piasters: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="EGP")
    method: Mapped[str] = mapped_column(String(20))
    method_label: Mapped[str] = mapped_column(String(40))   # e.g. "Demo card": never any part of a card number
    status: Mapped[str] = mapped_column(String(20), default="pending")
    failure_reason: Mapped[str | None] = mapped_column(String(120))
    reference: Mapped[str] = mapped_column(String(20), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    request: Mapped["RideRequest"] = relationship()
    payer: Mapped["User"] = relationship(foreign_keys=[payer_id])
    payee: Mapped["User"] = relationship(foreign_keys=[payee_id])

    def __repr__(self) -> str:
        return f"<Payment {self.reference} {self.status}>"
