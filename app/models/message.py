from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import local_now


class Message(db.Model):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_ride_request_created", "ride_request_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ride_request_id: Mapped[int] = mapped_column(ForeignKey("ride_requests.id"))
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=local_now)

    ride_request: Mapped["RideRequest"] = relationship(back_populates="messages")
    sender: Mapped["User"] = relationship()

    def __repr__(self) -> str:
        return f"<Message {self.id} request={self.ride_request_id}>"
