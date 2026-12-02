import pytest

from app.extensions import db
from app.models import Message
from app.services import ride_service
from tests.factories import start_trip, make_message, make_request, make_ride, make_user


@pytest.fixture
def chat(app):
    driver, passenger = make_user(name="Driver Dina"), make_user(name="Passenger Pat")
    ride = make_ride(driver, origin="Sheikh Zayed", destination="Badya University")
    request = make_request(ride, passenger, status="accepted")
    db.session.commit()
    return request, driver, passenger


def send(client, request_id, body):
    return client.post(f"/requests/{request_id}/chat/messages", json={"body": body},
                       headers={"X-CSRFToken": client.csrf_token})


# Access


@pytest.mark.parametrize("url", ["/chats", "/requests/1/chat", "/requests/1/chat/messages"])
def test_pages_require_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_send_requires_login(client, csrf_post):
    response = csrf_post("/requests/1/chat/messages", {"body": "hi"})

    assert response.status_code == 302


def test_participants_can_open_chat_page(chat, client_for):
    request, driver, passenger = chat

    driver_html = client_for(driver).get(f"/requests/{request.id}/chat").get_data(as_text=True)
    passenger_html = client_for(passenger).get(f"/requests/{request.id}/chat").get_data(as_text=True)

    assert "Passenger Pat" in driver_html and "Sheikh Zayed" in driver_html
    assert "Driver Dina" in passenger_html
    assert 'id="chat-form"' in driver_html
    assert "js/chat.js" in driver_html


def test_third_user_gets_404_everywhere(chat, client_for):
    request, _, _ = chat
    stranger = client_for(make_user())

    assert stranger.get(f"/requests/{request.id}/chat").status_code == 404
    assert stranger.get(f"/requests/{request.id}/chat/messages").status_code == 404
    assert send(stranger, request.id, "hi").status_code == 404
    assert db.session.query(Message).count() == 0


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_never_accepted_request_chat_is_404(app, client_for, status):
    driver, passenger = make_user(), make_user()
    request = make_request(make_ride(driver), passenger, status=status)
    db.session.commit()

    assert client_for(driver).get(f"/requests/{request.id}/chat").status_code == 404
    assert client_for(passenger).get(f"/requests/{request.id}/chat").status_code == 404


def test_missing_chat_is_404(app, client_for):
    assert client_for(make_user()).get("/requests/12345/chat").status_code == 404


# Sending through the JSON API


def test_send_returns_message_json(chat, client_for):
    request, _, passenger = chat

    response = send(client_for(passenger), request.id, "  On my way  ")

    assert response.status_code == 201
    data = response.get_json()
    assert data["body"] == "On my way"
    assert data["sender_name"] == "Passenger Pat"
    assert data["mine"] is True
    assert isinstance(data["id"], int) and data["created_at"]


@pytest.mark.parametrize(("body", "error"), [("   ", "Message cannot be empty."), ("x" * 1001, "at most 1000 characters")])
def test_invalid_message_returns_json_error(chat, client_for, body, error):
    request, _, passenger = chat

    response = send(client_for(passenger), request.id, body)

    assert response.status_code == 400
    assert error in response.get_json()["error"]
    assert db.session.query(Message).count() == 0


def test_send_after_ride_cancelled_returns_closed_error(chat, client_for):
    request, driver, passenger = chat
    make_message(request, passenger, "earlier message")
    ride_service.cancel_ride(request.ride_id, driver)

    response = send(client_for(passenger), request.id, "hello?")

    assert response.status_code == 400
    assert response.get_json() == {"error": "This conversation is closed."}


def test_send_form_post_also_works(chat, client_for):
    request, driver, _ = chat
    c = client_for(driver)

    response = c.post(f"/requests/{request.id}/chat/messages", data={"body": "via form", "csrf_token": c.csrf_token})

    assert response.status_code == 201


@pytest.mark.parametrize("headers", [{}, {"X-CSRFToken": "forged"}])
def test_send_without_valid_csrf_token_is_rejected(chat, client_for, headers):
    request, _, passenger = chat

    response = client_for(passenger).post(f"/requests/{request.id}/chat/messages", json={"body": "hi"}, headers=headers)

    assert response.status_code == 400
    assert db.session.query(Message).count() == 0


# Polling


