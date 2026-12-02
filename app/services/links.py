"""Relative URLs stored in notifications.

Services run outside web requests too (CLI, tests), where Flask's url_for cannot build URLs,
so the few paths notifications point to are defined here, in one place. Keep them in sync with the routes.
"""


def ride(ride_id: int) -> str:
    return f"/rides/{ride_id}"


def chat(request_id: int) -> str:
    return f"/requests/{request_id}/chat"


def user(user_id: int) -> str:
    return f"/users/{user_id}"


def payment(payment_id: int) -> str:
    return f"/payments/{payment_id}"


def pay(request_id: int) -> str:
    return f"/requests/{request_id}/pay"


def confirm_cash(payment_id: int) -> str:
    return f"/payments/{payment_id}/confirm-cash"


def review(ride_id: int) -> str:
    return f"/rides/{ride_id}/review"


INCOMING_REQUESTS = "/requests/incoming"
MY_REQUESTS = "/requests/mine"
INSTANT_DRIVE = "/instant/drive"
INSTANT_RIDE = "/instant/ride"
