from datetime import timedelta

import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Message, Notification
from app.models.base import local_now
from app.services import chat_service, links, notification_service, request_service, ride_service
from app.services.chat_service import ChatNotFound
from tests.factories import start_trip, make_message, make_request, make_ride, make_user


@pytest.fixture
def chat(app):
    """An active chat: an open ride with an accepted request."""
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    ride = make_ride(driver)
    request = make_request(ride, passenger, status="accepted")
    db.session.commit()
    return request, driver, passenger


def unread_new_message_notifications(user):
    return db.session.scalars(select(Notification).where(
        Notification.user_id == user.id, Notification.type == "new_message", Notification.is_read.is_(False)
    )).all()


# Which requests have a chat


@pytest.mark.parametrize("status", ["pending", "rejected", "cancelled"])
def test_request_that_was_never_accepted_has_no_chat(app, status):
    driver, passenger = make_user(), make_user()
    request = make_request(make_ride(driver), passenger, status=status)

    for user in (driver, passenger):
        with pytest.raises(ChatNotFound, match="Chat not found."):
            chat_service.get_chat(request.id, user)
    assert chat_service.chat_exists(request) is False


def test_accepted_request_has_chat_for_both_participants(chat):
    request, driver, passenger = chat

    assert chat_service.get_chat(request.id, driver) == request
    assert chat_service.get_chat(request.id, passenger) == request
    assert chat_service.is_chat_active(request) is True


def test_third_user_cannot_read_or_send(chat):
    request, _, _ = chat
    stranger = make_user()

    with pytest.raises(ChatNotFound):
        chat_service.get_chat(request.id, stranger)
    with pytest.raises(ChatNotFound):
        chat_service.list_messages(request.id, stranger)
    with pytest.raises(ChatNotFound):
        chat_service.send_message(request.id, stranger, "hi")
    assert db.session.query(Message).count() == 0


def test_missing_request_has_no_chat(app):
    with pytest.raises(ChatNotFound):
        chat_service.get_chat(9999, make_user())


def test_chat_not_found_is_a_business_rule_error(app):
    assert issubclass(ChatNotFound, BusinessRuleError)


# Sending


def test_participants_can_send_and_read_in_order(chat):
    request, driver, passenger = chat

    first = chat_service.send_message(request.id, passenger, "  Hi, where should I wait?  ")
    second = chat_service.send_message(request.id, driver, "At the main gate.")

    assert first.body == "Hi, where should I wait?"
    assert chat_service.list_messages(request.id, driver) == [first, second]
    assert chat_service.list_messages(request.id, passenger) == [first, second]


@pytest.mark.parametrize("body", ["", "   ", "\n\t", None])
def test_empty_message_is_rejected(chat, body):
    request, _, passenger = chat

    with pytest.raises(BusinessRuleError, match="Message cannot be empty."):
        chat_service.send_message(request.id, passenger, body)
    assert db.session.query(Message).count() == 0


def test_too_long_message_is_rejected(chat):
    request, _, passenger = chat

    with pytest.raises(BusinessRuleError, match="at most 1000 characters"):
        chat_service.send_message(request.id, passenger, "x" * 1001)
    assert db.session.query(Message).count() == 0


def test_message_of_exactly_1000_characters_is_allowed(chat):
    request, _, passenger = chat

    assert len(chat_service.send_message(request.id, passenger, "x" * 1000).body) == 1000


# Closed chats


def test_no_messages_after_ride_is_cancelled_but_history_is_readable(chat):
    request, driver, passenger = chat
    hello = chat_service.send_message(request.id, passenger, "Hello")
    ride_service.cancel_ride(request.ride_id, driver)

    for user in (driver, passenger):
        with pytest.raises(BusinessRuleError, match="This conversation is closed."):
            chat_service.send_message(request.id, user, "Still there?")
        assert chat_service.list_messages(request.id, user) == [hello]
    assert chat_service.is_chat_active(request) is False


