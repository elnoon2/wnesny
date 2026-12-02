"""Zone graph page (Dijkstra) and the AI demo page for the fare model and the interest suggestions."""

from flask import Blueprint, current_app, flash, render_template, request
from flask_login import login_required

from app.exceptions import BusinessRuleError
from app.services import evaluation_view, zone_service

bp = Blueprint("zones", __name__)


@bp.route("/zones/shortest-path")
def shortest_path():
    zones = zone_service.list_zones()
    result = None
    start, end = request.args.get("from", ""), request.args.get("to", "")
    if start or end:
        try:
            result = zone_service.shortest_path(start, end)
        except BusinessRuleError as error:
            flash(error.message, "error")
    return render_template("zones/shortest_path.html", zones=zones, result=result, start=start, end=end)


@bp.route("/ai-demo")
@login_required
def ai_demo():
    pricing, pricing_problem = evaluation_view.load_json(current_app.config["PRICING_SUMMARY_PATH"],
                                                         ("chronological", "unseen_od_pairs"))
    interests, interests_problem = evaluation_view.load_json(current_app.config["INTEREST_SUMMARY_PATH"],
                                                             ("test", "models"))
    return render_template("ai/demo.html", pricing=pricing, pricing_problem=pricing_problem, interests=interests,
                           interests_problem=interests_problem)
