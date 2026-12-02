"""Pages for the instant "Ride now" mode. Thin: everything live happens in the browser through /api/instant/*.

The JavaScript gets its URLs and timings only from a JSON script tag (|tojson), never from string-built code.
"""

from flask import Blueprint, current_app, render_template, url_for
from flask_login import login_required

bp = Blueprint("instant_pages", __name__, url_prefix="/instant")


def _config(**extra) -> dict:
    cfg = current_app.config
    return {
        "offerTtl": cfg["INSTANT_OFFER_TTL_S"],
        "matchLowScore": cfg["MATCH_LOW_SCORE"],
        "loginUrl": url_for("auth.login"),
        "chatUrl": url_for("chat.detail", request_id=0),          # "/requests/0/chat": the JS swaps in the id
        "reviewUrl": url_for("reviews.new", ride_id=0),
        "rideUrl": url_for("rides.detail", ride_id=0),
        "tripUrl": url_for("trips.state", ride_id=0),           # "/rides/0/trip"; actions add "/en-route" and so on
        **extra,
    }


@bp.route("/drive")
@login_required
def drive():
    return render_template("instant/drive.html", config=_config(
        stateUrl=url_for("instant.driver_state"),
        onlineUrl=url_for("instant.online"),
        offlineUrl=url_for("instant.offline"),
        locationUrl=url_for("instant.location"),
        incomingUrl=url_for("instant.incoming"),
        acceptUrl=url_for("instant.accept", request_id=0),
        rejectUrl=url_for("instant.reject", request_id=0),
        completeUrl=url_for("trips.complete", ride_id=0),
    ))  # the accepted request's "payment" (with confirm_url for cash) comes from the state endpoint


@bp.route("/ride")
@login_required
def ride():
    return render_template("instant/ride.html", config=_config(
        quoteUrl=url_for("quotes.create"),
        stateUrl=url_for("instant.passenger_state"),
        requestUrl=url_for("instant.request_now"),
        statusUrl=url_for("instant.status", request_id=0),
        cancelUrl=url_for("instant.cancel", request_id=0),
    ))
