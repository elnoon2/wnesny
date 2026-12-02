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
# Trip stages after a passenger is accepted (trip_service): en route to the pickup, arrived, started with the
# passenger's one-time PIN, completed. None = accepted and not on the way yet (or no passenger).
TRIP_STAGES = ("en_route", "arrived", "started", "completed")
DETOUR_STATUSES = ("ok", "unverified")

# A driver's optional preferred interests for one ride (used by compatibility, never as a filter).
ride_preferred_interests = db.Table(
    "ride_preferred_interests",
    db.Column("ride_id", ForeignKey("rides.id", ondelete="CASCADE"), primary_key=True),
    db.Column("interest_id", ForeignKey("interests.id", ondelete="CASCADE"), primary_key=True),
)


class Ride(db.Model):
    __tablename__ = "rides"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'completed', 'cancelled')", name="status_valid"),
        CheckConstraint("mode IN ('scheduled', 'instant')", name="mode_valid"),
        CheckConstraint("trip_stage IS NULL OR trip_stage IN ('en_route', 'arrived', 'started', 'completed')",
                        name="trip_stage_valid"),
        CheckConstraint("conversation_style IS NULL OR conversation_style IN ('talkative', 'quiet', 'depends')",
                        name="conversation_style_valid"),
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
    # Direction of travel in degrees (0 = north, clockwise): from a reliable GPS heading or from recent movement;
    # kept when the car stands still (tracking_service.next_heading).
    current_heading: Mapped[float | None] = mapped_column(Float)
    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Optional driver preferences for this ride (compatibility only).
    conversation_style: Mapped[str | None] = mapped_column(String(20))
    preferred_field: Mapped[str | None] = mapped_column(String(150))
    # Trip progress after acceptance (trip_service holds every transition rule).
    trip_stage: Mapped[str | None] = mapped_column(String(20))
    en_route_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    driver: Mapped["User"] = relationship(back_populates="rides")
    preferred_interests: Mapped[list["Interest"]] = relationship(secondary=ride_preferred_interests)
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
        # A passenger has at most one pending "Ride now" offer at a time, so two simultaneous dispatches can never
        # offer the trip to two drivers (instant_service.advance_dispatch).
        Index(
            "uq_ride_requests_one_pending_instant",
            "passenger_id",
            unique=True,
            sqlite_where=text("is_instant = 1 AND status = 'pending'"),
            postgresql_where=text("is_instant AND status = 'pending'"),
        ),
        CheckConstraint("confirmed_amount_piasters IS NULL OR confirmed_amount_piasters > 0",
                        name="confirmed_amount_positive"),
        CheckConstraint("detour_status IS NULL OR detour_status IN ('ok', 'unverified')", name="detour_status_valid"),
        CheckConstraint("pin_attempts >= 0", name="pin_attempts_valid"),
        CheckConstraint("price_status IS NULL OR price_status IN ('quoted', 'unpriced')", name="price_status_valid"),
        CheckConstraint("eta_status IS NULL OR eta_status IN ('ok', 'unavailable')", name="eta_status_valid"),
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
    # Pre-booking quote: the confirmed amount (integer piasters) is what the demo payment charges.
    quote_id: Mapped[int | None] = mapped_column(ForeignKey("fare_quotes.id"), unique=True)
    confirmed_amount_piasters: Mapped[int | None] = mapped_column(Integer)
    # How the price was agreed BEFORE anyone committed: "quoted" (both saw confirmed_amount_piasters), "unpriced" (no
    # price could be calculated; the passenger chose to send anyway and the amount is agreed in the chat), or NULL
    # for requests created before prices were confirmed in advance (they keep the older suggested contribution).
    price_status: Mapped[str | None] = mapped_column(String(20))
    # Driver detour for this passenger (origin -> pickup -> drop-off -> destination minus origin -> destination).
    detour_s: Mapped[int | None] = mapped_column(Integer)
    detour_status: Mapped[str | None] = mapped_column(String(20))
    # One-time pickup PIN: shown only to the passenger, checked by trip_service with limited attempts, then cleared.
    pickup_pin: Mapped[str | None] = mapped_column(String(8))
    pin_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pin_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Live pickup ETA (tracking_service): the last road route from the driver's position to this pickup, refreshed
    # at a bounded interval. Only for the accepted request; never shown to anyone but its passenger (and driver).
    eta_distance_m: Mapped[int | None] = mapped_column(Integer)
    eta_duration_s: Mapped[int | None] = mapped_column(Integer)
    eta_route_geometry: Mapped[str | None] = mapped_column(Text)
    eta_from_lat: Mapped[float | None] = mapped_column(Float)
    eta_from_lng: Mapped[float | None] = mapped_column(Float)
    eta_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    eta_status: Mapped[str | None] = mapped_column(String(20))

    ride: Mapped[Ride] = relationship(back_populates="requests")
    passenger: Mapped["User"] = relationship(back_populates="ride_requests")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="ride_request", order_by="Message.created_at"
    )

    def __repr__(self) -> str:
        return f"<RideRequest {self.id} ride={self.ride_id} {self.status}>"
