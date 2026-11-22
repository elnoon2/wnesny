"""Creating, listing and reading notifications.

create_notification() only adds to the session: the calling service commits, so a notification is saved
in the same transaction as the change that caused it.
"""

from sqlalchemy import func, select, update

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, User

LIST_LIMIT = 100


def create_notification(user_id: int, type: str, text: str, link: str | None = None) -> Notification:
    notification = Notification(user_id=user_id, type=type, text=text, link=link)
    db.session.add(notification)
    return notification


def has_unread(user_id: int, type: str, link: str | None) -> bool:
    return db.session.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.user_id == user_id, Notification.type == type,
            Notification.link == link, Notification.is_read.is_(False),
        )
    ) > 0


def list_notifications(user: User) -> list[Notification]:
    """Newest first (most recent 100)."""
    query = (select(Notification).where(Notification.user_id == user.id)
             .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(LIST_LIMIT))
    return list(db.session.scalars(query))


def count_unread(user: User) -> int:
    return db.session.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.user_id == user.id, Notification.is_read.is_(False)
        )
    )


def _get_own_notification(notification_id: int, acting_user: User) -> Notification:
    notification = db.session.get(Notification, notification_id)
    # Same message for "missing" and "someone else's", so ids of other users' notifications are not revealed.
    if notification is None or notification.user_id != acting_user.id:
        raise BusinessRuleError("Notification not found.")
    return notification


def mark_read(notification_id: int, acting_user: User) -> Notification:
    notification = _get_own_notification(notification_id, acting_user)
    notification.is_read = True
    db.session.commit()
    return notification


def mark_all_read(user: User) -> int:
    result = db.session.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    db.session.commit()
    return result.rowcount


def open_notification(notification_id: int, acting_user: User) -> str | None:
    """Mark the notification read and return its link (the route decides whether it is safe to follow)."""
    return mark_read(notification_id, acting_user).link


def unread_links(user: User, type: str) -> set[str]:
    """The links of the user's OWN unread notifications of this type, in ONE query (the chats list uses it)."""
    return set(db.session.scalars(
        select(Notification.link).where(
            Notification.user_id == user.id, Notification.type == type,
            Notification.is_read.is_(False), Notification.link.is_not(None),
        )
    ))


def mark_read_for_link(user: User, type: str, link: str) -> int:
    """Mark the user's OWN unread notifications of this type whose link is exactly `link` as read, and commit.

    Opening a chat page uses it for "new_message", so the unread label and the bell stay honest."""
    result = db.session.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.type == type,
               Notification.link == link, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    db.session.commit()
    return result.rowcount
