"""Simulated payments: fare, gateway, payment rules, refunds, pages, JSON and "no card data anywhere".
No network, a fixed clock and fake password hashes (the factories never hash)."""

import logging
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, Payment, RideRequest
from app.models.base import set_clock
from app.services import (fare_service, instant_service, payment_gateway, payment_service, request_service,
                          review_service, ride_service, safety_service)
from tests.factories import start_trip, make_request, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 22, 9, 0)
NOTICE = "Demo payment. No real money is charged and no card details are stored."
WORKS, DECLINED = "4242 4242 4242 4242", "4000 0000 0000 0002"
GOOD_CARD = {"card_number": WORKS, "card_expiry": "11/38", "card_cvv": "987"}


@pytest.fixture(autouse=True)
def clock():
    set_clock(lambda: NOW)
    yield
    set_clock(None)


@pytest.fixture
def trip(app):
    """A driver, an accepted passenger on a 20 km ride (30 EGP with the default config) and a third user."""
    driver, passenger, other = make_user(name="Driver Dina"), make_user(name="Pat Passenger"), make_user()
    ride = make_ride(driver, departure_time=NOW + timedelta(days=1), distance_m=20_000)
    req = make_request(ride, passenger, status="accepted")
    db.session.commit()
    return driver, passenger, other, ride, req


def html(response, status=200) -> str:
    assert response.status_code == status, response.status_code
    return response.get_data(as_text=True)


def pay(client, request_id, **data):
    return client.post(f"/requests/{request_id}/pay", data={"csrf_token": client.csrf_token, **data})


def notifications(user, type_) -> int:
    return db.session.query(Notification).filter_by(user_id=user.id, type=type_).count()


@contextmanager
def recorded_sql():
    statements = []

    def before(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith("PRAGMA"):
            statements.append(statement)

    event.listen(db.engine, "before_cursor_execute", before)
    try:
        yield statements
    finally:
        event.remove(db.engine, "before_cursor_execute", before)


# ---- Fare --------------------------------------------------------------------------------------------------

def test_fare_uses_the_route_distance(app, trip):
    _, _, _, ride, req = trip
    assert fare_service.suggest_contribution(ride, req) == 3000  # 20 km x 3 EGP / 2 = 30 EGP


def test_fare_is_none_without_a_distance(app):
    ride = make_ride(make_user())
    assert fare_service.suggest_contribution(ride) is None
    assert fare_service.suggest_contribution(ride, make_request(ride, make_user())) is None  # not instant


def test_fare_for_an_instant_request_uses_the_straight_line_times_the_detour(app):
    ride = make_ride(make_user(), mode="instant")
    req = make_request(ride, make_user())
    req.is_instant = True
    req.pickup_lat, req.pickup_lng, req.dropoff_lat, req.dropoff_lng = 30.0444, 31.2357, 30.0731, 31.3459
    straight = fare_service.haversine_m((30.0444, 31.2357), (30.0731, 31.3459))
    assert 10_000 < straight < 12_000
    assert fare_service.suggest_contribution(ride, req) == fare_service.contribution_for_distance(straight * 1.3)


def test_fare_rounds_halves_up_to_5_egp_and_has_a_minimum(app):
    cfg = {"FARE_COST_PER_KM_EGP": 3.0, "FARE_SHARE_COUNT": 2, "FARE_ROUND_TO_EGP": 5, "FARE_MIN_EGP": 10}
    assert fare_service.contribution_for_distance(21_600, cfg) == 3000   # 32.4 EGP -> 30
    assert fare_service.contribution_for_distance(21_670, cfg) == 3500   # 32.505 EGP -> 35
    assert fare_service.contribution_for_distance(2_000, cfg) == 1000    # 3 EGP -> 5 -> minimum 10
    assert isinstance(fare_service.contribution_for_distance(12_345, cfg), int)


def test_the_amount_never_comes_from_the_client(app, client_for, trip):
    _, passenger, _, _, req = trip
    pay(client_for(passenger), req.id, method="demo_wallet", amount="1", amount_piasters="1")
    assert db.session.query(Payment).one().amount_piasters == 3000


def test_no_distance_means_no_payment_and_no_pay_button(app, client_for):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, departure_time=NOW + timedelta(days=1))
    req = make_request(ride, passenger, status="accepted")
    db.session.commit()
    with pytest.raises(BusinessRuleError, match="Agree on the contribution in the chat."):
        payment_service.create_payment(req.id, passenger, "cash")
    page = html(client_for(passenger).get(f"/rides/{ride.id}"))
    assert "Agree on the contribution in the chat." in page and "data-pay-form" not in page
    assert db.session.query(Payment).count() == 0


