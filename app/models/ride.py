from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now

RIDE_STATUSES = ("open", "completed", "cancelled")
RIDE_MODES = ("scheduled", "instant")  # instant = a driver who is online now ("Ride now")
REQUEST_STATUSES = ("pending", "accepted", "rejected", "cancelled")


class Ride(db.Model):
    __tablename__ = "rides"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'completed', 'cancelled')", name="status_valid"),
        CheckConstraint("mode IN ('scheduled', 'instant')", name="mode_valid"),
        Index("ix_rides_status_departure_time", "status", "departure_time"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    driver_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    origin: Mapped[str] = mapped_column(String(255))
    destination: Mapped[str] = mapped_column(String(255))
    origin_lat: Mapped[float | None] = mapped_column(Float)
    origin_lng: Mapped[float | None] = mapped_column(Float)
    destination_lat: Mapped[float | None] = mapped_column(Float)
    destination_lng: Mapped[float | None] = mapped_column(Float)
    # Driver's route from the routing service: JSON list of [lat, lng] pairs. Public.
    route_geometry: Mapped[str | None] = mapped_column(Text)
    distance_m: Mapped[int | None] = mapped_column(Integer)
    duration_s: Mapped[int | None] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(20), default="scheduled", server_default="scheduled")
    # Instant rides only: the driver's live position (shown only to the accepted passenger).
    current_lat: Mapped[float | None] = mapped_column(Float)
    current_lng: Mapped[float | None] = mapped_column(Float)
    location_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    driver: Mapped["User"] = relationship(back_populates="rides")
    requests: Mapped[list["RideRequest"]] = relationship(back_populates="ride")
    reviews: Mapped[list["Review"]] = relationship(back_populates="ride")

    def __repr__(self) -> str:
        return f"<Ride {self.id} {self.status}>"


class RideRequest(db.Model):
    __tablename__ = "ride_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'cancelled')", name="status_valid"
        ),
        # A passenger can request a given ride only once.
        UniqueConstraint("ride_id", "passenger_id", name="uq_ride_requests_ride_passenger"),
        # At most one accepted request per ride (partial unique index, SQLite and PostgreSQL).
        Index(
            "uq_ride_requests_one_accepted_per_ride",
            "ride_id",
            unique=True,
            sqlite_where=text("status = 'accepted'"),
            postgresql_where=text("status = 'accepted'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ride_id: Mapped[int] = mapped_column(ForeignKey("rides.id"))
    passenger_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    # Passenger's optional meeting points. PRIVATE: only the ride's driver and this passenger may see them.
    pickup_text: Mapped[str | None] = mapped_column(String(255))
    pickup_lat: Mapped[float | None] = mapped_column(Float)
    pickup_lng: Mapped[float | None] = mapped_column(Float)
    dropoff_text: Mapped[str | None] = mapped_column(String(255))
    dropoff_lat: Mapped[float | None] = mapped_column(Float)
    dropoff_lng: Mapped[float | None] = mapped_column(Float)
    # "Ride now" offers: an instant request expires quickly if the driver does not answer.
    is_instant: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    offer_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    ride: Mapped[Ride] = relationship(back_populates="requests")
    passenger: Mapped["User"] = relationship(back_populates="ride_requests")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="ride_request", order_by="Message.created_at"
    )

    def __repr__(self) -> str:
        return f"<RideRequest {self.id} ride={self.ride_id} {self.status}>"
