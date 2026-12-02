"""Restyle batch 2: My rides, Incoming requests, My requests, Dashboard, History, and their read-only additions."""

import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import event

from app.extensions import db
from app.models import Interest, RideRequest, User
from app.models.base import local_now
from app.services import history_service, people_service, profile_service, request_service, safety_service
from tests.factories import make_completed_ride, make_request, make_review, make_ride, make_user

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
CHANGED = ["rides/mine.html", "requests/incoming.html", "requests/mine.html", "dashboard/index.html",
           "dashboard/history.html", "components/rows.html", "components/badges.html", "components/empty.html",
           "base.html"]
CONFIRM_JS = ROOT / "app" / "static" / "js" / "confirm.js"


def html(response, status=200) -> str:
    assert response.status_code == status
    return response.get_data(as_text=True)


@contextmanager
def recorded_sql():
    """Every SQL statement run inside the block."""
    statements = []

    def before(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith("PRAGMA"):  # the per-connection foreign-key switch
            statements.append(statement)

    event.listen(db.engine, "before_cursor_execute", before)
    try:
        yield statements
    finally:
        event.remove(db.engine, "before_cursor_execute", before)


def query_count(client, url) -> int:
    db.session.remove()  # a fresh session, as in production, so nothing is already loaded
    with recorded_sql() as statements:
        html(client.get(url))
    return len(statements)


def interests(*names):
    found = {i.name: i for i in db.session.query(Interest).filter(Interest.name.in_(names))}
    for name in names:
        if name not in found:
            found[name] = Interest(name=name)
            db.session.add(found[name])
    return [found[n] for n in names]


def row(page: str, element_id: str) -> str:
    """The row (<li class="wn-row ...">) with this id, up to the next row or the end of its list."""
    start = page.rindex("<li", 0, page.index(f'id="{element_id}"'))
    ends = [i for i in (page.find('<li class="wn-row', start + 1), page.find("</section>", start),
                        page.find("<footer", start)) if i != -1]
    return page[start:min(ends)]


def instant_ride(driver, fresh=True, **overrides):
    seen = local_now() - (timedelta(seconds=5) if fresh else timedelta(hours=1))
    return make_ride(driver, mode="instant", departure_time=local_now(), current_lat=30.0, current_lng=31.0,
                     location_updated_at=seen, **overrides)


# ---- "Create an account" everywhere ---------------------------------------------------------------------

def test_header_and_links_say_create_an_account(client):
    page = html(client.get("/"))
    assert '>Create an account</a>' in page and "Sign up" not in page
    login = html(client.get("/login"))
    assert '>Create an account</a>' in login
    assert '>Create an account</button>' in html(client.get("/register"))
    for path in TEMPLATES.rglob("*.html"):
        assert not re.search(r"sign[ -]?up", path.read_text(encoding="utf-8"), re.I), path.name


# ---- My rides -------------------------------------------------------------------------------------------

def test_my_rides_groups_upcoming_and_past_with_the_pending_link(app, client_for):
    me = make_user()
    upcoming = make_ride(me, origin="Upcoming Place")
    for _ in range(2):
        make_request(upcoming, make_user())
    make_request(upcoming, make_user(), status="rejected")  # not pending: not counted
    quiet = make_ride(me, origin="No Requests Place")
    done = make_ride(me, origin="Done Place", status="completed")
    gone = make_ride(me, origin="Gone Place", status="cancelled")
    make_request(make_ride(make_user(), origin="Not Mine"), make_user())  # another driver's ride and request
    db.session.commit()

    page = html(client_for(me).get("/rides/mine"))

    past_at = page.index('id="past-heading"')
    assert page.index('id="upcoming-heading"') < page.index("Upcoming Place") < past_at
    assert past_at < page.index("Done Place") and past_at < page.index("Gone Place")
    assert "Not Mine" not in page
    assert re.search(r'Upcoming <span class="wn-section__count">2<', page)  # two open rides
    up = row(page, f"my-ride-{upcoming.id}")
    assert f'href="/requests/incoming#ride-{upcoming.id}"' in up and "2 pending requests" in up
    assert "data-pending-link" not in row(page, f"my-ride-{quiet.id}")
    assert "No pending requests" in row(page, f"my-ride-{quiet.id}")
    assert 'class="wn-row wn-row--quiet"' in row(page, f"my-ride-{done.id}")


def test_my_rides_keeps_cancel_and_complete_only_for_open_rides(app, client_for):
    me = make_user()
    open_ride = make_ride(me)
    done = make_ride(me, status="completed")
    db.session.commit()

    page = html(client_for(me).get("/rides/mine"))

    live = row(page, f"my-ride-{open_ride.id}")
    assert f'action="/rides/{open_ride.id}/complete"' in live and f'action="/rides/{open_ride.id}/cancel"' in live
    assert 'data-confirm="Mark this ride as completed?"' in live
    assert 'data-confirm="Cancel this ride? This cannot be undone."' in live
    assert live.count('name="csrf_token"') == 2
    past = row(page, f"my-ride-{done.id}")
    assert "/complete" not in past and "/cancel" not in past


def test_my_rides_shows_online_or_offline_for_instant_rides(app, client_for):
    me = make_user()
    fresh = instant_ride(me)
    stale = instant_ride(make_user())  # a stale one for ANOTHER driver: never on my page
    db.session.commit()
    page = html(client_for(me).get("/rides/mine"))
    mine = row(page, f"my-ride-{fresh.id}")
    assert "wn-status--online" in mine and 'href="/instant/drive"' in mine and "wn-route--untimed" in mine
    assert f"my-ride-{stale.id}" not in page

    fresh.location_updated_at = local_now() - timedelta(hours=1)
    db.session.commit()
    assert "wn-status--offline" in row(html(client_for(me).get("/rides/mine")), f"my-ride-{fresh.id}")


def test_pending_counts_by_ride_counts_only_my_pending_requests(app):
    me, other = make_user(), make_user()
    a, b = make_ride(me), make_ride(me)
    make_request(a, make_user())
    make_request(a, make_user())
    make_request(b, make_user(), status="accepted")
    make_request(make_ride(other), make_user())
    db.session.commit()
    _ = me.id  # load the user before counting

    with recorded_sql() as statements:
        counts = request_service.pending_counts_by_ride(me)
    assert counts == {a.id: 2} and len(statements) == 1


def test_my_rides_query_count_does_not_grow_with_rides(app, client_for):
    small, big = make_user(), make_user()
    make_request(make_ride(small), make_user())
    for _ in range(5):
        make_request(make_ride(big), make_user())
    db.session.commit()
    small_client, big_client = client_for(small), client_for(big)
    assert query_count(small_client, "/rides/mine") == query_count(big_client, "/rides/mine")


def test_my_rides_empty_state_invites_offering_a_ride(app, client_for):
    page = html(client_for(make_user()).get("/rides/mine"))
    assert "You haven&#39;t offered any rides yet." in page and 'class="wn-empty"' in page
    assert page.count('href="/rides/new"') >= 2


# ---- Incoming requests ----------------------------------------------------------------------------------

def _incoming_setup():
    driver, passenger, third = make_user(name="Driver"), make_user(name="Pat Passenger"), make_user(name="Third")
    ride = make_ride(driver, origin="Group Origin")
    req = make_request(ride, passenger)
    req.pickup_text, req.dropoff_text = "Secret Pickup Corner", "Secret Dropoff Gate"
    db.session.commit()
    return driver, passenger, third, ride, req


def test_pickup_and_dropoff_only_for_the_driver(app, client_for):
    driver, passenger, third, ride, req = _incoming_setup()

    page = html(client_for(driver).get("/requests/incoming"))
    assert "Secret Pickup Corner" in page and "Secret Dropoff Gate" in page

    for viewer in (third, passenger):  # a third user's (or the passenger's own) Incoming page has none of it
        other = html(client_for(viewer).get("/requests/incoming"))
        assert "Secret Pickup Corner" not in other and "Group Origin" not in other
    assert "Secret Pickup Corner" not in html(client_for(third).get(f"/rides/{ride.id}"))
    assert "Secret Pickup Corner" not in html(client_for(third).get("/requests/mine"))


def test_accept_and_reject_only_for_pending_and_open_chat_when_accepted(app, client_for):
    driver = make_user()
    ride = make_ride(driver)
    pending = make_request(ride, make_user())
    rejected = make_request(ride, make_user(), status="rejected")
    cancelled = make_request(ride, make_user(), status="cancelled")
    other_ride = make_ride(driver)
    accepted = make_request(other_ride, make_user(), status="accepted")
    db.session.commit()

    page = html(client_for(driver).get("/requests/incoming"))

    p = row(page, f"request-{pending.id}")
    assert f'action="/requests/{pending.id}/accept"' in p and f'action="/requests/{pending.id}/reject"' in p
    assert 'data-confirm="Decline this request?"' in p and p.count('name="csrf_token"') == 2
    for done in (rejected, cancelled, accepted):
        r = row(page, f"request-{done.id}")
        assert "/accept" not in r and "/reject" not in r
    acc = row(page, f"request-{accepted.id}")
    assert f'href="/requests/{accepted.id}/chat"' in acc and "Open chat" in acc
    assert "Open chat" not in p
    # Pending first inside a group (request_service order).
    assert page.index(f'id="request-{pending.id}"') < page.index(f'id="request-{rejected.id}"')


def test_confirm_text_is_an_escaped_attribute_never_javascript(app, client_for):
    driver = make_user()
    evil = make_user(name='O\'Hara "<script>alert(1)</script>"')
    req = make_request(make_ride(driver), evil)
    db.session.commit()

    page = html(client_for(driver).get("/requests/incoming"))

    accept = row(page, f"request-{req.id}")
    assert ('data-confirm="Accept O&#39;Hara &#34;&lt;script&gt;alert(1)&lt;/script&gt;&#34;? '
            'All other pending requests for this ride will be declined."') in accept
    assert "<script>alert(1)" not in page and "onsubmit" not in page
    for name in CHANGED:
        assert "onsubmit" not in (TEMPLATES / name).read_text(encoding="utf-8"), name
    js = CONFIRM_JS.read_text(encoding="utf-8")
    assert 'getAttribute("data-confirm")' in js and "window.confirm(question)" in js and "preventDefault" in js
    assert "confirm.js" in page


def test_incoming_rows_show_the_person_card_with_shared_interests_first(app, client_for):
    driver = make_user()
    music, travel, chess = interests("Music", "Travel", "Chess")
    driver.interests = [travel]
    passenger = make_user(name="Card Person", bio="Likes  long   walks.", education_visibility="public",
                          institution="Cairo University")
    passenger.interests = [chess, music, travel]
    req = make_request(make_ride(driver), passenger)
    db.session.commit()

    r = row(html(client_for(driver).get("/requests/incoming")), f"request-{req.id}")

    assert f'href="/users/{passenger.id}"' in r and "Card Person" in r
    assert "No reviews yet" in r and "Likes long walks." in r and "Cairo University" in r
    segment = r[r.index('class="wn-tags"'):r.index("</ul>", r.index('class="wn-tags"'))]
    items = re.findall(r"<li>(.*?)</li>", segment, re.S)
    names = [re.sub(r"<[^>]+>|Shared interest: ", "", item).strip() for item in items]
    assert names == ["Travel", "Chess", "Music"]  # shared first, then the rest (sorted)
    assert ["wn-tag--shared" in item for item in items] == [True, False, False]
    assert "@example.com" not in r  # never the email


def test_incoming_education_follows_the_visibility_rule(app, client_for):
    driver = make_user()
    ride = make_ride(driver)
    people = {vis: make_user(education_visibility=vis, institution=f"Uni {vis}") for vis in ("public", "matches", "private")}
    reqs = {vis: make_request(ride, person) for vis, person in people.items()}
    db.session.commit()

    page = html(client_for(driver).get("/requests/incoming"))
    assert "Uni public" in row(page, f"request-{reqs['public'].id}")
    assert "Uni matches" not in page and "Uni private" not in page  # pending only: no shared accepted ride

    reqs["matches"].status = "accepted"
    db.session.commit()
    page = html(client_for(driver).get("/requests/incoming"))
    assert "Uni matches" in page and "Uni private" not in page


def test_education_visible_ids_matches_can_view_education(app):
    viewer, stranger = make_user(), make_user()
    owners = [make_user(education_visibility=v) for v in ("public", "matches", "matches", "private")]
    make_request(make_ride(viewer), owners[1], status="accepted")   # viewer drove owner 1
    make_request(make_ride(owners[2]), viewer, status="pending")    # only pending with owner 2
    db.session.commit()

    for who in (viewer, stranger, None, owners[3]):
        expected = {o.id for o in owners if profile_service.can_view_education(o, who)}
        with recorded_sql() as statements:
            assert profile_service.education_visible_ids(owners, who) == expected
        assert len(statements) <= 1
    assert profile_service.education_visible_ids(owners, viewer) == {owners[0].id, owners[1].id}


def test_person_cards_use_a_fixed_number_of_queries(app):
    viewer = make_user()
    (music,) = interests("Music")
    few = [make_user(education_visibility="matches") for _ in range(1)]
    many = [make_user(education_visibility="matches") for _ in range(6)]
    for person in few + many:
        person.interests = [music]
        make_review(make_completed_ride(driver=person)[0], make_user(), person, rating=4)
    db.session.commit()
    ids_few, ids_many = [p.id for p in few], [p.id for p in many]

    viewer_id = viewer.id

    def count(ids):
        db.session.remove()
        me = db.session.get(User, viewer_id)
        _ = me.interests
        people = [db.session.get(User, i) for i in ids]
        with recorded_sql() as statements:
            cards = people_service.person_cards(me, people)
        assert all(c["rating"] == {"average": 4.0, "count": 1} for c in cards.values())
        assert all(c["other_interests"] == ["Music"] and "vehicle" not in c for c in cards.values())
        return len(statements)

    assert count(ids_few) == count(ids_many)


def test_incoming_query_count_does_not_grow_with_requests(app, client_for):
    small, big = make_user(), make_user()
    (music,) = interests("Music")
    make_request(make_ride(small), make_user(education_visibility="matches"))  # same fixed queries on both pages
    for _ in range(2):
        ride = make_ride(big)
        for _ in range(3):
            person = make_user(education_visibility="matches")
            person.interests = [music]
            make_request(ride, person)
    db.session.commit()
    small_client, big_client = client_for(small), client_for(big)
    assert query_count(small_client, "/requests/incoming") == query_count(big_client, "/requests/incoming")


def test_blocking_closes_the_pending_request_on_incoming(app, client_for):
    driver, passenger = make_user(), make_user(education_visibility="matches", institution="Blocked Uni")
    req = make_request(make_ride(driver), passenger)
    db.session.commit()
    safety_service.block_user(driver, passenger.id)

    r = row(html(client_for(driver).get("/requests/incoming")), f"request-{req.id}")
    assert "wn-status--cancelled" in r and "/accept" not in r and "Blocked Uni" not in r
    assert f"/requests/{req.id}/cancel" not in html(client_for(passenger).get("/requests/mine"))


def test_instant_request_badge_links_to_drive_now(app, client_for):
    driver = make_user()
    req = make_request(instant_ride(driver), make_user())
    req.is_instant, req.offer_expires_at = True, local_now() + timedelta(seconds=30)
    db.session.commit()

    r = row(html(client_for(driver).get("/requests/incoming")), f"request-{req.id}")
    assert "Instant request" in r and 'href="/instant/drive"' in r and "wn-status--waiting" in r


def test_incoming_empty_state(app, client_for):
    page = html(client_for(make_user()).get("/requests/incoming"))
    assert "Requests appear here once someone asks to join one of your rides." in page and 'class="wn-empty"' in page


# ---- My requests ----------------------------------------------------------------------------------------

def test_my_requests_cancel_only_where_allowed(app, client_for):
    me = make_user()
    pending = make_request(make_ride(make_user()), me)
    accepted = make_request(make_ride(make_user()), me, status="accepted")
    rejected = make_request(make_ride(make_user()), me, status="rejected")
    on_cancelled = make_request(make_ride(make_user(), status="cancelled"), me)
    db.session.commit()

    page = html(client_for(me).get("/requests/mine"))

    for allowed in (pending, accepted):
        r = row(page, f"my-request-{allowed.id}")
        assert f'action="/requests/{allowed.id}/cancel"' in r
        assert 'data-confirm="Cancel your request for this ride?"' in r and 'name="csrf_token"' in r
    for blocked in (rejected, on_cancelled):
        assert "/cancel" not in row(page, f"my-request-{blocked.id}")
    assert "This ride was cancelled." in row(page, f"my-request-{on_cancelled.id}")
    assert f'href="/requests/{accepted.id}/chat"' in row(page, f"my-request-{accepted.id}")


def test_my_requests_rate_your_driver_only_until_rated(app, client_for):
    driver, me = make_user(name="Rated Driver"), make_user()
    ride, _, _ = make_completed_ride(driver=driver, passenger=me)
    my_req = db.session.query(RideRequest).filter_by(ride_id=ride.id, passenger_id=me.id).one()
    rejected_ride, _, _ = make_completed_ride(driver=driver)
    rejected = make_request(rejected_ride, me, status="rejected")  # not a participant: no rating link
    make_review(make_completed_ride(driver=driver)[0], make_user(), driver, rating=4)
    db.session.commit()

    page = html(client_for(me).get("/requests/mine"))
    mine = row(page, f"my-request-{my_req.id}")
    assert f'href="/rides/{ride.id}/review"' in mine and "Rate your driver" in mine
    assert "Rated Driver" in mine and "4.0" in mine  # the driver's rating from other riders
    assert "/review" not in row(page, f"my-request-{rejected.id}")

    make_review(ride, me, driver, rating=5)
    db.session.commit()
    assert "Rate your driver" not in row(html(client_for(me).get("/requests/mine")), f"my-request-{my_req.id}")


def test_my_requests_show_only_my_own_requests_and_the_instant_badge(app, client_for):
    me, someone = make_user(), make_user()
    mine = make_request(instant_ride(make_user()), me)
    mine.is_instant = True
    theirs = make_request(make_ride(make_user(), origin="Their Origin"), someone)
    db.session.commit()

    page = html(client_for(me).get("/requests/mine"))
    assert "Instant" in row(page, f"my-request-{mine.id}")
    assert f"my-request-{theirs.id}" not in page and "Their Origin" not in page


def test_my_requests_query_count_does_not_grow_with_requests(app, client_for):
    small, big = make_user(), make_user()
    make_request(make_ride(make_user()), small)
    for _ in range(5):
        make_request(make_ride(make_user()), big)
    db.session.commit()
    small_client, big_client = client_for(small), client_for(big)
    assert query_count(small_client, "/requests/mine") == query_count(big_client, "/requests/mine")


def test_my_requests_empty_state_invites_find_a_ride(app, client_for):
    page = html(client_for(make_user()).get("/requests/mine"))
    assert "You haven&#39;t requested any rides yet." in page and 'href="/rides" class="btn btn-primary"' in page


# ---- Dashboard ------------------------------------------------------------------------------------------

def test_dashboard_shows_only_items_that_exist(app, client_for):
    me = make_user()
    make_request(make_ride(me), make_user())
    db.session.commit()

    page = html(client_for(me).get("/dashboard"))

    assert set(re.findall(r'data-attention="([a-z-]+)"', page)) == {"incoming"}
    assert "1 request is waiting for your answer." in page and "unread notification" not in page
    assert "Nothing needs you right now." not in page


def test_dashboard_empty_state_when_there_is_nothing(app, client_for):
    page = html(client_for(make_user()).get("/dashboard"))
    assert "Nothing needs you right now." in page and "data-attention" not in page
    assert '>Find a ride</a>' in page and '>Offer a ride</a>' in page
    assert "No reviews yet" in page  # the quiet rating summary


def test_dashboard_live_ride_and_instant_request(app, client_for):
    driver, passenger, someone = make_user(), make_user(), make_user()
    ride = instant_ride(driver, destination="Live Destination")
    req = make_request(ride, passenger)
    req.is_instant, req.offer_expires_at = True, local_now() + timedelta(seconds=30)
    db.session.commit()

    driver_page = html(client_for(driver).get("/dashboard"))
    assert 'data-attention="live-ride"' in driver_page and "Live Destination" in driver_page
    passenger_page = html(client_for(passenger).get("/dashboard"))
    assert 'data-attention="instant-request"' in passenger_page and 'href="/instant/ride"' in passenger_page
    assert "waiting for a driver" in passenger_page
    other = html(client_for(someone).get("/dashboard"))  # never another user's live items
    assert "data-attention" not in other and "Live Destination" not in other


def test_dashboard_never_writes_or_advances_dispatch(app, client_for):
    passenger = make_user()
    req = make_request(instant_ride(make_user()), passenger)
    req.is_instant, req.offer_expires_at = True, local_now() - timedelta(seconds=5)  # expired: dispatch would act
    db.session.commit()
    client = client_for(passenger)

    db.session.remove()
    with recorded_sql() as statements:
        page = html(client.get("/dashboard"))
    writes = [s for s in statements if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    assert writes == []
    assert 'data-attention="instant-request"' not in page  # an expired offer is not "active"
    assert db.session.query(RideRequest).count() == 1


def test_active_instant_request_is_a_plain_lookup(app):
    passenger = make_user()
    accepted = make_request(instant_ride(make_user()), passenger, status="accepted")
    accepted.is_instant = True
    db.session.commit()
    _ = passenger.id  # load the user before counting
    from app.services import instant_service
    with recorded_sql() as statements:
        assert instant_service.active_instant_request(passenger) == accepted
    assert len(statements) == 1 and statements[0].lstrip().upper().startswith("SELECT")
    assert instant_service.active_instant_request(make_user()) is None


# ---- History --------------------------------------------------------------------------------------------

def test_history_groups_by_month_newest_first(app, client_for):
    me = make_user()
    make_completed_ride(driver=me, origin="October Ride", departure_time=datetime(2026, 10, 3, 9, 0))
    make_completed_ride(driver=me, origin="November Ride", departure_time=datetime(2026, 11, 2, 9, 0))
    make_completed_ride(driver=me, origin="Last Year", departure_time=datetime(2025, 11, 20, 9, 0))
    db.session.commit()

    page = html(client_for(me).get("/history"))

    assert re.findall(r'data-month="([0-9-]+)"', page) == ["2026-11", "2026-10", "2025-11"]
    assert page.index("November 2026") < page.index("November Ride") < page.index("October 2026") < page.index("October Ride")
    assert "Driver</strong>" in page


def test_history_shows_rate_or_rated_with_my_stars(app, client_for):
    me = make_user()
    rated, _, p1 = make_completed_ride(driver=me, origin="Rated Origin")
    make_review(rated, me, p1, rating=3)
    they_rated_me, _, p2 = make_completed_ride(driver=me, origin="Their Review Origin")
    make_review(they_rated_me, p2, me, rating=5)  # THEIR review of me: not "Rated" for me
    db.session.commit()

    entries = {e.ride.id: e for e in history_service.list_ride_history(me)}
    assert entries[rated.id].given_rating == 3 and entries[they_rated_me.id].given_rating is None

    page = html(client_for(me).get("/history"))
    first = page[page.index("Rated Origin"):page.index("</li>", page.index("Rated Origin"))]
    assert "data-rated" in first and "3 out of 5 stars" in first and "/review" not in first
    second = page[page.index("Their Review Origin"):page.index("</li>", page.index("Their Review Origin"))]
    assert "data-rated" not in second and f'href="/rides/{they_rated_me.id}/review"' in second
    assert "Rate your passenger" in second
    # The passenger who rated me sees their own "Rated" with their own 5 stars, not mine.
    theirs = html(client_for(p2).get("/history"))
    assert "5 out of 5 stars" in theirs and "3 out of 5 stars" not in theirs


def test_history_empty_state(app, client_for):
    page = html(client_for(make_user()).get("/history"))
    assert "No past rides yet." in page and 'class="wn-empty"' in page


# ---- Templates and JavaScript ---------------------------------------------------------------------------

def test_changed_templates_have_no_emoji_and_only_sprite_icons():
    sprite = (ROOT / "app" / "static" / "icons" / "tabler-sprite.svg").read_text(encoding="utf-8")
    symbols = set(re.findall(r'<symbol[^>]*id="([^"]+)"', sprite))
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐←-⇿★☆]")
    for name in CHANGED:
        text = (TEMPLATES / name).read_text(encoding="utf-8")
        assert not emoji.search(text), name
        used = set(re.findall(r"""(?:icon\(|glyph=)\s*['"]([a-z0-9-]+)['"]""", text))
        assert used <= symbols, (name, used - symbols)
        body = re.sub(r"{% block title %}.*?{% endblock %}", "", text)  # page titles keep "Page · Wnesny"
        assert "·" not in body, name  # never join meta strings with middle dots


def test_new_javascript_never_uses_inner_html():
    text = CONFIRM_JS.read_text(encoding="utf-8")
    assert not re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text)
    assert "insertAdjacentHTML" not in text and "document.write" not in text and "eval(" not in text
