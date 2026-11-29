import re

import pytest

from app.extensions import db
from app.models import Block, Notification, Report, User
from tests.conftest import PASSWORD
from tests.factories import make_message, make_request, make_ride, make_user


def html(response) -> str:
    return response.get_data(as_text=True)


def post(client, url, data=None, **kwargs):
    data = dict(data or {}, csrf_token=client.csrf_token)
    return client.post(url, data=data, **kwargs)


# ---- Access and CSRF ------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["/users/1/report", "/blocks"])
def test_pages_need_login(client, url):
    response = client.get(url)

    assert response.status_code == 302 and response.headers["Location"].startswith("/login")


@pytest.mark.parametrize("url", ["/users/1/report", "/users/1/block", "/users/1/unblock"])
def test_actions_need_login(client, csrf_post, url):
    assert csrf_post(url).status_code == 302


@pytest.mark.parametrize("action", ["block", "unblock", "report"])
def test_post_without_csrf_is_rejected(app, client_for, action):
    me, other = make_user(), make_user()
    make_request(make_ride(other), me)
    db.session.commit()

    response = client_for(me).post(f"/users/{other.id}/{action}", data={"reason": "other"})

    assert response.status_code == 400
    assert db.session.query(Block).count() == 0 and db.session.query(Report).count() == 0


# ---- Block through the UI -------------------------------------------------------------------------


def test_profile_shows_block_and_report_buttons_only_when_allowed(app, client_for):
    me, partner, stranger = make_user(), make_user(), make_user()
    make_request(make_ride(partner), me)
    db.session.commit()
    c = client_for(me)

    partner_page = html(c.get(f"/users/{partner.id}"))
    stranger_page = html(c.get(f"/users/{stranger.id}"))
    own_page = html(c.get(f"/users/{me.id}"))

    assert f'/users/{partner.id}/report"' in partner_page and f'/users/{partner.id}/block"' in partner_page
    assert f'/users/{stranger.id}/report"' not in stranger_page  # no interaction: no Report button
    assert f'/users/{stranger.id}/block"' in stranger_page
    assert "/block\"" not in own_page and "/report\"" not in own_page and 'href="/blocks"' in own_page


def test_block_asks_for_confirmation_and_blocks(app, client_for):
    me, other = make_user(), make_user(name="Omar")
    db.session.commit()
    c = client_for(me)

    assert 'data-confirm="Block Omar?' in html(c.get(f"/users/{other.id}"))  # last batch: data-confirm
    response = post(c, f"/users/{other.id}/block", follow_redirects=True)

    assert "You blocked Omar." in html(response)
    assert response.request.path == "/blocks"
    assert "Omar" in html(response) and "Unblock" in html(response)
    assert db.session.query(Block).filter_by(blocker_id=me.id, blocked_id=other.id).count() == 1


def test_block_twice_and_self_block_show_messages(app, client_for):
    me, other = make_user(), make_user(name="Omar")
    db.session.commit()
    c = client_for(me)
    post(c, f"/users/{other.id}/block")

    assert "You have already blocked Omar." in html(post(c, f"/users/{other.id}/block", follow_redirects=True))
    assert "can&#39;t block yourself" in html(post(c, f"/users/{me.id}/block", follow_redirects=True))


def test_unblock_from_blocks_page(app, client_for):
    me, other = make_user(), make_user(name="Omar")
    db.session.commit()
    c = client_for(me)
    post(c, f"/users/{other.id}/block")

    response = post(c, f"/users/{other.id}/unblock", follow_redirects=True)

    assert "You unblocked Omar." in html(response)
    assert "blocked anyone." in html(response)


def test_unknown_user_is_404(app, client_for):
    c = client_for(make_user())

    assert post(c, "/users/9999/block").status_code == 404
    assert c.get("/users/9999/report").status_code == 404


def test_ride_page_shows_no_request_button_while_blocked(app, client_for):
    driver, passenger = make_user(), make_user()
    ride = make_ride(driver)
    db.session.commit()
    c = client_for(passenger)
    assert "Request to join" in html(c.get(f"/rides/{ride.id}"))

    post(client_for(driver), f"/users/{passenger.id}/block")

    page = html(c.get(f"/rides/{ride.id}"))
    assert "Request to join" not in page
    response = post(c, f"/rides/{ride.id}/request", follow_redirects=True)
    assert "You can&#39;t send a request for this ride." in html(response)


