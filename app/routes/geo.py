"""JSON endpoints used by static/js/map.js. The browser never calls the geocoder directly."""

from flask import Blueprint, jsonify, request
from flask_login import login_required

from app.exceptions import BusinessRuleError
from app.services import geo_service

bp = Blueprint("geo", __name__, url_prefix="/api")


@bp.route("/geocode")
@login_required
def geocode():
    try:
        results = geo_service.geocode(request.args.get("q", ""))
    except BusinessRuleError as error:
        return jsonify(error=error.message), 400
    return jsonify(results=results)


@bp.route("/reverse")
@login_required
def reverse():
    try:
        label = geo_service.reverse_geocode(request.args.get("lat"), request.args.get("lng"))
    except BusinessRuleError as error:
        return jsonify(error=error.message), 400
    return jsonify(label=label)
