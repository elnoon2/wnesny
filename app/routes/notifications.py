"""Notifications page."""

from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.models.base import local_now
from app.routes.auth import is_safe_next_url
from app.services import notification_service

bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@bp.route("")
@login_required
def index():
    return render_template("notifications/list.html",
                           notifications=notification_service.list_notifications(current_user),
                           today=local_now().date())  # the template only compares dates (Today / Earlier)


@bp.route("/<int:notification_id>/open", methods=["POST"])
@login_required
def open(notification_id: int):
    try:
        link = notification_service.open_notification(notification_id, current_user)
    except BusinessRuleError as error:
        flash(error.message, "error")
        return redirect(url_for("notifications.index"))
    return redirect(link if is_safe_next_url(link) else url_for("notifications.index"))


@bp.route("/read-all", methods=["POST"])
@login_required
def read_all():
    count = notification_service.mark_all_read(current_user)
    flash(f"Marked {count} notification{'' if count == 1 else 's'} as read." if count else "No unread notifications.", "info")
    return redirect(url_for("notifications.index"))
