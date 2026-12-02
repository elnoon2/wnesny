"""Light safety layer: blocking and reporting. See docs/development-guide.md, "Safety".

Blocking is SILENT: the blocked user is never notified, and everything they see uses generic wording.
Reports are stored for human review only: they never change ratings, never hide or ban anyone, and the
reported user is never notified.
"""

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import IntegrityError

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import REPORT_REASONS, Block, Report, Ride, RideRequest, User

GENERIC_REQUEST_MESSAGE = "You can't send a request for this ride."
DETAILS_MAX_LENGTH = 500
REPORT_REASON_LABELS = {
    "harassment": "Harassment",
    "unsafe_driving": "Unsafe driving",
    "no_show": "Did not show up",
    "inappropriate_messages": "Inappropriate messages",
    "fake_profile": "Fake profile",
    "other": "Other",
}
assert set(REPORT_REASON_LABELS) == set(REPORT_REASONS)


# ---- The one definition of "blocked between two users" -------------------------------------------


def blocked_between_clause(user_id, other_column):
    """SQL condition: a block exists in EITHER direction between user_id and the user in other_column.

    Used by search (with Ride.driver_id). is_blocked_between() is the same rule for one pair.
    """
    return exists().where(or_(
        and_(Block.blocker_id == user_id, Block.blocked_id == other_column),
        and_(Block.blocker_id == other_column, Block.blocked_id == user_id),
    ))


def is_blocked_between(user_a_id: int, user_b_id: int) -> bool:
    if user_a_id is None or user_b_id is None:
        return False
    return bool(db.session.scalar(select(blocked_between_clause(user_a_id, user_b_id))))


def has_blocked(blocker_id: int, blocked_id: int) -> bool:
    """Only the blocker's own view: did *I* block this person? (Never shown to the blocked user.)"""
    return db.session.scalar(
        select(Block.id).where(Block.blocker_id == blocker_id, Block.blocked_id == blocked_id)
    ) is not None


# ---- Blocking ------------------------------------------------------------------------------------


def _target(user_id) -> User:
    try:
        user = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        user = None
    if user is None:
        raise BusinessRuleError("User not found.")
    return user


def block_user(blocker: User, blocked_id: int) -> Block:
    """Block someone, in one transaction, and close pending requests between the two (no notifications)."""
    target = _target(blocked_id)
    if target.id == blocker.id:
        raise BusinessRuleError("You can't block yourself.")
    if has_blocked(blocker.id, target.id):
        raise BusinessRuleError(f"You have already blocked {target.name}.")

    try:
        block = Block(blocker_id=blocker.id, blocked_id=target.id)
        db.session.add(block)
        pending = db.session.scalars(
            select(RideRequest).join(Ride, RideRequest.ride_id == Ride.id).where(
                RideRequest.status == "pending",
                or_(and_(RideRequest.passenger_id == blocker.id, Ride.driver_id == target.id),
                    and_(RideRequest.passenger_id == target.id, Ride.driver_id == blocker.id)),
            )
        ).all()
        for request in pending:
            request.status = "cancelled"  # silent: no notification to anyone
        # Accepted requests stay as they are; their chat becomes inactive through chat_service.is_chat_active().
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise BusinessRuleError(f"You have already blocked {target.name}.") from None
    except Exception:
        db.session.rollback()
        raise
    return block


def unblock_user(blocker: User, blocked_id: int) -> None:
    target = _target(blocked_id)
    block = db.session.scalar(select(Block).where(Block.blocker_id == blocker.id, Block.blocked_id == target.id))
    if block is None:
        raise BusinessRuleError(f"{target.name} is not on your blocked list.")
    db.session.delete(block)
    db.session.commit()


def list_blocked(blocker: User) -> list[Block]:
    return list(db.session.scalars(
        select(Block).where(Block.blocker_id == blocker.id).order_by(Block.created_at.desc(), Block.id.desc())
    ))


# ---- Reporting -----------------------------------------------------------------------------------


def _interaction_clause(a_id: int, b_id: int):
    """A request of ANY status exists between the two, with one as the driver and the other as the passenger."""
    return or_(and_(RideRequest.passenger_id == a_id, Ride.driver_id == b_id),
               and_(RideRequest.passenger_id == b_id, Ride.driver_id == a_id))


def shared_rides(a_id: int, b_id: int) -> list[Ride]:
    return list(db.session.scalars(
        select(Ride).join(RideRequest, RideRequest.ride_id == Ride.id)
        .where(_interaction_clause(a_id, b_id)).distinct().order_by(Ride.departure_time.desc())
    ))


def has_interacted(a_id: int, b_id: int) -> bool:
    return bool(db.session.scalar(select(
        exists().where(RideRequest.ride_id == Ride.id, _interaction_clause(a_id, b_id))
    )))


def _check_can_report(reporter: User, target: User) -> None:
    if target.id == reporter.id:
        raise BusinessRuleError("You can't report yourself.")
    if not has_interacted(reporter.id, target.id):
        raise BusinessRuleError("You can only report someone you have shared a ride request with.")
    duplicate = db.session.scalar(select(Report.id).where(
        Report.reporter_id == reporter.id, Report.reported_id == target.id, Report.status == "open"))
    if duplicate is not None:
        raise BusinessRuleError("You have already reported this person. Our team will review your report.")


def report_not_allowed_reason(reporter: User | None, target: User) -> str | None:
    """Why reporter may not report target right now, or None if they may. Same check as report_user."""
    if reporter is None or getattr(reporter, "id", None) is None:
        return "Please log in."
    try:
        _check_can_report(reporter, target)
    except BusinessRuleError as error:
        return error.message
    return None


def can_report(reporter: User | None, target: User) -> bool:
    """For showing the Report button."""
    return report_not_allowed_reason(reporter, target) is None


def report_user(reporter: User, reported_id: int, reason: str, details: str | None = None,
                ride_id: int | None = None) -> Report:
    """Store a report for human review. Nothing else happens: no rating change, no hiding, no notification."""
    target = _target(reported_id)
    _check_can_report(reporter, target)
    reason = (reason or "").strip()
    if reason not in REPORT_REASONS:
        raise BusinessRuleError("Please choose a reason for the report.")
    details = (details or "").strip()
    if len(details) > DETAILS_MAX_LENGTH:
        raise BusinessRuleError(f"Details must be at most {DETAILS_MAX_LENGTH} characters.")

    ride = None
    if ride_id not in (None, ""):
        try:
            ride = db.session.get(Ride, int(ride_id))
        except (TypeError, ValueError):
            ride = None
        if ride is None or ride.id not in {r.id for r in shared_rides(reporter.id, target.id)}:
            raise BusinessRuleError("Please choose one of the rides you shared, or leave it empty.")

    report = Report(reporter_id=reporter.id, reported_id=target.id, ride_id=ride.id if ride else None,
                    reason=reason, details=details or None)
    db.session.add(report)
    db.session.commit()
    return report