def test_no_messages_after_ride_is_completed_but_history_is_readable(chat):
    request, driver, passenger = chat
    hello = chat_service.send_message(request.id, driver, "See you tomorrow")
    start_trip(request.ride_id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(request.ride_id, driver)

    with pytest.raises(BusinessRuleError, match="This conversation is closed."):
        chat_service.send_message(request.id, passenger, "Thanks!")
    assert chat_service.list_messages(request.id, passenger) == [hello]


def test_no_messages_after_request_is_cancelled_but_history_is_readable(chat):
    request, driver, passenger = chat
    hello = chat_service.send_message(request.id, passenger, "Hello")
    request_service.cancel_request(request.id, passenger)

    with pytest.raises(BusinessRuleError, match="This conversation is closed."):
        chat_service.send_message(request.id, driver, "Why?")
    assert chat_service.list_messages(request.id, driver) == [hello]
    assert chat_service.list_messages(request.id, passenger) == [hello]


def test_cancelled_request_without_messages_has_no_chat(chat):
    request, _, passenger = chat
    request_service.cancel_request(request.id, passenger)

    with pytest.raises(ChatNotFound):
        chat_service.get_chat(request.id, passenger)


# Notifications for new messages


def test_sending_notifies_the_other_person_with_chat_link(chat):
    request, driver, passenger = chat

    chat_service.send_message(request.id, passenger, "Hi")

    [notification] = unread_new_message_notifications(driver)
    assert notification.link == links.chat(request.id)
    assert "Passenger Pat" in notification.text
    assert unread_new_message_notifications(passenger) == []


def test_second_message_does_not_duplicate_unread_notification(chat):
    request, driver, passenger = chat

    chat_service.send_message(request.id, passenger, "Hi")
    chat_service.send_message(request.id, passenger, "Are you there?")

    assert len(unread_new_message_notifications(driver)) == 1
    assert db.session.query(Message).count() == 2


def test_new_notification_after_previous_one_was_read(chat):
    request, driver, passenger = chat
    chat_service.send_message(request.id, passenger, "Hi")
    notification_service.mark_all_read(driver)

    chat_service.send_message(request.id, passenger, "Hello again")

    assert len(unread_new_message_notifications(driver)) == 1
    assert db.session.query(Notification).filter_by(user_id=driver.id, type="new_message").count() == 2


def test_failed_send_saves_neither_message_nor_notification(chat, monkeypatch):
    request, driver, passenger = chat

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(notification_service, "create_notification", broken)
    with pytest.raises(RuntimeError):
        chat_service.send_message(request.id, passenger, "Hi")
    monkeypatch.undo()

    assert db.session.query(Message).count() == 0
    assert db.session.query(Notification).count() == 0


# Polling


def test_after_id_returns_only_newer_messages(chat):
    request, driver, passenger = chat
    m1 = make_message(request, passenger, "one")
    m2 = make_message(request, driver, "two")
    m3 = make_message(request, passenger, "three")

    assert chat_service.list_messages(request.id, driver, after_id=m1.id) == [m2, m3]
    assert chat_service.list_messages(request.id, driver, after_id=m3.id) == []
    assert chat_service.list_messages(request.id, driver, after_id=None) == [m1, m2, m3]


def test_after_id_does_not_leak_other_chats(chat):
    request, driver, passenger = chat
    other_request = make_request(make_ride(make_user()), make_user(), status="accepted")
    make_message(other_request, other_request.passenger, "secret")

    assert chat_service.list_messages(request.id, driver, after_id=0) == []


# Listing chats


def test_list_my_chats_newest_activity_first_with_preview_and_status(app):
    me = make_user()
    old_chat = make_request(make_ride(make_user(name="Old Driver")), me, status="accepted")
    make_message(old_chat, me, "old message").created_at = local_now() - timedelta(days=2)
    my_ride = make_ride(me)
    new_chat = make_request(my_ride, make_user(name="New Passenger"), status="accepted")
    make_message(new_chat, new_chat.passenger, "x" * 200).created_at = local_now()
    closed_ride = make_ride(make_user(name="Closed Driver"), status="cancelled")
    closed_chat = make_request(closed_ride, me, status="accepted")
    make_message(closed_chat, me, "before cancel").created_at = local_now() - timedelta(days=1)
    make_request(make_ride(make_user()), me, status="pending")  # never accepted: no chat
    make_request(make_ride(make_user()), make_user(), status="accepted")  # not mine
    db.session.commit()

    chats = chat_service.list_my_chats(me)

    assert [c.request for c in chats] == [new_chat, closed_chat, old_chat]
    assert [c.other_person.name for c in chats] == ["New Passenger", "Closed Driver", "Old Driver"]
    assert [c.is_active for c in chats] == [True, False, True]
    assert chats[0].preview.endswith("…") and len(chats[0].preview) == chat_service.PREVIEW_LENGTH
    assert chats[2].preview == "old message"
    assert "→" in chats[0].route


def test_list_my_chats_includes_accepted_chat_without_messages(chat):
    request, driver, _ = chat

    [summary] = chat_service.list_my_chats(driver)
    assert summary.request == request
    assert summary.last_message is None
    assert summary.preview == "No messages yet."