# ---- Gateway -----------------------------------------------------------------------------------------------

def test_gateway_card_rules():
    g = payment_gateway.FakeGateway()
    assert g.charge("demo_card", 1000, "WN-X", GOOD_CARD).ok
    assert g.charge("demo_card", 1000, "WN-X", {**GOOD_CARD, "card_number": "5555 5555 5555 4444"}).ok
    declined = g.charge("demo_card", 1000, "WN-X", {**GOOD_CARD, "card_number": DECLINED})
    assert not declined.ok and declined.reason == "Card declined"
    assert g.charge("demo_wallet", 1000, "WN-X").ok
    with pytest.raises(ValueError):
        g.charge("cash", 1000, "WN-X")


@pytest.mark.parametrize(("field", "value", "message"), [
    ("card_number", "4242 4242 4242 4241", "valid card number"),
    ("card_number", "1234", "valid card number"),
    ("card_expiry", "10/26", "expired"),
    ("card_expiry", "13/30", "expired"),
    ("card_expiry", "2030-01", "MM/YY"),
    ("card_cvv", "12", "3-digit"),
    ("card_cvv", "12a", "3-digit"),
])
def test_invalid_cards_are_rejected_before_anything_is_written(app, trip, field, value, message):
    _, passenger, _, _, req = trip
    with pytest.raises(BusinessRuleError, match=message):
        payment_service.create_payment(req.id, passenger, "demo_card", {**GOOD_CARD, field: value})
    assert db.session.query(Payment).count() == 0


# ---- Who can pay -------------------------------------------------------------------------------------------

def test_the_accepted_passenger_can_pay(app, trip):
    driver, passenger, _, _, req = trip
    payment = payment_service.create_payment(req.id, passenger, "demo_wallet")
    assert (payment.status, payment.method_label, payment.payer_id, payment.payee_id) == \
        ("paid", "Demo wallet", passenger.id, driver.id)
    assert payment.paid_at == NOW and re.fullmatch(r"WN-[2-9A-HJ-NP-Z]{6}", payment.reference)
    assert notifications(driver, "payment_received") == 1


@pytest.mark.parametrize("status", ["pending", "rejected", "cancelled"])
def test_a_request_that_is_not_accepted_cannot_pay(app, status):
    ride = make_ride(make_user(), departure_time=NOW + timedelta(days=1), distance_m=20_000)
    passenger = make_user()
    req = make_request(ride, passenger, status=status)
    db.session.commit()
    with pytest.raises(BusinessRuleError):
        payment_service.create_payment(req.id, passenger, "demo_wallet")
    assert db.session.query(Payment).count() == 0


def test_the_driver_a_third_user_and_a_blocked_pair_cannot_pay(app, trip):
    driver, passenger, other, _, req = trip
    for user in (driver, other):
        with pytest.raises(BusinessRuleError, match="Only the accepted passenger"):
            payment_service.create_payment(req.id, user, "demo_wallet")
    safety_service.block_user(driver, passenger.id)
    with pytest.raises(BusinessRuleError, match="can't pay"):
        payment_service.create_payment(req.id, passenger, "demo_wallet")
    assert db.session.query(Payment).count() == 0


def test_a_cancelled_ride_cannot_be_paid(app, trip):
    driver, passenger, _, ride, req = trip
    ride_service.cancel_ride(ride.id, driver)
    with pytest.raises(BusinessRuleError, match="cancelled"):
        payment_service.create_payment(req.id, passenger, "demo_wallet")


def test_an_unknown_method_is_refused(app, trip):
    _, passenger, _, _, req = trip
    with pytest.raises(BusinessRuleError, match="Choose cash"):
        payment_service.create_payment(req.id, passenger, "bitcoin")


def test_a_completed_ride_can_still_be_paid_and_never_needs_payment(app, trip):
    driver, passenger, _, ride, req = trip
    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(ride.id, driver)
    review_service.create_review(ride.id, passenger, 5)  # reviews never depend on payment
    assert payment_service.create_payment(req.id, passenger, "demo_wallet").status == "paid"


# ---- One payment per request -------------------------------------------------------------------------------

