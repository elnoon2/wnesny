"""Public pages."""

from flask import Blueprint, render_template
from flask_login import current_user

from app.services import ride_service

bp = Blueprint("main", __name__)

SOON_LIMIT = 3


@bp.route("/")
def home():
    viewer = current_user if current_user.is_authenticated else None
    soon = ride_service.search_rides(exclude_driver=viewer, exclude_full=viewer is not None, limit=SOON_LIMIT)
    return render_template("main/home.html", soon=soon)
