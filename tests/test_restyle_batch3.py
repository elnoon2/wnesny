"""Restyle batch 3: chats list, chat page, notifications and the bell, and their read-only additions."""

import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import event

from app.extensions import db
from app.models import REPORT_REASONS, Notification, Report
from app.models.base import local_now, set_clock
from app.services import notification_service, safety_service
from tests.factories import make_message, make_request, make_review, make_completed_ride, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
CHANGED = ["chat/list.html", "chat/detail.html", "notifications/list.html", "base.html", "components/badges.html"]
CHAT_JS = ROOT / "app" / "static" / "js" / "chat.js"


def html(response, status=200) -> str:
    assert response.status_code == status
    return response.get_data(as_text=True)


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


def notify(user, type="new_message", link=None, text="New message from someone.", is_read=False, created_at=None):
    n = Notification(user_id=user.id, type=type, text=text, link=link, is_read=is_read,
                     created_at=created_at or local_now())
    db.session.add(n)
    db.session.flush()
    return n


def chat(driver=None, passenger=None, **ride):
    driver, passenger = driver or make_user(), passenger or make_user()
    req = make_request(make_ride(driver, **ride), passenger, status="accepted")
    return driver, passenger, req


def row(page: str, element_id: str) -> str:
    start = page.rindex("<li", 0, page.index(f'id="{element_id}"'))
    ends = [i for i in (page.find('<li class="wn-row', start + 1), page.find("</ul>", start)) if i != -1]
    return page[start:min(ends)]


def unread_count(user) -> int:
    return db.session.query(Notification).filter_by(user_id=user.id, is_read=False).count()


# ---- Chats list -----------------------------------------------------------------------------------------

def test_chats_list_shows_preview_time_route_and_status(app, client_for):
    driver, passenger, active = chat(origin="Dokki", destination="Smart Village")
    make_message(active, passenger, "See you at the gate at eight, I will wear a blue jacket")
    _, _, closed = chat(driver=driver, origin="Zamalek", status="cancelled")
    make_message(closed, driver, "Old message")
    db.session.commit()

    page = html(client_for(driver).get("/chats"))

    live = row(page, f"chat-row-{active.id}")
    assert "See you at the gate" in live and "wn-chatrow__preview" in live
    assert "Dokki to Smart Village" in live and "<time" in live and "wn-status--active" in live
    assert f'href="/requests/{active.id}/chat" class="stretched-link"' in live  # the whole row is the link
    old = row(page, f"chat-row-{closed.id}")
    assert "wn-row--quiet" in old and "wn-status--closed" in old and "Closed" in old
    assert "wn-row--quiet" not in live


def test_chats_list_empty_state(app, client_for):
    page = html(client_for(make_user()).get("/chats"))
    assert "No chats yet." in page and "A chat opens after a driver accepts a request." in page
    assert 'href="/rides" class="btn btn-primary"' in page


def test_unread_label_uses_only_my_own_exact_chat_link(app, client_for):
    driver, passenger, req = chat()
    _, _, other = chat(driver=driver)
    for _ in range(9):  # make a request id that shares a prefix with req's link, if any
        make_request(make_ride(make_user()), make_user())
    notify(driver, link=f"/requests/{req.id}/chat")
    notify(passenger, link=f"/requests/{other.id}/chat")          # someone else's notification
    notify(driver, link=f"/requests/{other.id}0/chat")            # a different link (prefix only)
    notify(driver, type="request_accepted", link=f"/requests/{other.id}/chat")  # another type
    db.session.commit()

    page = html(client_for(driver).get("/chats"))
    mine = row(page, f"chat-row-{req.id}")
    assert "data-unread" in mine and ">Unread</span>" in mine and "wn-chatrow--unread" in mine
    assert "data-unread" not in row(page, f"chat-row-{other.id}")
    assert "data-unread" not in html(client_for(passenger).get("/chats"))


def test_unread_links_is_one_query_and_only_mine(app):
    me, other = make_user(), make_user()
    notify(me, link="/requests/1/chat")
    notify(me, link="/requests/2/chat", is_read=True)
    notify(me, type="request_received", link="/requests/3/chat")
    notify(other, link="/requests/4/chat")
    db.session.commit()
    _ = me.id
    with recorded_sql() as statements:
        links = notification_service.unread_links(me, "new_message")
    assert links == {"/requests/1/chat"} and len(statements) == 1