def test_a_double_submit_charges_once(app, client_for, trip):
    driver, passenger, _, _, req = trip
    c = client_for(passenger)
    first, second = pay(c, req.id, method="demo_wallet"), pay(c, req.id, method="demo_wallet")
    assert first.status_code == second.status_code == 302
    assert db.session.query(Payment).count() == 1 and notifications(driver, "payment_received") == 1
    again = payment_service.create_payment(req.id, passenger, "demo_card", GOOD_CARD)
    assert again.method == "demo_wallet"  # the existing payment, never a second charge


def test_a_declined_card_is_retried_on_the_same_row(app, client_for, trip):
    _, passenger, _, ride, req = trip
    c = client_for(passenger)
    page = html(pay(c, req.id, method="demo_card", card_number=DECLINED, card_expiry="11/38", card_cvv="987"), 400)
    assert "Card declined. Try another card or choose cash." in page
    failed = db.session.query(Payment).one()
    assert failed.status == "failed" and failed.failure_reason == "Card declined"
    # The typed values are kept except the card number and the CVV.
    assert 'value="11/38"' in page and 'value="987"' not in page and 'value="4000' not in page
    assert re.search(r'name="card_number"\s+value=""', page) and re.search(r'name="card_cvv"\s+value=""', page)
    assert re.search(r'id="pay-method-demo_card"[^>]*checked', page)

    response = pay(c, req.id, method="demo_card", **GOOD_CARD)
    assert response.status_code == 302
    payment = db.session.query(Payment).one()
    assert payment.id == failed.id and payment.status == "paid" and payment.failure_reason is None


def test_a_failed_card_can_switch_to_cash(app, trip):
    _, passenger, _, _, req = trip
    failed = payment_service.create_payment(req.id, passenger, "demo_card", {**GOOD_CARD, "card_number": DECLINED})
    cash = payment_service.create_payment(req.id, passenger, "cash")
    assert cash.id == failed.id and cash.status == "pending" and cash.method == "cash"


# ---- Cash --------------------------------------------------------------------------------------------------

def test_cash_is_pending_until_the_driver_confirms_once(app, client_for, trip):
    driver, passenger, other, ride, req = trip
    payment = payment_service.create_payment(req.id, passenger, "cash")
    assert payment.status == "pending" and payment.paid_at is None
    assert notifications(driver, "payment_cash_pending") == 1
    link = db.session.query(Notification).filter_by(type="payment_cash_pending").one().link
    assert link == f"/rides/{ride.id}"

    for user in (passenger, other):
        c = client_for(user)
        assert c.post(f"/payments/{payment.id}/confirm-cash", data={"csrf_token": c.csrf_token}).status_code == 404
    driver_client = client_for(driver)
    page = html(driver_client.get(f"/rides/{ride.id}"))
    assert "Confirm cash received" in page and "wn-status--pay_pending" in page and NOTICE in page
    response = driver_client.post(f"/payments/{payment.id}/confirm-cash", data={"csrf_token": driver_client.csrf_token})
    assert response.status_code == 302
    driver_client.post(f"/payments/{payment.id}/confirm-cash", data={"csrf_token": driver_client.csrf_token})
    db.session.refresh(payment)
    assert payment.status == "paid" and payment.paid_at == NOW
    assert notifications(passenger, "payment_confirmed") == 1  # confirming twice does nothing extra


def test_only_a_pending_cash_payment_can_be_confirmed(app, trip):
    driver, passenger, _, _, req = trip
    payment = payment_service.create_payment(req.id, passenger, "demo_wallet")
    with pytest.raises(BusinessRuleError, match="pending cash"):
        payment_service.confirm_cash(payment.id, driver)


# ---- Refunds -----------------------------------------------------------------------------------------------

def test_cancelling_the_ride_refunds_a_paid_card_payment(app, trip):
    driver, passenger, _, ride, req = trip
    payment = payment_service.create_payment(req.id, passenger, "demo_card", GOOD_CARD)
    ride_service.cancel_ride(ride.id, driver)
    db.session.refresh(payment)
    assert payment.status == "refunded" and payment.refunded_at == NOW
    assert notifications(passenger, "payment_refunded") == 1
    assert notifications(passenger, "ride_cancelled") == 1  # the existing notification is unchanged
    assert ride.status == "cancelled"


def test_cancelling_the_accepted_request_refunds_and_keeps_the_existing_behaviour(app, trip):
    driver, passenger, _, ride, req = trip
    payment = payment_service.create_payment(req.id, passenger, "demo_wallet")
    request_service.cancel_request(req.id, passenger)
    db.session.refresh(payment)
    assert payment.status == "refunded" and notifications(passenger, "payment_refunded") == 1
    assert req.status == "cancelled" and ride.status == "open"
    assert notifications(driver, "request_cancelled") == 1


