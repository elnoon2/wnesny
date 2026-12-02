"""Simulated payments: every rule lives here (see docs/development-guide.md, "Payments (simulated)").

- Only the passenger of an ACCEPTED request on a ride that is not cancelled, with no block between the two
  (the one blocking rule), can pay. One payment per request: a second attempt returns the existing payment and never
  charges twice; a failed card payment is retried on the same row.
- The amount always comes from fare_service; the client never sends one. No amount means no payment.
- Cash is pending until the driver confirms it. Demo card and demo wallet go through the fake gateway.
- Card details are used once in memory and never stored or logged: only the method and a masked label are saved.
- Reviews, chat and completing a ride never depend on payment.
"""

import secrets

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Payment, Ride, RideRequest, User
from app.models.base import local_now
from app.services import fare_service, links, notification_service, safety_service
from app.services.payment_gateway import gateway

DEMO_NOTICE = "Demo payment. No real money is charged and no card details are stored."
NO_AMOUNT_MESSAGE = "Agree on the contribution in the chat."
DECLINED_HELP = "Card declined. Try another card or choose cash."
METHOD_LABELS = {"cash": "Cash", "demo_card": "Demo card", "demo_wallet": "Demo wallet"}
FINAL_OR_WAITING = ("pending", "paid", "refunded")   # states where a new attempt must not charge again
_REFERENCE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O or 1/I, easy to read aloud


class PaymentNotFound(BusinessRuleError):
    """No such payment, or the user is neither its payer nor its payee. Routes answer 404."""

    def __init__(self):
        super().__init__("Payment not found.")


def new_reference() -> str:
    return "WN-" + "".join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(6))


def _payment_of(request_id: int) -> Payment | None:
    return db.session.scalar(select(Payment).where(Payment.request_id == request_id))


def _route(ride: Ride) -> str:
    return f"{ride.origin} to {ride.destination}"


def _check_can_pay(request: RideRequest | None, user: User) -> None:
    if request is None or request.passenger_id != getattr(user, "id", None):
        raise BusinessRuleError("Only the accepted passenger can pay for this ride.")
    if request.status != "accepted":
        raise BusinessRuleError("You can pay once the driver has accepted your request.")
    if request.ride.status == "cancelled":
        raise BusinessRuleError("This ride was cancelled, so there is nothing to pay.")
    if safety_service.is_blocked_between(request.passenger_id, request.ride.driver_id):
        raise BusinessRuleError("You can't pay for this ride.")


def can_pay(request: RideRequest | None, user: User | None) -> bool:
    try:
        _check_can_pay(request, user)
    except BusinessRuleError:
        return False
    return True


def create_payment(request_id: int, acting_user: User, method: str, details: dict | None = None) -> Payment:
    """Pay for an accepted request (one transaction). Returns the payment; its status says what happened
    (a declined card is a normal result: status "failed" with failure_reason, and can be retried)."""
    request = db.session.get(RideRequest, request_id)
    _check_can_pay(request, acting_user)
    if method not in METHOD_LABELS:
        raise BusinessRuleError("Choose cash, demo card or demo wallet.")
    existing = _payment_of(request.id)
    if existing is not None and existing.status in FINAL_OR_WAITING:
        return existing  # a double click or a second attempt never charges again

    amount = fare_service.amount_for_request(request.ride, request)  # the confirmed quote amount when there is one
    if amount is None:
        raise BusinessRuleError(NO_AMOUNT_MESSAGE)

    payment = existing or Payment(request=request, payer_id=request.passenger_id, payee_id=request.ride.driver_id,
                                  reference=new_reference(), currency="EGP")
    result = None
    if method != "cash":
        # Validation errors raise here, before anything is written. The details are not kept anywhere.
        result = gateway.charge(method, amount, payment.reference, details)
    details = None  # drop the reference to the card fields as soon as the charge is done

    payment.amount_piasters = amount
    payment.method = method
    payment.method_label = METHOD_LABELS[method]
    payment.failure_reason = None
    try:
        if method == "cash":
            payment.status = "pending"
            db.session.add(payment)
            db.session.flush()
            notification_service.create_notification(
                payment.payee_id, "payment_cash_pending",
                f"{acting_user.name} will pay {fare_service.egp_label(amount)} in cash for the ride "
                f"{_route(request.ride)}. Confirm it when you receive it.",
                link=links.ride(request.ride_id))
        elif result.ok:
            payment.status = "paid"
            payment.paid_at = local_now()
            db.session.add(payment)
            db.session.flush()
            notification_service.create_notification(
                payment.payee_id, "payment_received",
                f"{acting_user.name} paid {fare_service.egp_label(amount)} (demo payment) for the ride "
                f"{_route(request.ride)}.",
                link=links.payment(payment.id))
        else:
            payment.status = "failed"
            payment.failure_reason = result.reason
            db.session.add(payment)
        db.session.commit()
    except IntegrityError:
        # Another submit for the same request won the race: return its payment, never a second one.
        db.session.rollback()
        return _payment_of(request.id)
    except Exception:
        db.session.rollback()
        raise
    return payment


def ride_of_request(request_id: int) -> Ride | None:
    """The ride of a request (the pay route re-renders that ride's page after an error)."""
    request = db.session.get(RideRequest, request_id)
    return request.ride if request is not None else None


def get_payment(payment_id: int, acting_user: User) -> Payment:
    payment = db.session.get(Payment, payment_id)
    if payment is None or getattr(acting_user, "id", None) not in (payment.payer_id, payment.payee_id):
        raise PaymentNotFound()
    return payment


