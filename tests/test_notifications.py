import pytest
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification
from app.services import links, notification_service, request_service, ride_service
from tests.factories import start_trip, make_request, make_ride, make_user


def add_notification(user, text="Something happened", link="/rides/1", is_read=False):
    n = notification_service.create_notification(user.id, "test", text, link=link)
    n.is_read = is_read
    db.session.commit()
    return n


def is_read(notification) -> bool:
    db.session.expire_all()
    return db.session.get(Notification, notification.id).is_read


# Service


def test_create_notification_stores_link(app):
    user = make_user()

    n = notification_service.create_notification(user.id, "test", "hi", link="/rides/5")
    db.session.commit()

    assert n.link == "/rides/5"
    assert notification_service.create_notification(user.id, "test", "no link").link is None


def test_unread_count_is_correct_and_goes_down_after_reading(app):
    user, other = make_user(), make_user()
    first, second = add_notification(user), add_notification(user)
    add_notification(user, is_read=True)
    add_notification(other)

    assert notification_service.count_unread(user) == 2
    notification_service.mark_read(first.id, user)
    assert notification_service.count_unread(user) == 1
    notification_service.open_notification(second.id, user)
    assert notification_service.count_unread(user) == 0
    assert notification_service.count_unread(other) == 1


def test_mark_all_read_only_affects_my_notifications(app):
    user, other = make_user(), make_user()
    add_notification(user)
    add_notification(user)
    theirs = add_notification(other)

    assert notification_service.mark_all_read(user) == 2
    assert notification_service.count_unread(user) == 0
    assert is_read(theirs) is False


def test_only_owner_can_mark_read_or_open(app):
    owner, intruder = make_user(), make_user()
    n = add_notification(owner)

    with pytest.raises(BusinessRuleError, match="Notification not found."):
        notification_service.mark_read(n.id, intruder)
    with pytest.raises(BusinessRuleError, match="Notification not found."):
        notification_service.open_notification(n.id, intruder)
    assert is_read(n) is False


def test_open_notification_marks_read_and_returns_link(app):
    user = make_user()
    n = add_notification(user, link="/requests/mine")

    assert notification_service.open_notification(n.id, user) == "/requests/mine"
    assert is_read(n) is True


def test_list_notifications_newest_first_and_only_mine(app):
    user = make_user()
    older = add_notification(user, text="older")
    newer = add_notification(user, text="newer")
    add_notification(make_user(), text="not mine")

    assert notification_service.list_notifications(user) == [newer, older]


# Links from existing events


def test_events_create_notifications_with_sensible_links(app):
    driver, passenger, other = make_user(), make_user(), make_user()
    ride = make_ride(driver)
    db.session.commit()

    req = request_service.create_request(ride.id, passenger)
    other_req = request_service.create_request(ride.id, other)
    request_service.accept_request(req.id, driver)
    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(ride.id, driver)

    def link_of(user, type_):
        return db.session.scalar(select(Notification.link).where(Notification.user_id == user.id, Notification.type == type_))

    assert link_of(driver, "request_received") == links.INCOMING_REQUESTS
    assert link_of(passenger, "request_accepted") == links.chat(req.id)
    assert link_of(other, "request_rejected") == links.MY_REQUESTS
    # Completing links both people to the post-trip review form.
    assert link_of(passenger, "ride_completed") == links.review(ride.id)
    assert link_of(driver, "ride_completed") == links.review(ride.id)
    assert other_req.status == "rejected"


def test_cancel_events_have_links(app):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    req = make_request(ride, passenger, status="accepted")
    db.session.commit()

    request_service.cancel_request(req.id, passenger)
    assert db.session.scalar(select(Notification.link).where(Notification.type == "request_cancelled")) == links.INCOMING_REQUESTS

    ride2 = make_ride(driver)
    make_request(ride2, make_user(), status="accepted")
    db.session.commit()
    ride_service.cancel_ride(ride2.id, driver)
    assert db.session.scalar(select(Notification.link).where(Notification.type == "ride_cancelled")) == links.ride(ride2.id)


