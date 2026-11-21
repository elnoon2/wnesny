"""Results Dashboard for the matching evaluation, plus a 'Try the engine' panel. Logged-in users only."""

from flask import Blueprint, current_app, flash, render_template, request
from flask_login import login_required
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest
from app.services import demo_service, evaluation_view
from app.services.matching_service import MatchConfig
from app.services.validation import CONVERSATION_PREFERENCE_LABELS, EDUCATION_LEVEL_LABELS

bp = Blueprint("matching_demo", __name__)


@bp.route("/matching-demo", methods=["GET", "POST"])
@login_required
def index():
    summary, problem = evaluation_view.load_summary(current_app.config["EVALUATION_SUMMARY_PATH"])
    charts = evaluation_view.available_charts(summary, current_app.static_folder) if summary else []
    # The interest NAMES only fill the form's checkboxes; scoring itself never touches the database.
    interest_names = list(db.session.scalars(select(Interest.name).order_by(Interest.name)))

    trial, status = None, 200
    if request.method == "POST":
        try:
            trial = demo_service.try_engine(request.form, interest_names, MatchConfig.from_app(current_app.config))
        except BusinessRuleError as error:
            flash(error.message, "error")
            status = 400

    return render_template(
        "matching/demo.html",
        summary=summary,
        problem=problem,
        charts=charts,
        headline=evaluation_view.HEADLINE,
        headline_metrics=evaluation_view.HEADLINE_METRICS,
        interest_names=interest_names,
        preferences=CONVERSATION_PREFERENCE_LABELS,
        education_levels=EDUCATION_LEVEL_LABELS,
        form=request.form,
        trial=trial,
    ), status
