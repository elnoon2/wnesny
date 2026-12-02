"""Dashboard and ride history."""

from flask import Blueprint, render_template
from flask_login import current_user, login_required

from app.services import history_service, payment_service

bp = Blueprint("dashboard", __name__)


@bp.route("/dashboard")
@login_required
def index():
    return render_template("dashboard/index.html", data=history_service.get_dashboard(current_user))


@bp.route("/history")
@login_required
def history():
    entries = history_service.list_ride_history(current_user)
    return render_template("dashboard/history.html", entries=entries,
                           payments=payment_service.payments_by_ride(e.ride.id for e in entries))  # one query
