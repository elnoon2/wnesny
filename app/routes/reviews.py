"""Leave a review after a completed ride."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import review_service

bp = Blueprint("reviews", __name__)


@bp.route("/rides/<int:ride_id>/review", methods=["GET", "POST"])
@login_required
def new(ride_id: int):
    try:
        context = review_service.get_review_context(ride_id, current_user)
    except BusinessRuleError as error:  # ride not found
        flash(error.message, "error")
        return redirect(url_for("rides.browse"))
    if not context.can_review:
        flash(context.reason, "warning")
        return redirect(url_for("rides.detail", ride_id=ride_id))

    if request.method == "POST":
        try:
            review_service.create_review(ride_id, current_user, request.form.get("rating", ""),
                                         request.form.get("comment", ""))
        except BusinessRuleError as error:
            flash(error.message, "error")
            return render_template("reviews/form.html", context=context, form=request.form,
                                   max_length=review_service.COMMENT_MAX_LENGTH), 400
        flash("Thanks! Your review has been saved.", "success")
        return redirect(url_for("rides.detail", ride_id=ride_id))

    return render_template("reviews/form.html", context=context, form={},
                           max_length=review_service.COMMENT_MAX_LENGTH)