def test_complete_ride_notifies_accepted_passenger(app):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    make_request(ride, passenger, status="accepted")
    db.session.commit()

    start_trip(ride.id, driver)  # en route, arrived, started with the PIN
    ride_service.complete_ride(ride.id, driver)

    # Every trip stage notifies the passenger; completing invites a review.
    types = [n.type for n in db.session.scalars(select(Notification).where(Notification.user_id == passenger.id)
                                                .order_by(Notification.id))]
    assert types == ["trip_en_route", "trip_arrived", "trip_started", "ride_completed"]


# Routes


@pytest.mark.parametrize("url", ["/notifications"])
def test_notifications_page_requires_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


@pytest.mark.parametrize("url", ["/notifications/1/open", "/notifications/read-all"])
def test_notification_actions_require_login(client, csrf_post, url):
    assert csrf_post(url).status_code == 302


def test_page_lists_newest_first_with_unread_highlighted(app, client_for):
    user = make_user()
    add_notification(user, text="Read one", is_read=True)
    add_notification(user, text="Unread one")

    html = client_for(user).get("/notifications").get_data(as_text=True)

    assert html.index("Unread one") < html.index("Read one")
    assert html.count("wn-notif--unread") == 1 and html.count("Unread: ") == 1  # batch 3 unread marker
    assert "Mark all as read" in html


def test_page_empty_state(app, client_for):
    assert "No notifications yet." in client_for(make_user()).get("/notifications").get_data(as_text=True)


def test_open_redirects_to_safe_link_and_marks_read(app, client_for):
    user = make_user()
    n = add_notification(user, link="/requests/mine")
    c = client_for(user)

    response = c.post(f"/notifications/{n.id}/open", data={"csrf_token": c.csrf_token})

    assert response.status_code == 302
    assert response.headers["Location"] == "/requests/mine"
    assert is_read(n) is True


@pytest.mark.parametrize("link", ["https://evil.com", "//evil.com", "/\\evil.com", "javascript:alert(1)", None, ""])
def test_open_never_redirects_to_unsafe_or_missing_link(app, client_for, link):
    user = make_user()
    n = add_notification(user, link=link)
    c = client_for(user)

    response = c.post(f"/notifications/{n.id}/open", data={"csrf_token": c.csrf_token})

    assert response.headers["Location"] == "/notifications"
    assert is_read(n) is True


def test_cannot_open_someone_elses_notification(app, client_for):
    owner = make_user()
    n = add_notification(owner, link="/rides/1")
    intruder = client_for(make_user())

    response = intruder.post(f"/notifications/{n.id}/open", data={"csrf_token": intruder.csrf_token}, follow_redirects=True)

    assert response.request.path == "/notifications"
    assert "Notification not found." in response.get_data(as_text=True)
    assert is_read(n) is False


def test_read_all_route(app, client_for):
    user = make_user()
    add_notification(user)
    add_notification(user)
    c = client_for(user)

    response = c.post("/notifications/read-all", data={"csrf_token": c.csrf_token}, follow_redirects=True)

    assert "Marked 2 notifications as read." in response.get_data(as_text=True)
    assert notification_service.count_unread(user) == 0


@pytest.mark.parametrize("url_template", ["/notifications/{id}/open", "/notifications/read-all"])
def test_post_without_csrf_token_is_rejected(app, client_for, url_template):
    user = make_user()
    n = add_notification(user)

    response = client_for(user).post(url_template.format(id=n.id))

    assert response.status_code == 400
    assert is_read(n) is False


# Navbar badge


def test_navbar_badge_shows_unread_count_and_disappears_at_zero(app, client_for):
    user = make_user()
    add_notification(user)
    add_notification(user)
    c = client_for(user)

    html = c.get("/").get_data(as_text=True)
    assert 'id="unread-count"><span aria-hidden="true">2</span>' in html and "2 unread notifications" in html
    assert 'href="/chats"' in html and 'href="/notifications"' in html

    notification_service.mark_all_read(user)
    html = c.get("/").get_data(as_text=True)
    assert 'id="unread-count"' not in html


def test_navbar_hides_chats_and_notifications_when_logged_out(client):
    html = client.get("/").get_data(as_text=True)

    assert 'href="/chats"' not in html
    assert 'href="/notifications"' not in html
