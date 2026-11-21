"""All models, imported here so SQLAlchemy and Alembic see every table."""

from app.models.message import Message
from app.models.notification import Notification
from app.models.review import Review
from app.models.safety import REPORT_REASONS, REPORT_STATUSES, Block, Report
from app.models.ride import REQUEST_STATUSES, RIDE_MODES, RIDE_STATUSES, Ride, RideRequest
from app.models.user import CONVERSATION_PREFERENCES, EDUCATION_VISIBILITIES, Interest, User, user_interests

__all__ = [
    "REPORT_REASONS",
    "REPORT_STATUSES",
    "Block",
    "Report",
    "CONVERSATION_PREFERENCES",
    "EDUCATION_VISIBILITIES",
    "REQUEST_STATUSES",
    "RIDE_STATUSES",
    "Interest",
    "Message",
    "Notification",
    "Review",
    "Ride",
    "RideRequest",
    "User",
    "user_interests",
]
