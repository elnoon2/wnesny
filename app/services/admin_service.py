"""Admin review of user reports. Every check is on the server: only users with User.is_admin may list or resolve.

A resolution records who handled the report, when, the new status (reviewed or closed) and an optional note. It never
changes ratings, never hides or bans anyone, and the reported user is never notified (docs/development-guide.md, "Safety"). The
reporter gets a short neutral notification that their report was reviewed.
"""

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Report, User
from app.models.base import local_now
from app.services import notification_service
from app.services.safety_service import REPORT_REASON_LABELS

NOTE_MAX_LENGTH = 500
RESOLUTION_STATUSES = {"reviewed": "Reviewed", "closed": "Closed"}
STATUS_FILTERS = ("open", "reviewed", "closed", "all")


class AdminOnly(BusinessRuleError):
    """The user is not an admin. Routes answer 403."""

    def __init__(self):
        super().__init__("Only administrators can open this page.")


def require_admin(user: User | None) -> None:
    if user is None or not getattr(user, "is_authenticated", True) or not getattr(user, "is_admin", False):
        raise AdminOnly()


def list_reports(admin: User, status: str = "open") -> list[Report]:
    require_admin(admin)
    query = select(Report).options(joinedload(Report.reporter), joinedload(Report.reported),
                                   joinedload(Report.ride), joinedload(Report.resolved_by))
    if status != "all":
        if status not in STATUS_FILTERS:
            raise BusinessRuleError("Choose open, reviewed, closed or all.")
        query = query.where(Report.status == status)
    return list(db.session.scalars(query.order_by(Report.created_at.desc(), Report.id.desc())).unique())


def counts(admin: User) -> dict[str, int]:
    require_admin(admin)
    rows = db.session.execute(select(Report.status, db.func.count()).group_by(Report.status)).all()
    out = {status: 0 for status in ("open", "reviewed", "closed")}
    out.update({status: count for status, count in rows})
    return out


def resolve_report(admin: User, report_id: int, status: str, note: str | None = None) -> Report:
    require_admin(admin)
    report = db.session.get(Report, report_id)
    if report is None:
        raise BusinessRuleError("Report not found.")
    if status not in RESOLUTION_STATUSES:
        raise BusinessRuleError("Choose Reviewed or Closed.")
    if report.status == "closed":
        raise BusinessRuleError("This report is already closed.")
    note = (note or "").strip()
    if len(note) > NOTE_MAX_LENGTH:
        raise BusinessRuleError(f"The note must be at most {NOTE_MAX_LENGTH} characters.")
    report.status = status
    report.resolution_note = note or None
    report.resolved_by_id = admin.id
    report.resolved_at = local_now()
    notification_service.create_notification(
        report.reporter_id, "report_reviewed",
        "Thank you. Our team has looked at your report.", link=None)
    db.session.commit()
    return report


def set_admin(email: str, value: bool = True) -> User:
    """CLI only (`flask make-admin`): there is no web form that grants admin rights."""
    from app.services.auth_service import normalize_email
    user = db.session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        raise BusinessRuleError("No account with that email.")
    user.is_admin = bool(value)
    db.session.commit()
    return user


REASON_LABELS = REPORT_REASON_LABELS
