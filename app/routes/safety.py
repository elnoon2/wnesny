"""Block and report users. Logged-in users only; every rule lives in safety_service."""

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import profile_service, safety_service

bp = Blueprint("safety", __name__)


def _user_or_404(user_id: int):
    try:
        return profile_service.get_user(user_id)
    except BusinessRuleError:
        abort(404)


@bp.route("/users/<int:user_id>/report", methods=["GET", "POST"])
@login_required
def report(user_id: int):
    person = _user_or_404(user_id)
    if request.method == "POST":
        try:
            safety_service.report_user(current_user, person.id, request.form.get("reason", ""),
                                       request.form.get("details", ""), request.form.get("ride_id") or None)
        except BusinessRuleError as error:
            flash(error.message, "error")
        else:
            flash("Thank you. Your report has been saved for review by our team.", "success")
            return redirect(url_for("users.profile", user_id=person.id))
    else:
        reason = safety_service.report_not_allowed_reason(current_user, person)
        if reason:
            flash(reason, "warning")
            return redirect(url_for("users.profile", user_id=person.id))

    status = 400 if request.method == "POST" else 200
    return render_template(
        "safety/report.html",
        person=person,
        reasons=safety_service.REPORT_REASON_LABELS,
        rides=safety_service.shared_rides(current_user.id, person.id),
        form=request.form,
        max_length=safety_service.DETAILS_MAX_LENGTH,
    ), status


@bp.route("/users/<int:user_id>/block", methods=["POST"])
@login_required
def block(user_id: int):
    person = _user_or_404(user_id)
    try:
        safety_service.block_user(current_user, person.id)
    except BusinessRuleError as error:
        flash(error.message, "error")
    else:
        flash(f"You blocked {person.name}. They won't be told.", "success")
    return redirect(url_for("safety.blocks"))


@bp.route("/users/<int:user_id>/unblock", methods=["POST"])
@login_required
def unblock(user_id: int):
    person = _user_or_404(user_id)
    try:
        safety_service.unblock_user(current_user, person.id)
    except BusinessRuleError as error:
        flash(error.message, "error")
    else:
        flash(f"You unblocked {person.name}.", "success")
    return redirect(url_for("safety.blocks"))


@bp.route("/blocks")
@login_required
def blocks():
    return render_template("safety/blocks.html", blocks=safety_service.list_blocked(current_user))