def test_chats_list_query_count_does_not_grow(app, client_for):
    one, six = make_user(), make_user()
    make_message(chat(driver=one)[2], one, "hi")
    for i in range(6):
        d, p, req = chat(driver=six) if i % 2 else chat(passenger=six)
        make_message(req, p, "hello")
        other = p if i % 2 else d
    safety_service.block_user(six, other.id)  # a blocked pair is part of the same single query
    db.session.commit()
    clients = [client_for(one), client_for(six)]

    def count(c):
        db.session.remove()
        with recorded_sql() as statements:
            html(c.get("/chats"))
        return len(statements)

    assert count(clients[0]) == count(clients[1])


def test_blocked_chat_is_closed_everywhere(app, client_for):
    driver, passenger, req = chat()
    make_message(req, passenger, "before the block")
    db.session.commit()
    safety_service.block_user(driver, passenger.id)

    page = html(client_for(passenger).get("/chats"))
    assert "wn-status--closed" in row(page, f"chat-row-{req.id}")
    detail = html(client_for(passenger).get(f"/requests/{req.id}/chat"))
    assert 'id="chat-form"' not in detail and "This conversation is closed." in detail and "before the block" in detail


# ---- Opening the chat page marks its "new message" notifications read ---------------------------------

def test_opening_the_chat_page_marks_only_this_chats_notifications_read(app, client_for):
    driver, passenger, req = chat()
    _, _, other = chat(driver=driver)
    this_one = notify(driver, link=f"/requests/{req.id}/chat")
    other_chat = notify(driver, link=f"/requests/{other.id}/chat")
    other_type = notify(driver, type="request_received", link=f"/requests/{req.id}/chat")
    theirs = notify(passenger, link=f"/requests/{req.id}/chat")
    db.session.commit()
    c = client_for(driver)
    assert "3 unread notifications" in html(c.get("/chats"))

    page = html(c.get(f"/requests/{req.id}/chat"))

    assert "2 unread notifications" in page  # the bell in the same response already dropped
    db.session.expire_all()
    assert this_one.is_read is True
    assert other_chat.is_read is False and other_type.is_read is False and theirs.is_read is False
    assert "data-unread" not in row(html(c.get("/chats")), f"chat-row-{req.id}")
    assert "data-unread" in row(html(c.get("/chats")), f"chat-row-{other.id}")


def test_polling_never_marks_anything_read(app, client_for):
    driver, passenger, req = chat()
    n = notify(driver, link=f"/requests/{req.id}/chat")
    db.session.commit()
    assert client_for(driver).get(f"/requests/{req.id}/chat/messages").status_code == 200
    db.session.expire_all()
    assert n.is_read is False


def test_a_non_participant_gets_404_and_changes_nothing(app, client_for):
    driver, passenger, req = chat()
    stranger = make_user()
    n = notify(driver, link=f"/requests/{req.id}/chat")
    mine = notify(stranger, link=f"/requests/{req.id}/chat")
    db.session.commit()
    s = client_for(stranger)
    assert s.get(f"/requests/{req.id}/chat").status_code == 404
    assert s.get(f"/requests/{req.id}/chat/messages").status_code == 404
    db.session.expire_all()
    assert n.is_read is False and mine.is_read is False


# ---- Chat page ------------------------------------------------------------------------------------------

def test_chat_header_shows_name_rating_route_status_and_report_rule(app, client_for):
    driver, passenger, req = chat(origin="Header Origin")
    make_review(make_completed_ride(driver=driver)[0], make_user(), driver, rating=4)
    db.session.commit()

    page = html(client_for(passenger).get(f"/requests/{req.id}/chat"))
    assert f'<a href="/users/{driver.id}">{driver.name}</a>' in page and "4.0" in page
    assert "Header Origin" in page and "wn-route" in page and "wn-status--active" in page
    assert f'href="/users/{driver.id}/report"' in page and 'id="chat-actions"' in page  # under can_report

    # The existing rule: an open report already exists -> no Report (and no menu, which holds only Report).
    db.session.add(Report(reporter_id=passenger.id, reported_id=driver.id, reason=sorted(REPORT_REASONS)[0]))
    db.session.commit()
    page = html(client_for(passenger).get(f"/requests/{req.id}/chat"))
    assert 'id="chat-actions"' not in page
    # The driver's own view follows the same rule for the passenger, and shows the passenger's rating.
    driver_page = html(client_for(driver).get(f"/requests/{req.id}/chat"))
    assert 'id="chat-actions"' in driver_page and "No reviews yet" in driver_page


