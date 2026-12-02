"""All models, imported here so SQLAlchemy and Alembic see every table."""

from app.models.message import Message
from app.models.onboarding import SUGGESTION_STATUSES, InterestSuggestion, OnboardingAnswer
from app.models.quote import QUOTE_MODES, FareQuote
from app.models.zone import Zone, ZoneRoute
from app.models.notification import Notification
from app.models.payment import PAYMENT_METHODS, PAYMENT_STATUSES, Payment
from app.models.review import Review
from app.models.safety import REPORT_REASONS, REPORT_STATUSES, Block, Report
from app.models.ride import REQUEST_STATUSES, RIDE_MODES, RIDE_STATUSES, TRIP_STAGES, Ride, RideRequest
from app.models.user import CONVERSATION_PREFERENCES, EDUCATION_VISIBILITIES, GENDERS, Interest, User, user_interests

__all__ = [
    "FareQuote",
    "InterestSuggestion",
    "OnboardingAnswer",
    "QUOTE_MODES",
    "SUGGESTION_STATUSES",
    "TRIP_STAGES",
    "Zone",
    "ZoneRoute",
    "REPORT_REASONS",
    "REPORT_STATUSES",
    "Block",
    "Report",
    "CONVERSATION_PREFERENCES",
    "EDUCATION_VISIBILITIES",
    "GENDERS",
    "REQUEST_STATUSES",
    "RIDE_STATUSES",
    "Interest",
    "Message",
    "Notification",
    "PAYMENT_METHODS",
    "PAYMENT_STATUSES",
    "Payment",
    "Review",
    "Ride",
    "RideRequest",
    "User",
    "user_interests",
]
