"""Minimal CSRF protection: one random token per session, checked on every unsafe request.

Forms include it with:  <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
JavaScript can send it in the X-CSRFToken header instead.
"""

import hmac
import secrets

from flask import Flask, abort, request, session

SESSION_KEY = "_csrf_token"
FORM_FIELD = "csrf_token"
HEADER = "X-CSRFToken"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def generate_csrf_token() -> str:
    token = session.get(SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[SESSION_KEY] = token
    return token


def validate_csrf() -> None:
    if request.method in SAFE_METHODS:
        return
    expected = session.get(SESSION_KEY)
    submitted = request.form.get(FORM_FIELD) or request.headers.get(HEADER)
    if not expected or not submitted or not hmac.compare_digest(expected, submitted):
        abort(400, description="This form has expired or is invalid. Please refresh the page and try again.")


def init_csrf(app: Flask) -> None:
    app.before_request(validate_csrf)
    app.jinja_env.globals["csrf_token"] = generate_csrf_token