def test_closed_chat_has_no_composer_and_shows_the_notice(app, client_for):
    driver, passenger, req = chat(status="cancelled")
    make_message(req, passenger, "Readable history")
    db.session.commit()
    page = html(client_for(driver).get(f"/requests/{req.id}/chat"))
    assert 'id="chat-form"' not in page and 'id="chat-input"' not in page
    closed = page[page.index('id="chat-closed"'):page.index('id="chat-error"')]
    assert "hidden" not in closed.split(">")[0] and "This conversation is closed." in closed and "alert" in closed
    assert "Readable history" in page and 'data-active="false"' in page and "wn-status--closed" in page


def test_active_chat_has_a_labelled_composer(app, client_for):
    driver, passenger, req = chat()
    db.session.commit()
    page = html(client_for(driver).get(f"/requests/{req.id}/chat"))
    assert f'<label for="chat-input" class="visually-hidden">Message to {passenger.name}</label>' in page
    assert 'maxlength="1000"' in page and 'id="chat-send"' in page and 'id="chat-count"' in page
    assert re.search(r'id="chat-closed"\s+hidden', page)


def test_messages_render_as_text(app, client_for):
    driver, passenger, req = chat()
    long_word = "x" * 300
    make_message(req, passenger, '<script>alert("x")</script> "quoted" & \'single\'')
    make_message(req, passenger, long_word + "\nsecond line")
    db.session.commit()
    page = html(client_for(driver).get(f"/requests/{req.id}/chat"))
    assert '<script>alert("x")</script>' not in page
    assert '<div class="wn-msg__text">&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt; &#34;quoted&#34; &amp; &#39;single&#39;</div>' in page
    assert f'<div class="wn-msg__text">{long_word}\nsecond line</div>' in page
    css = (ROOT / "app" / "static" / "css" / "theme.css").read_text(encoding="utf-8")
    bubble = re.search(r"\.wn-msg\s*\{([^}]*)\}", css).group(1)
    assert "overflow-wrap: anywhere" in bubble and "pre-wrap" not in bubble


def test_sender_is_shown_by_a_text_label_and_grouped(app, client_for):
    driver, passenger, req = chat()
    day1 = datetime(2026, 11, 20, 9, 0)
    for minutes, sender, body in ((0, passenger, "one"), (1, passenger, "two"), (2, driver, "three"),
                                  (24 * 60, driver, "next day")):
        m = make_message(req, sender, body)
        m.created_at = day1 + timedelta(minutes=minutes)
    db.session.commit()

    page = html(client_for(driver).get(f"/requests/{req.id}/chat"))

    assert page.count('<span class="wn-chat__name">') == 1  # "one" and "two" form one group
    assert page.count('<span class="wn-chat__you">You</span>') == 2  # "three", then a new day
    assert re.findall(r'data-day="([0-9-]+)"', page) == ["2026-11-20", "2026-11-21"]
    assert page.index("Fri 20 Nov 2026") < page.index(">one<") < page.index("Sat 21 Nov 2026") < page.index(">next day<")
    assert 'class="wn-msg wn-msg--mine"' in page  # side too, not only colour


def test_instant_chat_links_back_by_role(app, client_for):
    driver, passenger, req = chat(mode="instant")
    db.session.commit()
    assert 'href="/instant/drive">Back to Drive now' in html(client_for(driver).get(f"/requests/{req.id}/chat"))
    assert 'href="/instant/ride">Back to Ride now' in html(client_for(passenger).get(f"/requests/{req.id}/chat"))
    _, _, scheduled = chat()
    db.session.commit()
    assert "Back to" not in html(client_for(scheduled.passenger).get(f"/requests/{scheduled.id}/chat"))


def test_chat_js_keeps_the_rules():
    js = CHAT_JS.read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js
    assert "textContent" in js and '"X-CSRFToken": csrfToken' in js
    assert "POLL_MS = 3000" in js and "visibilitychange" in js and "beforeunload" in js
    assert "event.shiftKey" in js and "sendButton.disabled = true" in js and "COUNT_FROM" in js


# ---- Notifications --------------------------------------------------------------------------------------