def confirm_cash(payment_id: int, acting_user: User) -> Payment:
    """The driver confirms a pending cash payment. Confirming again does nothing extra."""
    payment = db.session.get(Payment, payment_id)
    if payment is None or payment.payee_id != getattr(acting_user, "id", None):
        raise PaymentNotFound()
    if payment.method == "cash" and payment.status == "paid":
        return payment
    if payment.method != "cash" or payment.status != "pending":
        raise BusinessRuleError("Only a pending cash payment can be confirmed.")
    payment.status = "paid"
    payment.paid_at = local_now()
    ride = payment.request.ride
    notification_service.create_notification(
        payment.payer_id, "payment_confirmed",
        f"{acting_user.name} confirmed your cash payment of {fare_service.egp_label(payment.amount_piasters)} "
        f"for the ride {_route(ride)}.",
        link=links.payment(payment.id))
    db.session.commit()
    return payment


def refund_on_cancel(request: RideRequest) -> None:
    """Called ONCE from cancel_ride and cancel_request (and so from go_offline), inside their transaction, before
    their commit. A paid card or wallet payment is refunded (the passenger is notified); a pending or failed one
    ends as failed with no money movement. A paid cash payment is left as it is (the cash already changed hands)."""
    payment = _payment_of(request.id)
    if payment is None:
        return
    if payment.status == "paid" and payment.method != "cash":
        payment.status = "refunded"
        payment.refunded_at = local_now()
        notification_service.create_notification(
            payment.payer_id, "payment_refunded",
            f"The ride {_route(request.ride)} was cancelled. Your demo payment of "
            f"{fare_service.egp_label(payment.amount_piasters)} was refunded.",
            link=links.payment(payment.id))
    elif payment.status == "pending":
        payment.status = "failed"
        payment.failure_reason = "The ride was cancelled before payment."


def get_payment_for_request(request_id: int, acting_user: User) -> Payment | None:
    """The request's payment, or None. Only the request's passenger and the ride's driver may ask."""
    request = db.session.get(RideRequest, request_id)
    if request is None or getattr(acting_user, "id", None) not in (request.passenger_id, request.ride.driver_id):
        raise PaymentNotFound()
    return _payment_of(request_id)


def list_payments(user: User) -> list[Payment]:
    """The user's payments as payer or payee, newest first, in a fixed number of queries."""
    return list(db.session.scalars(
        select(Payment).where(or_(Payment.payer_id == user.id, Payment.payee_id == user.id))
        .options(joinedload(Payment.request).joinedload(RideRequest.ride), joinedload(Payment.payer),
                 joinedload(Payment.payee))
        .order_by(Payment.created_at.desc(), Payment.id.desc())
    ).unique())


def payments_by_request(request_ids) -> dict[int, Payment]:
    """{request_id: payment} in ONE query (row badges). Callers pass only requests the viewer may see."""
    ids = list(set(request_ids))
    if not ids:
        return {}
    return {p.request_id: p for p in db.session.scalars(select(Payment).where(Payment.request_id.in_(ids)))}


def payments_by_ride(ride_ids) -> dict[int, Payment]:
    """{ride_id: payment of its accepted request} in ONE query (History rows)."""
    ids = list(set(ride_ids))
    if not ids:
        return {}
    rows = db.session.execute(select(RideRequest.ride_id, Payment).join(Payment, Payment.request_id == RideRequest.id)
                              .where(RideRequest.ride_id.in_(ids), RideRequest.status.in_(("accepted",)))).all()
    return {ride_id: payment for ride_id, payment in rows}


# ---- What a page or the instant JSON may show -----------------------------------------------------------

def badge_key(payment: Payment | None) -> str | None:
    """The status badge key: pay_pending (cash), pay_paid, pay_failed, pay_refunded."""
    return None if payment is None else f"pay_{payment.status}"


def payment_box(request: RideRequest | None, viewer: User | None) -> dict | None:
    """Everything the Contribution section needs, for the request's passenger or the ride's driver only.
    None for anyone else, or when the request is not (or no longer) accepted and has no payment."""
    if request is None or viewer is None or getattr(viewer, "id", None) not in (request.passenger_id, request.ride.driver_id):
        return None
    payment = _payment_of(request.id)
    if request.status != "accepted" and payment is None:
        return None
    role = "passenger" if viewer.id == request.passenger_id else "driver"
    suggested = payment.amount_piasters if payment else fare_service.amount_for_request(request.ride, request)
    return {
        "role": role,
        "request": request,
        "payment": payment,
        "amount": suggested,
        "amount_label": fare_service.egp_label(suggested),
        "can_pay": role == "passenger" and suggested is not None and can_pay(request, viewer)
                   and (payment is None or payment.status == "failed"),
        "from_quote": bool(request.confirmed_amount_piasters),
        "can_confirm": role == "driver" and payment is not None and payment.method == "cash" and payment.status == "pending",
    }


def payment_json(request: RideRequest, viewer: User) -> dict | None:
    """The "payment" key for the instant status/state responses (accepted request only, participants only)."""
    box = payment_box(request, viewer)
    if box is None:
        return None
    payment = box["payment"]
    return {
        "status": payment.status if payment else None,
        "badge": badge_key(payment),
        "amount": box["amount"],
        "amount_label": box["amount_label"],
        "method": payment.method if payment else None,
        "method_label": payment.method_label if payment else None,
        "failure_reason": payment.failure_reason if payment else None,
        "receipt_url": links.payment(payment.id) if payment and payment.status != "failed" else None,
        "pay_url": links.pay(request.id) if box["can_pay"] else None,
        "confirm_url": links.confirm_cash(payment.id) if box["can_confirm"] else None,
        "notice": DEMO_NOTICE,
    }