def test_a_pending_cash_payment_fails_on_cancel_without_a_refund(app, trip):
    driver, passenger, _, ride, req = trip
    payment = payment_service.create_payment(req.id, passenger, "cash")
    ride_service.cancel_ride(ride.id, driver)
    db.session.refresh(payment)
    assert payment.status == "failed" and payment.refunded_at is None
    assert notifications(passenger, "payment_refunded") == 0


def test_going_offline_refunds_through_cancel_ride(app):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, mode="instant", departure_time=NOW, distance_m=8000, current_lat=30.04,
                     current_lng=31.23, location_updated_at=NOW)
    req = make_request(ride, passenger, status="accepted")
    req.is_instant = True
    db.session.commit()
    payment = payment_service.create_payment(req.id, passenger, "demo_wallet")
    instant_service.go_offline(driver)
    db.session.refresh(payment)
    assert payment.status == "refunded"


def test_cancelling_without_a_payment_is_unchanged(app, trip):
    driver, passenger, _, ride, _ = trip
    ride_service.cancel_ride(ride.id, driver)
    assert db.session.query(Payment).count() == 0 and notifications(passenger, "ride_cancelled") == 1


# ---- No card data anywhere ---------------------------------------------------------------------------------

def test_no_card_number_expiry_or_cvv_is_stored_logged_or_rendered(app, client_for, trip, caplog):
    driver, passenger, _, ride, req = trip
    caplog.set_level(logging.DEBUG)
    c = client_for(passenger)
    pay(c, req.id, method="demo_card", card_number=DECLINED, card_expiry="11/38", card_cvv="987")
    response = pay(c, req.id, method="demo_card", **GOOD_CARD)
    assert response.status_code == 302
    payment = db.session.query(Payment).one()
    pages = [html(c.get(f"/rides/{ride.id}")), html(c.get(f"/payments/{payment.id}")), html(c.get("/payments")),
             html(client_for(driver).get(f"/rides/{ride.id}"))]
    # The public map config lists the covered area's fixed coordinates (not user data): leave it out of the check.
    pages = [re.sub(r'<script type="application/json" id="map-config">.*?</script>', "", p, flags=re.S) for p in pages]
    dump ="\n".join(db.session.connection().connection.driver_connection.iterdump())
    secrets_ = ["4242424242424242", "4242 4242 4242 4242", "4000000000000002", "0000 0000 0002", "11/38", "987", "4242"]
    for text in [dump, caplog.text, *pages]:
        for secret in secrets_:
            if secret == "4242" and text is not dump:
                continue  # the test-card hint on a pay form may show "4242 4242 4242 4242"; it is not in these pages
            assert secret not in text, secret
    assert payment.method_label == "Demo card"


# ---- Receipt and list --------------------------------------------------------------------------------------

def test_receipt_and_list_are_for_participants_only(app, client_for, trip):
    driver, passenger, other, ride, req = trip
    payment = payment_service.create_payment(req.id, passenger, "demo_wallet")
    for user in (passenger, driver):
        page = html(client_for(user).get(f"/payments/{payment.id}"))
        assert payment.reference in page and "30 EGP" in page and NOTICE in page and "Demo wallet" in page
        assert "wn-route" in page and "wn-status--pay_paid" in page
    assert f'href="/users/{driver.id}">Driver Dina</a>' in html(client_for(passenger).get(f"/payments/{payment.id}"))
    assert client_for(other).get(f"/payments/{payment.id}").status_code == 404
    assert client_for(other).get("/payments/99999").status_code == 404
    assert payment.reference not in html(client_for(other).get("/payments"))
    assert "No payments yet." in html(client_for(other).get("/payments"))
    with pytest.raises(payment_service.PaymentNotFound):
        payment_service.get_payment_for_request(req.id, other)
    assert payment_service.get_payment_for_request(req.id, driver).id == payment.id


def test_payments_list_runs_a_fixed_number_of_queries(app, client_for):
    def setup(n):
        passenger = make_user()
        for _ in range(n):
            ride = make_ride(make_user(), departure_time=NOW + timedelta(days=1), distance_m=10_000)
            req = make_request(ride, passenger, status="accepted")
            db.session.commit()
            payment_service.create_payment(req.id, passenger, "demo_wallet")
        return client_for(passenger)

    one, five = setup(1), setup(5)

    def count(c):
        db.session.remove()
        with recorded_sql() as statements:
            html(c.get("/payments"))
        return len(statements)

    assert count(one) == count(five)


