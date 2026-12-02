"""Simulated payments (no real money): pay, confirm cash, receipt, list. Thin: every rule is in payment_service.

The pay and confirm endpoints answer JSON when the client asks for it (the instant pages), HTML otherwise.
Card fields are read from the form, passed once to the service and never kept, logged or rendered back
(only the method and the expiry date are kept in the form after an error).
"""

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.routes.auth import is_safe_next_url
from app.services import payment_service
from app.services.payment_service import DECLINED_HELP, PaymentNotFound

bp = Blueprint("payments", __name__)

CARD_FIELDS = ("card_number", "card_expiry", "card_cvv")
RATE_MESSAGE = "Too many payment attempts. Please try again later."


def _wants_json() -> bool:
    return request.accept_mimetypes.best_match(["application/json", "text/html"]) == "application/json"


def _kept_values() -> dict:
    """What the form shows again after an error: never the card number or the CVV."""
    return {"method": request.form.get("method", ""), "card_expiry": request.form.get("card_expiry", "")}


def _failure_message(payment) -> str:
    if payment.failure_reason == "Card declined":
        return DECLINED_HELP
    return f"{payment.failure_reason or 'The payment did not go through.'} Try again or choose cash."


def _ride_page(request_id: int, error: str, status: int = 400):
    from app.routes.rides import render_detail  # the ride page, with the error next to the pay form
    ride = payment_service.ride_of_request(request_id)
    if ride is None:
        abort(404)
    return render_detail(ride, current_user, pay_form_values=_kept_values(), pay_error=error, status=status)


@bp.route("/requests/<int:request_id>/pay", methods=["POST"])
@login_required
def pay(request_id: int):
    if current_app.config["PAYMENT_RATE_LIMIT_ENABLED"]:
        limiter, key = current_app.extensions["payment_limiter"], f"user:{current_user.id}"
        if limiter.is_limited(key):
            if _wants_json():
                return jsonify(error=RATE_MESSAGE), 429
            abort(429, description=RATE_MESSAGE)
        limiter.hit(key)

    method = request.form.get("method", "")
    details = {name: request.form.get(name, "") for name in CARD_FIELDS} if method == "demo_card" else None
    try:
        payment = payment_service.create_payment(request_id, current_user, method, details)
    except BusinessRuleError as error:
        if _wants_json():
            return jsonify(error=error.message), 400
        return _ride_page(request_id, error.message)
    finally:
        details = None  # the card fields are not kept beyond the service call

    if payment.status == "failed":
        message = _failure_message(payment)
        if _wants_json():
            return jsonify(error=message, payment=payment_service.payment_json(payment.request, current_user))
        return _ride_page(request_id, message)

    message = ("Cash chosen. The driver confirms it when they receive it." if payment.method == "cash"
               else "Demo payment done. No real money was charged.")
    if _wants_json():
        return jsonify(message=message, payment=payment_service.payment_json(payment.request, current_user))
    flash(message, "success")
    return redirect(url_for("rides.detail", ride_id=payment.request.ride_id, _anchor="contribution"))


@bp.route("/payments/<int:payment_id>/confirm-cash", methods=["POST"])
@login_required
def confirm_cash(payment_id: int):
    try:
        payment = payment_service.confirm_cash(payment_id, current_user)
    except PaymentNotFound:
        abort(404)
    except BusinessRuleError as error:
        if _wants_json():
            return jsonify(error=error.message), 400
        flash(error.message, "error")
        return redirect(url_for("payments.receipt", payment_id=payment_id))
    if _wants_json():
        return jsonify(message="Cash payment confirmed.",
                       payment=payment_service.payment_json(payment.request, current_user))
    flash("Cash payment confirmed.", "success")
    next_url = request.form.get("next")
    return redirect(next_url if is_safe_next_url(next_url)
                    else url_for("rides.detail", ride_id=payment.request.ride_id, _anchor="contribution"))


@bp.route("/payments/<int:payment_id>")
@login_required
def receipt(payment_id: int):
    try:
        payment = payment_service.get_payment(payment_id, current_user)
    except PaymentNotFound:
        abort(404)
    is_payer = payment.payer_id == current_user.id
    return render_template("payments/receipt.html", payment=payment, ride=payment.request.ride, is_payer=is_payer,
                           other=payment.payee if is_payer else payment.payer)


@bp.route("/payments")
@login_required
def index():
    return render_template("payments/list.html", payments=payment_service.list_payments(current_user))
