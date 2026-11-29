"""Cairo and Giza zones and the stored road routes between them (the zone graph). Loaded by `flask load-zones`."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now


class Zone(db.Model):
    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True)
    name_en: Mapped[str] = mapped_column(String(80))
    name_ar: Mapped[str] = mapped_column(String(80))
    governorate: Mapped[str] = mapped_column(String(20))
    point_name: Mapped[str] = mapped_column(String(120))   # the public point that represents the zone
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(255))


class ZoneRoute(db.Model):
    """A directed road route between two zones' points. is_graph_edge marks the edges of the zone graph (each zone
    connects to its nearest neighbours by road); every other row is a direct connection kept for comparison."""

    __tablename__ = "zone_routes"
    __table_args__ = (
        UniqueConstraint("from_zone_id", "to_zone_id", name="uq_zone_routes_from_to"),
        CheckConstraint("from_zone_id <> to_zone_id", name="not_self_route"),
        CheckConstraint("distance_m > 0 AND duration_s > 0", name="positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"), index=True)
    to_zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"))
    distance_m: Mapped[int] = mapped_column(Integer)
    duration_s: Mapped[int] = mapped_column(Integer)
    is_graph_edge: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    verified: Mapped[bool] = mapped_column(Boolean, default=True)  # False = an unverified fixture (tests only)
    source: Mapped[str] = mapped_column(String(255))
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)

    from_zone: Mapped[Zone] = relationship(foreign_keys=[from_zone_id])
    to_zone: Mapped[Zone] = relationship(foreign_keys=[to_zone_id])