def test_user_text_is_escaped_on_payment_pages(app, client_for):
    driver = make_user(name='Evil "<script>alert(1)</script>"')
    passenger = make_user()
    ride = make_ride(driver, origin="<b>Origin</b>", departure_time=NOW + timedelta(days=1), distance_m=20_000)
    req = make_request(ride, passenger, status="accepted")
    db.session.commit()
    payment = payment_service.create_payment(req.id, passenger, "demo_wallet")
    for url in (f"/payments/{payment.id}", "/payments", f"/rides/{ride.id}"):
        page = html(client_for(passenger).get(url))
        assert "<script>alert(1)" not in page and "<b>Origin</b>" not in page


# ---- Pages and the demo notice -----------------------------------------------------------------------------

def test_the_pay_section_on_the_ride_page(app, client_for, trip):
    driver, passenger, other, ride, _ = trip
    page = html(client_for(passenger).get(f"/rides/{ride.id}"))
    assert 'id="contribution"' in page and "About 30 EGP" in page and NOTICE in page
    assert "Based on the distance, shared between you and the driver." in page
    for value in ("cash", "demo_card", "demo_wallet"):
        assert f'type="radio" class="wn-segment__input" name="method" id="pay-method-{value}" value="{value}"' in page
    assert 'autocomplete="off"' in page and "4000 0000 0000 0002 is always declined" in page
    assert 'data-label-pay="Pay 30 EGP"' in page and 'data-label-cash="Choose cash"' in page
    assert ">Pay 30 EGP</button>" in page and "js/payment.js" in page
    for label in ("Card number", "Expiry (MM/YY)", "CVV"):
        assert f">{label}</label>" in page
    assert 'id="contribution"' not in html(client_for(other).get(f"/rides/{ride.id}"))  # never for others
    driver_page = html(client_for(driver).get(f"/rides/{ride.id}"))
    assert 'id="contribution"' in driver_page and "Not paid yet." in driver_page and "data-pay-form" not in driver_page


def test_after_paying_the_status_and_receipt_link_show(app, client_for, trip):
    _, passenger, _, ride, req = trip
    c = client_for(passenger)
    response = pay(c, req.id, method="demo_wallet")
    assert response.headers["Location"].endswith(f"/rides/{ride.id}#contribution")
    page = html(c.get(f"/rides/{ride.id}"))
    payment = db.session.query(Payment).one()
    assert "wn-status--pay_paid" in page and f'href="/payments/{payment.id}">View receipt' in page
    assert "data-pay-form" not in page and "Demo payment done. No real money was charged." in page


def test_row_badges_on_my_requests_incoming_and_history(app, client_for, trip):
    driver, passenger, _, ride, req = trip
    payment_service.create_payment(req.id, passenger, "cash")
    assert "Pending cash" in html(client_for(passenger).get("/requests/mine"))
    assert "Pending cash" in html(client_for(driver).get("/requests/incoming"))
    ride_service.cancel_ride(ride.id, driver)
    assert "wn-status--pay_failed" in html(client_for(passenger).get("/history"))


def test_payments_menu_link_notice_and_legal_pages(app, client_for, client):
    page = html(client_for(make_user()).get("/"))
    assert 'href="/payments"' in page and "Payments</a>" in page
    terms, privacy = html(client.get("/terms")), html(client.get("/privacy"))
    assert "simulated for a university course project" in terms and "card details are never stored" in terms
    assert "simulated for a university course project" in privacy and "never stored" in privacy
    for page in (terms, privacy):
        assert "Draft: this text must be reviewed by a legal professional before real use." in page


def test_instant_pages_carry_the_payment_templates(app, client_for):
    user = make_user()
    for url in ("/instant/ride", "/instant/drive"):
        page = html(client_for(user).get(url))
        assert 'id="tpl-pay-box"' in page and 'id="tpl-pay-form"' in page and NOTICE in page
        assert "js/payment.js" in page
        for status in ("pending", "paid", "failed", "refunded"):
            assert f'id="tpl-pay-badge-pay_{status}"' in page


# ---- JSON --------------------------------------------------------------------------------------------------

def _instant_trip():
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver, mode="instant", departure_time=NOW, distance_m=8000, current_lat=30.04, current_lng=31.23,
                     location_updated_at=NOW)
    req = make_request(ride, passenger, status="accepted")
    req.is_instant = True
    db.session.commit()
    return driver, passenger, ride, req


