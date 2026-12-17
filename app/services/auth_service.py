"""Registration and login rules."""

import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import User
from app.models.base import local_now
from app.services import gender_service
from app.services.validation import clean_conversation_preference, clean_name

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128   # hashing a huge password is slow: refuse it before it costs CPU (DoS)
EMAIL_MAX_LENGTH = 255
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Checked when the email is unknown, so a missing account takes as long as a wrong password.
_DUMMY_HASH = generate_password_hash("timing-equaliser")

DUPLICATE_EMAIL_MESSAGE = "An account with this email already exists."
INVALID_LOGIN_MESSAGE = "Incorrect email or password."


def normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


def register_user(name: str, email: str, password: str, conversation_preference: str,
                  accepted_terms: bool = False, gender: str | None = None) -> User:
    name = clean_name(name)
    email = normalize_email(email)
    if len(email) > EMAIL_MAX_LENGTH or not _EMAIL_PATTERN.match(email):
        raise BusinessRuleError("Please enter a valid email address.")
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise BusinessRuleError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise BusinessRuleError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.")
    conversation_preference = clean_conversation_preference(conversation_preference)
    gender = gender_service.clean_gender(gender)
    if not accepted_terms:
        raise BusinessRuleError("Please confirm that you are 18 or older and agree to the Terms and Privacy Policy.")

    if db.session.scalar(select(User.id).where(User.email == email)) is not None:
        raise BusinessRuleError(DUPLICATE_EMAIL_MESSAGE)

    user = User(
        name=name,
        email=email,
        password_hash=generate_password_hash(password),
        conversation_preference=conversation_preference,
        gender=gender,
        terms_accepted_at=local_now(),
    )
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        # Another registration with the same email won the race.
        db.session.rollback()
        raise BusinessRuleError(DUPLICATE_EMAIL_MESSAGE) from None
    return user


def authenticate(email: str, password: str) -> User:
    if len(password or "") > MAX_PASSWORD_LENGTH:
        raise BusinessRuleError(INVALID_LOGIN_MESSAGE)
    user = db.session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        raise BusinessRuleError(INVALID_LOGIN_MESSAGE)
    if not check_password_hash(user.password_hash, password or ""):
        raise BusinessRuleError(INVALID_LOGIN_MESSAGE)
    return user
