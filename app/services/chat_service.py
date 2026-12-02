"""Chat between a driver and their accepted passenger.

A conversation is the accepted RideRequest itself (no separate table). See docs/development-guide.md, "Chat".
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.orm import contains_eager, selectinload

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Message, Ride, RideRequest, User
from app.services import links, notification_service, safety_service

MESSAGE_MAX_LENGTH = 1000
PREVIEW_LENGTH = 80


class ChatNotFound(BusinessRuleError):
    """The chat does not exist or the user is not a participant. Routes turn this into a 404."""

    def __init__(self):
        super().__init__("Chat not found.")


def _is_participant(request: RideRequest, user: User | None) -> bool:
    user_id = getattr(user, "id", None)
    return user_id is not None and user_id in (request.passenger_id, request.ride.driver_id)


def _has_messages(request: RideRequest) -> bool:
    return bool(db.session.scalar(select(exists().where(Message.ride_request_id == request.id))))


def chat_exists(request: RideRequest) -> bool:
    """A conversation exists once the request is accepted, and stays readable afterwards if it has messages.

    There is no accepted_at column, so "was accepted once" is approximated by "has messages".
    """
    return request.status == "accepted" or _has_messages(request)


def is_chat_active(request: RideRequest) -> bool:
    """New messages are allowed only while the request is accepted, its ride is still open, and neither person
    has blocked the other (history stays readable; the page just says the conversation is closed)."""
    return _is_active(request, safety_service.is_blocked_between(request.passenger_id, request.ride.driver_id))


def _is_active(request: RideRequest, blocked: bool) -> bool:
    return request.status == "accepted" and request.ride.status == "open" and not blocked


def other_participant(request: RideRequest, user: User) -> User:
    return request.ride.driver if user.id == request.passenger_id else request.passenger


def get_chat(request_id: int, acting_user: User) -> RideRequest:
    request = db.session.get(RideRequest, request_id)
    if request is None or not _is_participant(request, acting_user) or not chat_exists(request):
        raise ChatNotFound()
    return request


def send_message(request_id: int, acting_user: User, body: str) -> Message:
    request = get_chat(request_id, acting_user)
    if not is_chat_active(request):
        raise BusinessRuleError("This conversation is closed.")
    body = (body or "").strip()
    if not body:
        raise BusinessRuleError("Message cannot be empty.")
    if len(body) > MESSAGE_MAX_LENGTH:
        raise BusinessRuleError(f"Message must be at most {MESSAGE_MAX_LENGTH} characters.")

    recipient = other_participant(request, acting_user)
    link = links.chat(request.id)
    try:
        message = Message(ride_request_id=request.id, sender_id=acting_user.id, body=body)
        db.session.add(message)
        # One unread "new message" notification per chat is enough; don't pile up one per message.
        if not notification_service.has_unread(recipient.id, "new_message", link):
            notification_service.create_notification(
                recipient.id, "new_message", f"New message from {acting_user.name}.", link=link
            )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return message


def list_messages(request_id: int, acting_user: User, after_id: int | None = None) -> list[Message]:
    request = get_chat(request_id, acting_user)
    query = select(Message).where(Message.ride_request_id == request.id)
    if after_id is not None:
        query = query.where(Message.id > after_id)
    return list(db.session.scalars(query.order_by(Message.id.asc())))


@dataclass
class ChatSummary:
    request: RideRequest
    other_person: User
    route: str
    last_message: Message | None
    last_activity: datetime
    is_active: bool

    @property
    def preview(self) -> str:
        if self.last_message is None:
            return "No messages yet."
        body = " ".join(self.last_message.body.split())
        return body if len(body) <= PREVIEW_LENGTH else body[: PREVIEW_LENGTH - 1] + "…"


def list_my_chats(user: User) -> list[ChatSummary]:
    """Every conversation the user takes part in (as driver or passenger), newest activity first."""
    last = (
        select(Message.ride_request_id.label("request_id"), func.max(Message.id).label("last_id"))
        .group_by(Message.ride_request_id)
        .subquery()
    )
    other_id = case((RideRequest.passenger_id == user.id, Ride.driver_id), else_=RideRequest.passenger_id)
    rows = db.session.execute(
        # The block flag uses the one definition (blocked_between_clause), so is_active needs no query per row.
        select(RideRequest, last.c.last_id, safety_service.blocked_between_clause(user.id, other_id).label("blocked"))
        .join(Ride, RideRequest.ride_id == Ride.id)
        .outerjoin(last, last.c.request_id == RideRequest.id)
        .where(
            or_(RideRequest.passenger_id == user.id, Ride.driver_id == user.id),
            or_(RideRequest.status == "accepted", last.c.last_id.is_not(None)),
        )
        .options(contains_eager(RideRequest.ride).selectinload(Ride.driver), selectinload(RideRequest.passenger))
    ).all()

    last_messages = {
        m.id: m for m in db.session.scalars(select(Message).where(Message.id.in_([r.last_id for r in rows if r.last_id])))
    }
    chats = []
    for request, last_id, blocked in rows:
        message = last_messages.get(last_id)
        ride = request.ride
        chats.append(ChatSummary(
            request=request,
            other_person=other_participant(request, user),
            route=f"{ride.origin} → {ride.destination}",
            last_message=message,
            last_activity=message.created_at if message else request.created_at,
            is_active=_is_active(request, bool(blocked)),
        ))
    chats.sort(key=lambda c: (c.last_activity, c.request.id), reverse=True)
    return chats
