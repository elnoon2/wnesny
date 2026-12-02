from datetime import datetime

from flask_login import UserMixin
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now

CONVERSATION_PREFERENCES = ("talkative", "quiet", "depends")
EDUCATION_VISIBILITIES = ("public", "matches", "private")
GENDERS = ("female", "male")  # self-declared; used only for the optional same-gender preference

user_interests = db.Table(
    "user_interests",
    db.Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    db.Column("interest_id", ForeignKey("interests.id", ondelete="CASCADE"), primary_key=True),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "conversation_preference IN ('talkative', 'quiet', 'depends')",
            name="conversation_preference_valid",
        ),
        CheckConstraint(
            "education_visibility IN ('public', 'matches', 'private')",
            name="education_visibility_valid",
        ),
        CheckConstraint("gender IS NULL OR gender IN ('female', 'male')", name="gender_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    bio: Mapped[str | None] = mapped_column(Text)
    conversation_preference: Mapped[str] = mapped_column(String(20), default="depends")

    # Optional education info, shown according to education_visibility.
    education_level: Mapped[str | None] = mapped_column(String(50))
    institution: Mapped[str | None] = mapped_column(String(150))
    field_of_study: Mapped[str | None] = mapped_column(String(150))
    academic_year: Mapped[int | None] = mapped_column(Integer)
    graduation_year: Mapped[int | None] = mapped_column(Integer)
    education_visibility: Mapped[str] = mapped_column(String(20), default="private")
    # Optional, for drivers. Shown ONLY to the passenger whose request is accepted (people_service.person_card).
    vehicle_model: Mapped[str | None] = mapped_column(String(60))
    vehicle_color: Mapped[str | None] = mapped_column(String(30))
    vehicle_plate: Mapped[str | None] = mapped_column(String(20))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # set at registration
    # Server-side admin flag (admin_service checks it; granted only with `flask make-admin`).
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Self-declared at registration (NULL for accounts made before it was asked). Never shown to other users.
    gender: Mapped[str | None] = mapped_column(String(10))
    # "Only ride with people of my gender": as a driver, only same-gender passengers; as a passenger, only
    # same-gender drivers (gender_service). Needs a gender. A preference, not a verified safety guarantee.
    same_gender_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Optional interest questionnaire: None = not answered yet, "skipped" or "completed".
    onboarding_status: Mapped[str | None] = mapped_column(String(20))

    interests: Mapped[list["Interest"]] = relationship(secondary=user_interests, back_populates="users")
    rides: Mapped[list["Ride"]] = relationship(back_populates="driver")
    ride_requests: Mapped[list["RideRequest"]] = relationship(back_populates="passenger")
    notifications: Mapped[list["Notification"]] = relationship(back_populates="user")

    def __repr__(self) -> str:
        return f"<User {self.id} {self.email}>"


class Interest(db.Model):
    __tablename__ = "interests"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    # A name a user added themselves (not in the predefined list).
    is_custom: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    users: Mapped[list[User]] = relationship(secondary=user_interests, back_populates="interests")

    def __repr__(self) -> str:
        return f"<Interest {self.name}>"