def test_poll_after_returns_only_newer_messages_with_mine_flag(chat, client_for):
    request, driver, passenger = chat
    m1 = make_message(request, passenger, "one")
    make_message(request, driver, "two")
    make_message(request, passenger, "three")
    db.session.commit()

    response = client_for(driver).get(f"/requests/{request.id}/chat/messages?after={m1.id}")

    data = response.get_json()
    assert [m["body"] for m in data] == ["two", "three"]
    assert [m["mine"] for m in data] == [True, False]
    assert response.headers["X-Chat-Active"] == "true"


def test_poll_without_after_returns_all_and_bad_after_is_ignored(chat, client_for):
    request, _, passenger = chat
    make_message(request, passenger, "one")
    make_message(request, passenger, "two")
    db.session.commit()
    c = client_for(passenger)

    assert len(c.get(f"/requests/{request.id}/chat/messages").get_json()) == 2
    assert len(c.get(f"/requests/{request.id}/chat/messages?after=abc").get_json()) == 2


def test_poll_reports_inactive_chat(chat, client_for):
    request, driver, _ = chat
    start_trip(request.ride_id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(request.ride_id, driver)

    response = client_for(driver).get(f"/requests/{request.id}/chat/messages?after=0")

    assert response.headers["X-Chat-Active"] == "false"


# Page rendering and XSS


def test_script_message_is_stored_as_text_and_not_rendered_as_html(chat, client_for):
    request, driver, passenger = chat
    payload = '<script>alert("x")</script><img src=x onerror=alert(1)>'

    send(client_for(passenger), request.id, payload)

    assert db.session.query(Message).one().body == payload
    html = client_for(driver).get(f"/requests/{request.id}/chat").get_data(as_text=True)
    assert payload not in html
    assert '<script>alert("x")</script>' not in html
    assert "&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;" in html
    # The JSON API returns it as data; the page script inserts it with textContent.
    polled = client_for(driver).get(f"/requests/{request.id}/chat/messages").get_json()
    assert polled[0]["body"] == payload


def test_chat_js_never_uses_inner_html(app):
    with app.open_resource("static/js/chat.js") as f:
        source = f.read().decode("utf-8")

    assert "textContent" in source
    assert "innerHTML" not in source.replace("never innerHTML", "")


def test_closed_chat_page_hides_send_box_and_shows_notice(chat, client_for):
    request, driver, passenger = chat
    make_message(request, passenger, "Old but readable")
    ride_service.cancel_ride(request.ride_id, driver)

    html = client_for(passenger).get(f"/requests/{request.id}/chat").get_data(as_text=True)

    assert "Old but readable" in html
    assert 'id="chat-form"' not in html
    assert 'data-active="false"' in html
    assert "This conversation is closed" in html


# Chat list and "Open chat" buttons


def test_chats_page_lists_my_conversations(chat, client_for):
    request, driver, passenger = chat
    make_message(request, passenger, "See you at 8")
    db.session.commit()

    html = client_for(driver).get("/chats").get_data(as_text=True)

    assert "Passenger Pat" in html and "See you at 8" in html and "Active" in html
    assert f"/requests/{request.id}/chat" in html


def test_chats_page_empty_state(app, client_for):
    assert "No chats yet." in client_for(make_user()).get("/chats").get_data(as_text=True)


def test_open_chat_button_on_ride_page_for_participants_only(chat, client_for):
    request, driver, passenger = chat
    link = f'href="/requests/{request.id}/chat"'

    assert link in client_for(driver).get(f"/rides/{request.ride_id}").get_data(as_text=True)
    assert link in client_for(passenger).get(f"/rides/{request.ride_id}").get_data(as_text=True)
    assert link not in client_for(make_user()).get(f"/rides/{request.ride_id}").get_data(as_text=True)


def test_open_chat_button_on_request_pages(chat, client_for):
    request, driver, passenger = chat
    link = f'href="/requests/{request.id}/chat"'

    assert link in client_for(driver).get("/requests/incoming").get_data(as_text=True)
    assert link in client_for(passenger).get("/requests/mine").get_data(as_text=True)


def test_no_open_chat_button_for_pending_request(app, client_for):
    driver, passenger = make_user(), make_user()
    request = make_request(make_ride(driver), passenger)
    db.session.commit()

    assert f"/requests/{request.id}/chat" not in client_for(driver).get("/requests/incoming").get_data(as_text=True)
    assert f"/requests/{request.id}/chat" not in client_for(passenger).get("/requests/mine").get_data(as_text=True)
