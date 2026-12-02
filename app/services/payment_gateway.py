"""A fake, offline, deterministic payment gateway for the simulated payments (no real money, no network).

Card details are used ONCE, in memory, for validation and the fake charge, and are never stored, logged or
returned. The test card 4000 0000 0000 0002 is always declined; any other card number that passes the Luhn check
succeeds. The demo wallet always succeeds. Cash never goes through the gateway.
"""

import re
from dataclasses import dataclass
from datetime import date

from app.exceptions import BusinessRuleError
from app.models.base import local_now

DECLINED_TEST_CARD = "4000000000000002"
WORKING_TEST_CARD = "4242424242424242"
DECLINED_MESSAGE = "Card declined"


@dataclass(frozen=True)
class ChargeResult:
    ok: bool
    reason: str | None = None


def _digits(value) -> str:
    return re.sub(r"[\s-]", "", str(value or ""))


def luhn_valid(number: str) -> bool:
    if not number.isdigit() or not 13 <= len(number) <= 19:
        return False
    total = 0
    for index, char in enumerate(reversed(number)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _expiry_in_future(value, today: date) -> bool:
    match = re.fullmatch(r"\s*(\d{1,2})\s*/\s*(\d{2}|\d{4})\s*", str(value or ""))
    if not match:
        return False
    month, year = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        return False
    if year < 100:
        year += 2000
    return (year, month) >= (today.year, today.month)  # valid until the end of the expiry month


def validate_card(details: dict | None) -> str:
    """Check the format of the demo card fields and return the card number digits (kept only in memory).
    Raises BusinessRuleError with a message that never repeats any of the values."""
    details = details or {}
    number = _digits(details.get("card_number"))
    if not luhn_valid(number):
        raise BusinessRuleError("Enter a valid card number. Use one of the test numbers shown.")
    expiry = str(details.get("card_expiry") or "")
    if not re.fullmatch(r"\s*\d{1,2}\s*/\s*(\d{2}|\d{4})\s*", expiry):
        raise BusinessRuleError("Enter the expiry date as MM/YY.")
    if not _expiry_in_future(expiry, local_now().date()):
        raise BusinessRuleError("This card has expired. Use a date in the future.")
    if not re.fullmatch(r"\d{3}", str(details.get("card_cvv") or "").strip()):
        raise BusinessRuleError("Enter the 3-digit security code (CVV).")
    return number


class FakeGateway:
    """charge() returns a ChargeResult; it never raises for a declined card (that is a normal result)."""

    def charge(self, method: str, amount_piasters: int, reference: str, details: dict | None = None) -> ChargeResult:
        if amount_piasters <= 0:
            return ChargeResult(False, "Invalid amount")
        if method == "demo_wallet":
            return ChargeResult(True)
        if method == "demo_card":
            number = validate_card(details)
            return ChargeResult(False, DECLINED_MESSAGE) if number == DECLINED_TEST_CARD else ChargeResult(True)
        raise ValueError(f"The gateway does not handle {method!r}.")  # cash is never charged


gateway = FakeGateway()