def test_blocked_user_sees_no_sign_of_the_block(app, client_for):
    blocker, blocked = make_user(name="Blocker Bea"), make_user(name="Blocked Bob")
    request = make_request(make_ride(blocker), blocked, status="accepted")
    make_message(request, blocked, "Hi!")
    db.session.commit()
    post(client_for(blocker), f"/users/{blocked.id}/block")
    c = client_for(blocked)

    pages = {url: html(c.get(url)) for url in (
        "/", "/dashboard", "/notifications", "/rides", "/requests/mine", "/chats", "/history",
        f"/users/{blocker.id}", f"/requests/{request.id}/chat", "/blocks")}

    for url, page in pages.items():
        text = re.sub(r"<[^>]+>", " ", page).lower()
        assert "blocked you" not in text and "has blocked" not in text, url
        assert "blocker bea" not in text or url in (f"/users/{blocker.id}", f"/requests/{request.id}/chat",
                                                     "/requests/mine", "/chats", "/dashboard"), url
    assert "This conversation is closed" in pages[f"/requests/{request.id}/chat"]  # generic wording
    assert "blocked anyone." in pages["/blocks"]  # their own list is empty
    assert f'/users/{blocker.id}/unblock"' not in pages[f"/users/{blocker.id}"]  # profile looks normal
    assert db.session.query(Notification).filter_by(user_id=blocked.id).count() == 0


# ---- Report through the UI ------------------------------------------------------------------------


def test_report_form_and_submission(app, client_for):
    driver, passenger = make_user(name="Driver Dina"), make_user()
    ride = make_ride(driver, origin="Shared Origin")
    make_request(ride, passenger)
    db.session.commit()
    c = client_for(passenger)

    form = html(c.get(f"/users/{driver.id}/report"))
    assert "Report Driver Dina" in form and "Shared Origin" in form and 'name="reason"' in form

    response = post(c, f"/users/{driver.id}/report",
                    {"reason": "harassment", "details": "Rude messages.", "ride_id": str(ride.id)}, follow_redirects=True)

    assert "Your report has been saved for review" in html(response)
    report = db.session.query(Report).one()
    assert (report.reason, report.details, report.ride_id) == ("harassment", "Rude messages.", ride.id)
    assert db.session.query(Notification).filter_by(user_id=driver.id).count() == 0


def test_report_invalid_reason_rerenders_with_message(app, client_for):
    driver, passenger = make_user(), make_user()
    make_request(make_ride(driver), passenger)
    db.session.commit()

    response = post(client_for(passenger), f"/users/{driver.id}/report", {"reason": "spam", "details": "Keep me"})

    assert response.status_code == 400
    assert "Please choose a reason for the report." in html(response) and "Keep me" in html(response)


def test_report_without_interaction_redirects_with_reason(app, client_for):
    stranger = make_user()
    db.session.commit()

    response = client_for(make_user()).get(f"/users/{stranger.id}/report", follow_redirects=True)

    assert response.request.path == f"/users/{stranger.id}"
    assert "only report someone you have shared a ride request with" in html(response)


def test_user_text_is_escaped(app, client_for):
    evil = make_user(name="<script>alert('n')</script>")
    me = make_user()
    make_request(make_ride(evil), me)
    db.session.commit()
    c = client_for(me)
    post(c, f"/users/{evil.id}/block")

    for page in (html(c.get(f"/users/{evil.id}")), html(c.get("/blocks")),
                 html(post(c, f"/users/{evil.id}/report", {"reason": "spam", "details": "<b>x</b>"}))):
        assert "<script>alert('n')</script>" not in page
        assert "&lt;script&gt;alert(&#39;n&#39;)&lt;/script&gt;" in page


# ---- Static pages ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("url", "must_contain"), [
    ("/terms", ["not a transport provider", "cost-sharing", "18 or older", "not a safety or trust rating",
                "does not process any payments"]),
    ("/privacy", ["only to the ride", "map services", "privacy@wnesny.example", "Reports and blocks"]),
    ("/safety", ["public place", "someone you trust", "Trust your instincts", "emergency services", "Block", "Report"]),
])
def test_static_pages_are_public_and_show_draft_notice(client, url, must_contain):
    response = client.get(url)

    assert response.status_code == 200
    page = html(response)
    assert "must be reviewed by a legal professional" in page
    for text in must_contain:
        assert text in page, text


def test_footer_links_to_static_pages(client):
    page = html(client.get("/"))

    for url in ('href="/terms"', 'href="/privacy"', 'href="/safety"'):
        assert url in page


# ---- Registration and terms -----------------------------------------------------------------------


def registration(**overrides):
    data = {"name": "New Nora", "email": "nora@example.com", "password": PASSWORD,
            "conversation_preference": "quiet", "accept_terms": "yes", "gender": "female"}
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


def test_registration_without_checkbox_is_rejected(client, csrf_post):
    response = csrf_post("/register", registration(accept_terms=None))

    assert response.status_code == 400
    assert "18 or older and agree to the Terms and Privacy Policy" in html(response)
    assert db.session.query(User).count() == 0


def test_registration_with_checkbox_stores_terms_accepted_at(client, csrf_post):
    response = csrf_post("/register", registration())

    assert response.status_code == 302
    user = db.session.query(User).one()
    assert user.terms_accepted_at is not None


def test_register_page_has_required_checkbox_with_links(client):
    page = html(client.get("/register"))

    assert 'name="accept_terms"' in page and "required" in page
    assert 'href="/terms"' in page and 'href="/privacy"' in page
    assert "I am 18 or older and I agree to the" in page
