"""Edit your own profile and interests."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest
from app.services import profile_service
from app.services.gender_service import GENDER_LABELS
from app.services.validation import (
    CONVERSATION_PREFERENCE_LABELS,
    EDUCATION_LEVEL_LABELS,
    EDUCATION_VISIBILITY_LABELS,
)

bp = Blueprint("profile", __name__)

PROFILE_FIELDS = (
    "name", "bio", "conversation_preference", "education_level", "institution",
    "field_of_study", "academic_year", "graduation_year", "education_visibility",
    "vehicle_model", "vehicle_color", "vehicle_plate", "gender", "same_gender_only",
)


def _render_form(values: dict, selected_interest_ids: set[str], status: int = 200):
    return render_template(
        "profile/edit.html",
        values=values,
        selected_interest_ids=selected_interest_ids,
        interests=db.session.scalars(select(Interest).order_by(Interest.name)).all(),
        preferences=CONVERSATION_PREFERENCE_LABELS,
        education_levels=EDUCATION_LEVEL_LABELS,
        visibilities=EDUCATION_VISIBILITY_LABELS,
        genders=GENDER_LABELS,
    ), status


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def edit():
    if request.method == "POST":
        interest_ids = request.form.getlist("interest_ids")
        try:
            profile_service.update_profile(current_user, request.form, interest_ids)
        except BusinessRuleError as error:
            flash(error.message, "error")
            return _render_form(request.form.to_dict(), set(interest_ids), status=400)
        flash("Your profile has been saved.", "success")
        return redirect(url_for("rides.browse"))   # saved: go straight to finding a ride

    values = {field: getattr(current_user, field) for field in PROFILE_FIELDS}
    values["same_gender_only"] = "yes" if current_user.same_gender_only else ""
    return _render_form(values, {str(i.id) for i in current_user.interests})
