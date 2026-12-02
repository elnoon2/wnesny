"""Admin dashboard for user reports. admin_service checks admin rights on every call (403 otherwise)."""

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.services import admin_service

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/reports")
@login_required
def reports():
    status = request.args.get("status", "open")
    try:
        items = admin_service.list_reports(current_user, status)
        counts = admin_service.counts(current_user)
    except admin_service.AdminOnly:
        abort(403)
    except BusinessRuleError as error:
        flash(error.message, "error")
        return redirect(url_for("admin.reports"))
    return render_template("admin/reports.html", reports=items, counts=counts, status=status,
                           reasons=admin_service.REASON_LABELS, statuses=admin_service.RESOLUTION_STATUSES,
                           max_note=admin_service.NOTE_MAX_LENGTH)


@bp.route("/reports/<int:report_id>/resolve", methods=["POST"])
@login_required
def resolve(report_id: int):
    try:
        admin_service.resolve_report(current_user, report_id, request.form.get("status", ""), request.form.get("note"))
    except admin_service.AdminOnly:
        abort(403)
    except BusinessRuleError as error:
        flash(error.message, "error")
    else:
        flash("The report was updated.", "success")
    return redirect(url_for("admin.reports", status=request.form.get("back", "open")))
