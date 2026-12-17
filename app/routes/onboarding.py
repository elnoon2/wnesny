"""The optional interest questionnaire (answers in English, Egyptian Arabic or Franco) and the review of its suggestions."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import onboarding_service
from app.services.validation import EDUCATION_VISIBILITY_LABELS

bp = Blueprint("onboarding", __name__)


@bp.route("/welcome/interests", methods=["GET", "POST"])
@login_required
def questionnaire():
    if request.method == "POST":
        try:
            created = onboarding_service.submit_answers(current_user, request.form)
        except BusinessRuleError as error:
            flash(error.message, "error")
            return render_template("onboarding/questions.html", questions=onboarding_service.QUESTIONS,
                                   form=request.form, saved={}), 400
        if not created:
            flash("We didn't find clear interests in your answers. Add your own below.", "info")
        return redirect(url_for("onboarding.review"))
    saved = onboarding_service.saved_answers(current_user)
    return render_template("onboarding/questions.html", questions=onboarding_service.QUESTIONS, form={}, saved=saved)


@bp.route("/welcome/skip", methods=["POST"])
@login_required
def skip():
    onboarding_service.skip(current_user)
    flash("No problem. You can answer the questions any time from your profile.", "info")
    return redirect(url_for("rides.browse"))


@bp.route("/profile/interests/suggestions", methods=["GET", "POST"])
@login_required
def review():
    if request.method == "POST":
        decisions, edits = {}, {}
        for key, value in request.form.items():
            if key.startswith("decision_"):
                try:
                    decisions[int(key.split("_", 1)[1])] = value
                except ValueError:
                    continue
            elif key.startswith("edit_") and value.strip():
                try:
                    edits[int(key.split("_", 1)[1])] = value
                except ValueError:
                    continue
        custom = [n for n in request.form.get("custom_interests", "").split(",")]
        try:
            added = onboarding_service.review_suggestions(current_user, decisions, edits, custom)
            if request.form.get("confirm_field"):
                onboarding_service.confirm_field(current_user, request.form.get("field_of_study"),
                                                 request.form.get("education_visibility"))
        except BusinessRuleError as error:
            flash(error.message, "error")
            return redirect(url_for("onboarding.review"))
        flash(f"Saved. {len(added)} interest{'s' if len(added) != 1 else ''} added to your profile."
              if added else "Saved.", "success")
        return redirect(url_for("rides.browse"))   # saved: go straight to finding a ride
    return render_template("onboarding/review.html", suggestions=onboarding_service.pending_suggestions(current_user),
                           visibilities=EDUCATION_VISIBILITY_LABELS)