def test_instant_status_and_state_add_a_payment_key(app, client_for):
    driver, passenger, ride, req = _instant_trip()
    status = client_for(passenger).get(f"/api/instant/requests/{req.id}/status").get_json()
    for key in ("request_id", "state", "driver_location", "driver", "match", "location_age_s"):
        assert key in status  # existing keys are kept
    payment = status["payment"]
    assert payment["status"] is None and payment["amount"] == 1000 and payment["amount_label"] == "10 EGP"  # 8 km: 12 EGP -> 10
    assert payment["pay_url"] == f"/requests/{req.id}/pay" and payment["receipt_url"] is None
    assert payment["notice"] == NOTICE

    c = client_for(passenger)
    result = c.post(f"/requests/{req.id}/pay", data={"method": "cash"},
                    headers={"Accept": "application/json", "X-CSRFToken": c.csrf_token}).get_json()
    assert result["payment"]["status"] == "pending" and result["payment"]["badge"] == "pay_pending"

    state = client_for(driver).get("/api/instant/driver/state").get_json()
    assert {"request_id", "passenger_name", "points", "chat_url", "passenger", "match"} <= set(state["accepted"])
    driver_payment = state["accepted"]["payment"]
    payment_id = db.session.query(Payment).one().id
    assert driver_payment["confirm_url"] == f"/payments/{payment_id}/confirm-cash" and driver_payment["pay_url"] is None


def test_json_pay_reports_a_declined_card(app, client_for):
    _, passenger, _, req = _instant_trip()
    c = client_for(passenger)
    response = c.post(f"/requests/{req.id}/pay", headers={"Accept": "application/json", "X-CSRFToken": c.csrf_token},
                      data={"method": "demo_card", "card_number": DECLINED, "card_expiry": "11/38", "card_cvv": "987"})
    data = response.get_json()
    assert response.status_code == 200 and data["error"] == "Card declined. Try another card or choose cash."
    assert data["payment"]["status"] == "failed" and data["payment"]["pay_url"]
    bad = c.post(f"/requests/{req.id}/pay", headers={"Accept": "application/json", "X-CSRFToken": c.csrf_token},
                 data={"method": "demo_card", "card_number": "1", "card_expiry": "11/38", "card_cvv": "987"})
    assert bad.status_code == 400 and "valid card number" in bad.get_json()["error"]


def test_pay_requires_csrf_and_login(app, client, client_for, trip):
    _, passenger, _, _, req = trip
    assert client.post(f"/requests/{req.id}/pay", data={"method": "cash"}).status_code in (302, 400)
    assert client_for(passenger).post(f"/requests/{req.id}/pay", data={"method": "cash"}).status_code == 400
    assert db.session.query(Payment).count() == 0


def test_the_pay_endpoint_is_rate_limited(app, client_for, trip):
    _, passenger, _, _, req = trip
    app.config["PAYMENT_RATE_LIMIT_ENABLED"] = True
    c = client_for(passenger)
    codes = [pay(c, req.id, method="bogus").status_code for _ in range(11)]
    assert codes[:10] == [400] * 10 and codes[10] == 429


# ---- Migration ---------------------------------------------------------------------------------------------

def test_payment_migration_upgrades_and_downgrades(tmp_path):
    db_file = (tmp_path / "payments.db").as_posix()
    script = (
        "import sqlalchemy as sa\n"
        "from flask_migrate import upgrade, downgrade\n"
        "from app import create_app\n"
        "from app.extensions import db\n"
        "app = create_app('development')\n"
        "with app.app_context():\n"
        "    has = lambda: 'payments' in sa.inspect(db.engine).get_table_names()\n"
        "    upgrade(); a = has()\n"
        "    downgrade(revision='b7c2d4e8f901'); b = has()  # the revision before payments\n"
        "    upgrade(); c = has()\n"
        "    print(a, b, c)\n"
    )
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"}
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().splitlines()[-1] == "True False True"


def test_new_templates_have_no_emoji_and_scripts_no_inner_html():
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐←-⇿★☆]")
    for name in ("components/payment.html", "payments/receipt.html", "payments/list.html"):
        assert not emoji.search((ROOT / "app" / "templates" / name).read_text(encoding="utf-8")), name
    for name in ("payment.js", "instant_common.js", "instant_passenger.js", "instant_driver.js"):
        text = (ROOT / "app" / "static" / "js" / name).read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text), name
