"""Results dashboard: the one-time final test results of the AI matching, plus a 'Try the model' panel.
Logged-in users only."""

from flask import Blueprint, current_app, flash, render_template, request
from flask_login import login_required
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Interest
from app.services import demo_service, evaluation_view
from app.services.validation import CONVERSATION_PREFERENCE_LABELS

bp = Blueprint("matching_demo", __name__)


@bp.route("/matching-demo", methods=["GET", "POST"])
@login_required
def index():
    summary, problem = evaluation_view.load_summary(current_app.config["EVALUATION_SUMMARY_PATH"])
    chart = evaluation_view.chart_path(summary, "assignment_runtime", current_app.static_folder) if summary else None
    # The interest NAMES only fill the form's checkboxes; scoring itself never touches the database.
    interest_names = list(db.session.scalars(select(Interest.name).order_by(Interest.name)))

    page_count = len({rule.rule for rule in current_app.url_map.iter_rules()
                      if "GET" in rule.methods and not rule.arguments and not rule.rule.startswith(("/static", "/api"))
                      and "/api/" not in rule.rule})
    objectives = evaluation_view.m1_objectives(summary, page_count)

    trial, status = None, 200
    if request.method == "POST":
        try:
            trial = demo_service.try_model(request.form, interest_names)
        except BusinessRuleError as error:
            flash(error.message, "error")
            status = 400

    return render_template(
        "matching/demo.html",
        summary=summary,
        objectives=objectives,
        problem=problem,
        chart=chart,
        interest_names=interest_names,
        preferences=CONVERSATION_PREFERENCE_LABELS,
        education_choices=demo_service.EDUCATION_CHOICES,
        form=request.form,
        trial=trial,
    ), status