def test_notifications_group_into_today_and_earlier_around_midnight(app, client_for):
    me = make_user()
    notify(me, text="Late yesterday", created_at=datetime(2026, 11, 21, 23, 59), type="ride_completed")
    notify(me, text="Just after midnight", created_at=datetime(2026, 11, 22, 0, 1), type="review_received")
    db.session.commit()
    c = client_for(me)
    try:
        set_clock(lambda: datetime(2026, 11, 22, 0, 5))
        page = html(c.get("/notifications"))
        today = page[page.index('data-group="today"'):page.index('data-group="earlier"')]
        earlier = page[page.index('data-group="earlier"'):]
        assert "Just after midnight" in today and "Late yesterday" in earlier

        set_clock(lambda: datetime(2026, 11, 21, 23, 59, 30))  # 30 s before midnight: only 23:59 is "today"
        page = html(c.get("/notifications"))
        today = page[page.index('data-group="today"'):page.index('data-group="earlier"')]
        assert "Late yesterday" in today and "Just after midnight" not in today

        set_clock(lambda: datetime(2026, 11, 23, 0, 0))
        page = html(c.get("/notifications"))
        assert 'data-group="today"' not in page and "Just after midnight" in page
    finally:
        set_clock(None)


def test_unread_rows_carry_the_unread_text_and_type_icons(app, client_for):
    me = make_user()
    unread = notify(me, text="Unread message", link="/chats")
    read = notify(me, text="Old request", type="request_received", is_read=True)
    other = notify(me, text="Something else", type="test", is_read=True)
    db.session.commit()
    page = html(client_for(me).get("/notifications"))
    u = row(page, f"notification-{unread.id}")
    assert "Unread: </span>Unread message" in u and "data-unread-dot" in u and "wn-notif--unread" in u
    assert 'aria-label="Chat"' in u
    r = row(page, f"notification-{read.id}")
    assert "Unread" not in r and 'aria-label="Request"' in r
    assert "<svg" not in row(page, f"notification-{other.id}")  # no icon for an unknown type
    assert page.count('name="csrf_token"') >= 3


def test_opening_marks_read_and_never_follows_an_unsafe_link(app, client_for):
    me = make_user()
    safe = notify(me, link="/rides/1")
    unsafe = [notify(me, link=link) for link in ("https://evil.example/x", "//evil.example", "javascript:alert(1)")]
    db.session.commit()
    c = client_for(me)
    response = c.post(f"/notifications/{safe.id}/open", data={"csrf_token": c.csrf_token})
    assert response.status_code == 302 and response.headers["Location"] == "/rides/1"
    for n in unsafe:
        response = c.post(f"/notifications/{n.id}/open", data={"csrf_token": c.csrf_token})
        assert response.headers["Location"] == "/notifications"
    db.session.expire_all()
    assert all(n.is_read for n in [safe, *unsafe])


def test_mark_all_as_read_only_with_unread_items(app, client_for):
    me = make_user()
    notify(me, is_read=True)
    db.session.commit()
    c = client_for(me)
    assert "Mark all as read" not in html(c.get("/notifications"))
    notify(me)
    db.session.commit()
    assert "Mark all as read" in html(c.get("/notifications"))


def test_notifications_empty_state(app, client_for):
    page = html(client_for(make_user()).get("/notifications"))
    assert "No notifications yet." in page and "Updates about your rides and requests will appear here." in page


def test_bell_badge_has_accessible_text_and_disappears_at_zero(app, client_for):
    me = make_user()
    notify(me)
    db.session.commit()
    c = client_for(me)
    page = html(c.get("/"))
    assert '<span class="visually-hidden">, 1 unread notification</span>' in page
    assert '<span class="visually-hidden">Notifications</span>' in page
    notify(me)
    notify(me)
    db.session.commit()
    assert ", 3 unread notifications</span>" in html(c.get("/"))
    notification_service.mark_all_read(me)
    page = html(c.get("/"))
    assert 'id="unread-count"' not in page and "unread notification" not in page


# ---- Templates ------------------------------------------------------------------------------------------

def test_changed_templates_have_no_emoji_and_only_sprite_icons():
    sprite = (ROOT / "app" / "static" / "icons" / "tabler-sprite.svg").read_text(encoding="utf-8")
    symbols = set(re.findall(r'<symbol[^>]*id="([^"]+)"', sprite))
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐←-⇿★☆]")
    for name in CHANGED:
        text = (TEMPLATES / name).read_text(encoding="utf-8")
        assert not emoji.search(text), name
        used = set(re.findall(r"""(?:icon\(|glyph=)\s*['"]([a-z0-9-]+)['"]""", text))
        used |= set(re.findall(r"""\(\s*'([a-z0-9-]+)',\s*'[A-Z][a-z]+'\)""", text))  # STATUS / TYPE_ICON tables
        assert used <= symbols, (name, used - symbols)
        body = re.sub(r"{% block title %}.*?{% endblock %}", "", text)
        assert "·" not in body, name
