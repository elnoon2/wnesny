"""Public profiles."""

from flask import Blueprint, abort, render_template
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import profile_service, review_service, safety_service
from app.services.validation import CONVERSATION_PREFERENCE_LABELS, EDUCATION_LEVEL_LABELS

bp = Blueprint("users", __name__, url_prefix="/users")


@bp.route("/<int:user_id>")
@login_required
def profile(user_id: int):
    try:
        person = profile_service.get_user(user_id)
    except BusinessRuleError:
        abort(404)
    return render_template(
        "users/profile.html",
        person=person,
        is_me=person.id == current_user.id,
        can_report=safety_service.can_report(current_user, person),
        i_blocked=safety_service.has_blocked(current_user.id, person.id),  # only the blocker ever sees this
        show_education=profile_service.can_view_education(person, current_user),
        rating=review_service.get_rating_summary(person),
        reviews=review_service.list_reviews_received(person),
        preferences=CONVERSATION_PREFERENCE_LABELS,
        education_levels=EDUCATION_LEVEL_LABELS,
    )
