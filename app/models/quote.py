"""Pre-booking fare quotes, computed on the server from the route and saved with an expiry (fare_service)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now

QUOTE_MODES = ("shared", "instant")
QUOTE_STATUSES = ("active", "confirmed")


class FareQuote(db.Model):
    __tablename__ = "fare_quotes"
    __table_args__ = (
        CheckConstraint("total_piasters > 0", name="total_positive"),
        CheckConstraint("ride_mode IN ('shared', 'instant')", name="mode_valid"),
        CheckConstraint("status IN ('active', 'confirmed')", name="status_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    ride_id: Mapped[int | None] = mapped_column(ForeignKey("rides.id"), index=True)
    ride_mode: Mapped[str] = mapped_column(String(20))
    # Private, like a request's points: only the quote's owner (and the driver once a request uses it) sees them.
    pickup_text: Mapped[str | None] = mapped_column(String(255))
    pickup_lat: Mapped[float] = mapped_column(Float)
    pickup_lng: Mapped[float] = mapped_column(Float)
    dropoff_text: Mapped[str | None] = mapped_column(String(255))
    dropoff_lat: Mapped[float] = mapped_column(Float)
    dropoff_lng: Mapped[float] = mapped_column(Float)
    distance_m: Mapped[int] = mapped_column(Integer)
    duration_s: Mapped[int] = mapped_column(Integer)
    route_geometry: Mapped[str | None] = mapped_column(Text)        # the street route (OSRM), JSON [[lat, lng], ...]
    breakdown_json: Mapped[str] = mapped_column(Text)
    total_piasters: Mapped[int] = mapped_column(Integer)
    pricing_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship()
    ride: Mapped["Ride | None"] = relationship()
