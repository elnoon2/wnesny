"""Demo data for presentations and manual testing: `flask seed-demo`, `flask refresh-demo`, `flask clear-demo`.

Safety rules (see docs/development-guide.md, "Demo data"):
- Demo users are recognised ONLY by the email domain DEMO_DOMAIN. Nothing here reads, changes or deletes a user,
  ride, request or message that does not belong to a demo user or a demo ride.
- The commands refuse to run under the Production config (checked in app/cli.py before anything touches the DB).
- The demo password is a fixed, public value for local demos only. It is hashed like any other password.
- No network: rides and instant rides get an offline route (a straight line with a few points), see _offline_routes.

Every row goes through the normal services (register_user, update_profile, create_ride, create_request,
accept_request, reject_request, send_message, complete_ride, create_review, cancel_ride, go_online), so all the
business rules apply. The only direct writes are the few dates a service cannot produce (past departures for
history), each marked with a comment and limited to demo rows.
"""

import contextlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select, update

from app.extensions import db
from app.models import (Block, Interest, Message, Notification, Payment, Report, Review, Ride, RideRequest, User,
                        user_interests)
from app.models import FareQuote, InterestSuggestion, OnboardingAnswer
from app.models.ride import ride_preferred_interests
from app.models.base import local_now
from app.services import (trip_service, zone_service, safety_service, auth_service, chat_service, geo_service, instant_service, payment_service, profile_service,
                          request_service, review_service, ride_service)
from app.services.payment_gateway import WORKING_TEST_CARD
from app.services.interest_service import seed_interests

DEMO_DOMAIN = "demo.wnesny.test"
DEMO_PASSWORD = "wnesny-demo-2026"  # public demo value: never use it for a real account

# ---- Places (approximate centres, Cairo and Giza) -------------------------------------------------------
PLACES = {
    "sheikh_zayed": ("Arkan Plaza, Sheikh Zayed", 30.02253, 30.97877),
    "october": ("Mall of Arabia, 6th of October", 30.00668, 30.97357),
    "zayed_north": ("Hyper One, Sheikh Zayed", 30.03650, 31.00050),
    "giza": ("Giza Square", 30.01310, 31.20890),
    "cairo_uni": ("Cairo University, Giza", 30.02760, 31.21010),
    "dokki": ("Dokki, Mesaha Square", 30.03840, 31.21220),
    "zamalek": ("Zamalek, 26th of July Street", 30.06090, 31.21970),
    "mohandessin": ("Mohandessin, Gameat El Dowal", 30.05660, 31.20070),
    "downtown": ("Tahrir Square, Downtown", 30.04440, 31.23570),
    "garden_city": ("Garden City", 30.03600, 31.23100),
    "maadi": ("Maadi, Road 9", 29.96020, 31.25690),
    "nasr_city": ("City Stars, Nasr City", 30.07310, 31.34590),
    "heliopolis": ("Korba, Heliopolis", 30.09110, 31.32360),
    "new_cairo": ("Fifth Settlement, New Cairo", 30.01870, 31.49960),
}

# Ride now: where the two instant drivers are and where they are going, and a trip to try that matches them.
INSTANT_DRIVERS = (
    ("omar", "downtown", "nasr_city"),
    ("nour", "garden_city", "heliopolis"),
)
TRY_PICKUP = ("Abdel Moneim Riad Square, Downtown", 30.04800, 31.23900)
TRY_DROPOFF = ("Abbasseya Square", 30.06900, 31.28300)


def demo_email(key: str) -> str:
    return f"{key}@{DEMO_DOMAIN}"


def is_demo_email(email: str | None) -> bool:
    return (email or "").lower().endswith("@" + DEMO_DOMAIN)


# ---- Offline routes (no network) ---------------------------------------------------------------------------

def offline_route(origin_lat, origin_lng, dest_lat, dest_lng) -> dict:
    """A plausible route without any routing service: a straight line with a slight bend through 6 points.
    Distance is the straight line times 1.3 (streets are not straight); duration assumes about 30 km/h."""
    points = []
    steps = 6
    for i in range(steps + 1):
        t = i / steps
        bend = math.sin(math.pi * t) * 0.004  # a gentle curve so the line does not look ruled
        points.append([round(origin_lat + (dest_lat - origin_lat) * t + bend, 5),
                       round(origin_lng + (dest_lng - origin_lng) * t - bend, 5)])
    straight = sum(_metres(points[i], points[i + 1]) for i in range(steps))
    distance = int(straight * 1.3)
    return {"points": points, "distance_m": distance, "duration_s": int(distance / (30_000 / 3600))}


def _metres(a, b) -> float:
    lat0 = math.radians((a[0] + b[0]) / 2)
    dx = math.radians(b[1] - a[1]) * math.cos(lat0) * 6_371_000
    dy = math.radians(b[0] - a[0]) * 6_371_000
    return math.hypot(dx, dy)


@contextlib.contextmanager
def _offline_routes():
    """While seeding, the services' best-effort routing call uses offline_route instead of the network.
    Contained to this block; the real geo_service.get_route is restored afterwards, even on error."""
    original = geo_service.get_route
    geo_service.get_route = offline_route
    try:
        yield
    finally:
        geo_service.get_route = original


# ---- Who belongs to the demo -------------------------------------------------------------------------------

def _demo_user_ids() -> list[int]:
    return list(db.session.scalars(select(User.id).where(func.lower(User.email).like(f"%@{DEMO_DOMAIN}"))))


def _demo_user(key: str) -> User | None:
    return db.session.scalar(select(User).where(User.email == demo_email(key)))


# ---- clear-demo --------------------------------------------------------------------------------------------

def clear_demo() -> dict:
    """Delete every demo user and everything that belongs to them or to their rides, in foreign-key order.
    Touches nothing else. Safe to run when there is no demo data. Returns counts per table."""
    users = _demo_user_ids()
    counts = {"users": 0, "rides": 0, "requests": 0, "messages": 0, "reviews": 0, "reports": 0, "blocks": 0,
              "notifications": 0, "payments": 0}
    if not users:
        return counts
    rides = list(db.session.scalars(select(Ride.id).where(Ride.driver_id.in_(users))))
    requests = list(db.session.scalars(select(RideRequest.id).where(
        or_(RideRequest.passenger_id.in_(users), RideRequest.ride_id.in_(rides)))))

    def run(statement) -> int:
        return db.session.execute(statement.execution_options(synchronize_session=False)).rowcount

    counts["messages"] = run(delete(Message).where(
        or_(Message.ride_request_id.in_(requests), Message.sender_id.in_(users))))
    counts["reviews"] = run(delete(Review).where(
        or_(Review.ride_id.in_(rides), Review.reviewer_id.in_(users), Review.reviewee_id.in_(users))))
    counts["reports"] = run(delete(Report).where(
        or_(Report.reporter_id.in_(users), Report.reported_id.in_(users), Report.ride_id.in_(rides))))
    counts["blocks"] = run(delete(Block).where(or_(Block.blocker_id.in_(users), Block.blocked_id.in_(users))))
    # A demo admin may have resolved a real user's report: keep that report, forget who resolved it.
    run(update(Report).where(Report.resolved_by_id.in_(users)).values(resolved_by_id=None))
    counts["notifications"] = run(delete(Notification).where(Notification.user_id.in_(users)))
    counts["payments"] = run(delete(Payment).where(
        or_(Payment.request_id.in_(requests), Payment.payer_id.in_(users), Payment.payee_id.in_(users))))
    counts["requests"] = run(delete(RideRequest).where(RideRequest.id.in_(requests)))
    # Quotes (after the requests that point to them), questionnaire answers and suggestions of demo users or rides.
    run(delete(FareQuote).where(or_(FareQuote.user_id.in_(users), FareQuote.ride_id.in_(rides))))
    run(delete(OnboardingAnswer).where(OnboardingAnswer.user_id.in_(users)))
    run(delete(InterestSuggestion).where(InterestSuggestion.user_id.in_(users)))
    run(delete(ride_preferred_interests).where(ride_preferred_interests.c.ride_id.in_(rides)))
    counts["rides"] = run(delete(Ride).where(Ride.id.in_(rides)))
    run(delete(user_interests).where(user_interests.c.user_id.in_(users)))
    counts["users"] = run(delete(User).where(User.id.in_(users)))
    db.session.commit()
    db.session.expire_all()
    return counts


# ---- seed-demo ---------------------------------------------------------------------------------------------

# key, name, preference, interests, bio, education, car (model, colour, plate) or None
PEOPLE = (
    ("mariam", "Mariam Adel", "quiet", ["Music", "Travel", "Reading", "Podcasts", "Photography"],
     "Pharmacy student at Cairo University, early riser, happy to share a calm ride.",
     {"education_visibility": "public", "education_level": "bachelor", "institution": "Cairo University",
      "field_of_study": "Pharmacy"}, None),
    ("karim", "Karim Hassan", "quiet", ["Music", "Travel", "Podcasts", "Technology", "Reading"],
     "Software engineer, I drive from Sheikh Zayed to Downtown most weekdays.",
     {"education_visibility": "public", "education_level": "bachelor", "institution": "Cairo University",
      "field_of_study": "Computer Science"}, ("Hyundai Elantra", "Grey", "ABC 1234")),
    ("omar", "Omar Fathy", "depends", ["Football", "Technology", "Music"],
     "Architect, often driving across Cairo in the afternoon.",
     {"education_visibility": "matches", "education_level": "master", "institution": "Ain Shams University",
      "field_of_study": "Architecture"}, ("Kia Cerato", "White", "SDF 482")),
    ("nour", "Nour Salah", "talkative", ["Cooking", "Movies", "Travel", "Languages"],
     "Teacher in Heliopolis. I like a good chat on the way.",
     {"education_visibility": "private", "education_level": "bachelor", "institution": "Helwan University",
      "field_of_study": "Education"}, ("Toyota Corolla", "Silver", "NRS 915")),
    ("youssef", "Youssef Mahmoud", "talkative", ["Football", "Gaming", "Fitness"],
     "Sales manager, driving Downtown to Sheikh Zayed after work.", {}, ("Nissan Sunny", "Black", "YSF 207")),
    ("salma", "Salma Ibrahim", "talkative", ["Music", "Movies", "Art & drawing", "Travel"],
     "Graphic designer working in Sheikh Zayed.",
     {"education_visibility": "public", "education_level": "bachelor", "institution": "Helwan University",
      "field_of_study": "Applied Arts"}, None),
    ("ahmed", "Ahmed Mostafa", "quiet", ["History", "Reading", "Science"],
     "Researcher, commuting between Maadi and New Cairo.",
     {"education_visibility": "matches", "education_level": "phd", "institution": "American University in Cairo",
      "field_of_study": "Chemistry"}, ("Chevrolet Optra", "Blue", "AMD 3310")),
    ("hana", "Hana Khaled", "depends", [],
     "New to Wnesny, looking for rides to New Cairo.", {}, None),
    ("mostafa", "Mostafa Gamal", "depends", ["Football", "Podcasts", "Entrepreneurship"],
     "Startup founder in New Cairo.",
     {"education_visibility": "public", "education_level": "bachelor", "institution": "German University in Cairo",
      "field_of_study": "Business"}, ("MG 5", "Red", "MGM 778")),
    ("laila", "Laila Samir", "quiet", ["Reading", "Nature & hiking", "Photography", "Languages"],
     "Translator, prefers quiet morning rides.",
     {"education_visibility": "private", "education_level": "master", "institution": "Cairo University",
      "field_of_study": "Translation"}, None),
    ("tarek", "Tarek Nabil", "talkative", ["Football", "Cooking", "TV series"],
     "Accountant, driving from Mohandessin every morning.", {}, ("Renault Logan", "Beige", "TRK 5521")),
    ("dina", "Dina Fouad", "talkative", ["Fitness", "Music", "Anime"],
     "Medical student, needs rides to Cairo University.",
     {"education_visibility": "matches", "education_level": "bachelor", "institution": "Cairo University",
      "field_of_study": "Medicine"}, None),
)

ROLES = {
    "mariam": "Main passenger (matches, a chat, reviews, a paid and a pending demo payment)",
    "karim": "Main driver (incoming requests, a chat, reviews, a cash payment to confirm)",
    "omar": "Instant driver, online for Ride now",
    "nour": "Instant driver, online for Ride now",
    "hana": "Passenger with no interests (shows the complete-your-profile hint)",
}


@dataclass
class SeedResult:
    counts: dict
    accounts: list = field(default_factory=list)   # (email, name, role)
    password: str = DEMO_PASSWORD
    try_pickup: tuple = TRY_PICKUP
    try_dropoff: tuple = TRY_DROPOFF


def _at(days: int, hour: int, minute: int = 0) -> datetime:
    """A departure `days` from today at hour:minute, from local_now() (never a hard-coded date)."""
    return (local_now() + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def _ride(driver: User, start: str, end: str, departure: datetime, notes: str | None = None, **preferences) -> Ride:
    o, d = PLACES[start], PLACES[end]
    return ride_service.create_ride(driver, o[0], d[0], departure, notes=notes,
                                    origin_lat=o[1], origin_lng=o[2], dest_lat=d[1], dest_lng=d[2], **preferences)


ADMIN_KEY = "admin"


def _seed_admin_and_report(p: dict[str, User], password: str) -> None:
    """A demo admin and one open report for the admin dashboard (the report goes through safety_service)."""
    admin = auth_service.register_user("Aya Admin", demo_email(ADMIN_KEY), password, "depends", accepted_terms=True,
                                       gender="female")
    admin.is_admin = True  # direct write, demo row only: there is no web form that grants admin rights
    admin.onboarding_status = "skipped"
    admin.bio = "Demo administrator account for the report dashboard."
    db.session.commit()
    p[ADMIN_KEY] = admin
    safety_service.report_user(p["salma"], p["tarek"].id, "other", "Played music very loud and would not turn it down.")


# Self-declared genders of the demo people (the same-gender preference stays off, so every demo flow still works;
# turn it on from a profile to try it).
FEMALE = {"mariam", "nour", "salma", "hana", "laila", "dina"}


def _make_people(password: str) -> dict[str, User]:
    interest_ids = {i.name: i.id for i in db.session.scalars(select(Interest))}
    people = {}
    for key, name, preference, interests, bio, education, car in PEOPLE:
        user = auth_service.register_user(name, demo_email(key), password, preference, accepted_terms=True,
                                          gender="female" if key in FEMALE else "male")
        data = {"name": name, "conversation_preference": preference, "bio": bio, **education}
        if car:
            data.update(vehicle_model=car[0], vehicle_color=car[1], vehicle_plate=car[2])
        profile_service.update_profile(user, data, [interest_ids[i] for i in interests])
        # Demo profiles already have interests; "hana" (no interests) is left to try the questionnaire.
        user.onboarding_status = None if key == "hana" else "completed"
        people[key] = user
    return people


def seed_demo(password: str = DEMO_PASSWORD) -> SeedResult:
    """Remove the old demo data, then create it again (idempotent). Never touches non-demo rows."""
    clear_demo()
    seed_interests()
    with _offline_routes():
        p = _make_people(password)
        _seed_scheduled(p)
        _seed_history(p)
        _seed_instant(p)
        _seed_admin_and_report(p, password)
    zone_service.load_zones()  # shared reference data (Cairo and Giza zones), replaced, never duplicated
    accounts = [(demo_email(key), name, ROLES.get(key, "Rider")) for key, name, *_ in PEOPLE]
    accounts.append((demo_email(ADMIN_KEY), "Aya Admin", "Admin: reviews user reports at /admin/reports"))
    return SeedResult(counts=demo_counts(), accounts=accounts, password=password)


def _interest_id(name: str) -> int:
    return db.session.scalar(select(Interest.id).where(Interest.name == name))


def _seed_scheduled(p: dict[str, User]) -> None:
    rides = {
        # The main matching pair: Mariam (passenger) and Karim share many interests and this direction.
        "zayed_downtown": _ride(p["karim"], "sheikh_zayed", "downtown", _at(1, 7, 30), "Leaving from the main gate."),
        # The same corridor in the OPPOSITE direction: hidden by the wrong-direction filter for Mariam's trip.
        "downtown_zayed": _ride(p["youssef"], "downtown", "sheikh_zayed", _at(1, 17, 30)),
        "october_smart": _ride(p["karim"], "october", "zayed_north", _at(2, 8, 0)),
        "dokki_smart": _ride(p["karim"], "dokki", "zayed_north", _at(3, 8, 15), conversation_style="quiet",
                             preferred_interest_ids=[_interest_id("Podcasts"), _interest_id("Music")]),
        "maadi_newcairo": _ride(p["ahmed"], "maadi", "new_cairo", _at(2, 8, 30)),
        "nasr_newcairo": _ride(p["mostafa"], "nasr_city", "new_cairo", _at(3, 9, 0), preferred_field="Business"),
        "giza_downtown": _ride(p["youssef"], "giza", "downtown", _at(4, 8, 0)),
        "mohandessin_cairouni": _ride(p["tarek"], "mohandessin", "cairo_uni", _at(1, 8, 45)),
        "heliopolis_downtown": _ride(p["nour"], "heliopolis", "downtown", _at(5, 9, 30)),
        "zamalek_smart": _ride(p["omar"], "zamalek", "zayed_north", _at(5, 7, 45)),
        "newcairo_nasr": _ride(p["mostafa"], "new_cairo", "nasr_city", _at(6, 18, 0)),
        "october_giza": _ride(p["tarek"], "october", "giza", _at(6, 7, 15)),
        "maadi_downtown": _ride(p["ahmed"], "maadi", "downtown", _at(7, 8, 0)),
        "zayed_smart": _ride(p["youssef"], "sheikh_zayed", "zayed_north", _at(7, 9, 15)),
    }
    # Incoming requests for the main driver (pending), one of them with private pickup and drop-off points.
    request_service.create_request(rides["october_smart"].id, p["salma"])
    request_service.create_request(rides["october_smart"].id, p["laila"])
    pickup, dropoff = PLACES["mohandessin"], PLACES["downtown"]
    request_service.create_request(rides["zayed_downtown"].id, p["dina"],
                                   "Gameat El Dowal, near the mosque", pickup[1], pickup[2],
                                   "Tahrir Square, museum side", dropoff[1], dropoff[2])
    # An accepted request with an open chat: the main passenger and the main driver.
    chat_request = request_service.create_request(rides["dokki_smart"].id, p["mariam"])
    request_service.accept_request(chat_request.id, p["karim"])
    for sender, body in (("mariam", "Hi Karim! Is there room for a small backpack?"),
                         ("karim", "Yes, no problem. The boot is empty."),
                         ("mariam", "Great. I will wait at Mesaha Square at 8:10."),
                         ("karim", "Perfect, see you there. Grey Elantra.")):
        chat_service.send_message(chat_request.id, p[sender], body)
    # Simulated payments: the accepted request has a pending cash payment (the driver can confirm it).
    payment_service.create_payment(chat_request.id, p["mariam"], "cash")
    # A pending request from the main passenger, and a rejected one.
    request_service.create_request(rides["giza_downtown"].id, p["mariam"])
    request_service.create_request(rides["nasr_newcairo"].id, p["hana"])
    rejected = request_service.create_request(rides["nasr_newcairo"].id, p["laila"])
    request_service.reject_request(rejected.id, p["mostafa"])


def _seed_history(p: dict[str, User]) -> None:
    for driver, passenger, start, end, days_ago, reviews in (
        ("karim", "mariam", "zamalek", "zayed_north", 3,
         (("mariam", 5, "Calm driver, on time, great music."), ("karim", 4, "Friendly and punctual."))),
        ("tarek", "salma", "mohandessin", "cairo_uni", 9,
         (("salma", 4, "Nice chat, a little late."), ("tarek", 5, "Great company."))),
    ):
        # The services only accept future departures, so the ride is created for tomorrow and completed through
        # the normal flow; afterwards ONLY this demo ride's departure is moved into the past for the History page.
        ride = _ride(p[driver], start, end, _at(1, 6, 0))
        request = request_service.create_request(ride.id, p[passenger])
        request_service.accept_request(request.id, p[driver])
        chat_service.send_message(request.id, p[passenger], "Thanks, see you at the pickup point.")
        # The full trip flow: on the way, arrived, started with the passenger's one-time PIN, then completed.
        trip_service.mark_en_route(ride.id, p[driver])
        trip_service.mark_arrived(ride.id, p[driver])
        trip_service.start_trip(ride.id, p[driver], db.session.get(RideRequest, request.id).pickup_pin)
        ride_service.complete_ride(ride.id, p[driver])
        if driver == "karim":
            # Simulated payments: one paid demo-card payment, with the public TEST card number (never stored).
            payment_service.create_payment(request.id, p[passenger], "demo_card",
                                           {"card_number": WORKING_TEST_CARD, "card_expiry": "12/39", "card_cvv": "123"})
        for reviewer, rating, comment in reviews:
            review_service.create_review(ride.id, p[reviewer], rating, comment)
        ride.departure_time = _at(-days_ago, 8, 0)  # direct write, demo row only: history needs a past date
        db.session.commit()

    # A cancelled ride (cancelled through the service; its pending request closes with it).
    cancelled = _ride(p["ahmed"], "maadi", "zamalek", _at(2, 18, 0))
    request_service.create_request(cancelled.id, p["laila"])
    ride_service.cancel_ride(cancelled.id, p["ahmed"])


def _seed_instant(p: dict[str, User]) -> None:
    for key, start, end in INSTANT_DRIVERS:
        _go_online(p[key], start, end)


def _go_online(driver: User, start: str, end: str) -> Ride:
    o, d = PLACES[start], PLACES[end]
    return instant_service.go_online(driver, d[0], d[1], d[2], o[1], o[2], origin_text=o[0])


# ---- refresh-demo ------------------------------------------------------------------------------------------

class NoDemoData(Exception):
    pass


def refresh_demo() -> list[Ride]:
    """Make the instant drivers' locations fresh again (positions kept); go online again if they went offline."""
    drivers = [(key, start, end, _demo_user(key)) for key, start, end in INSTANT_DRIVERS]
    if any(driver is None for *_, driver in drivers):
        raise NoDemoData("There is no demo data. Run `flask seed-demo` first.")
    rides = []
    with _offline_routes():
        for key, start, end, driver in drivers:
            ride = instant_service.open_instant_ride(driver)
            if ride is None:
                ride = _go_online(driver, start, end)  # it was cancelled (went offline): a new open instant ride
            else:
                # Direct write, demo row only: a fresh timestamp, same position (refreshes the freshness window).
                db.session.execute(update(Ride).where(Ride.id == ride.id).values(location_updated_at=local_now()))
                db.session.commit()
                db.session.refresh(ride)
            rides.append(ride)
    return rides


# ---- Counts ------------------------------------------------------------------------------------------------

def demo_counts() -> dict:
    users = _demo_user_ids()
    if not users:
        return {"users": 0}
    rides = select(Ride).where(Ride.driver_id.in_(users))

    def count(stmt) -> int:
        return db.session.scalar(select(func.count()).select_from(stmt.subquery()))

    requests = select(RideRequest).join(Ride, RideRequest.ride_id == Ride.id).where(Ride.driver_id.in_(users))
    return {
        "users": len(users),
        "scheduled_open": count(rides.where(Ride.mode == "scheduled", Ride.status == "open")),
        "completed": count(rides.where(Ride.status == "completed")),
        "cancelled": count(rides.where(Ride.status == "cancelled")),
        "instant_open": count(rides.where(Ride.mode == "instant", Ride.status == "open")),
        "pending": count(requests.where(RideRequest.status == "pending")),
        "accepted": count(requests.where(RideRequest.status == "accepted")),
        "rejected": count(requests.where(RideRequest.status == "rejected")),
        "messages": count(select(Message).where(Message.sender_id.in_(users))),
        "reviews": count(select(Review).where(Review.reviewer_id.in_(users))),
        "unread_notifications": count(select(Notification).where(Notification.user_id.in_(users),
                                                                 Notification.is_read.is_(False))),
        "payments_paid": count(select(Payment).where(Payment.payer_id.in_(users), Payment.status == "paid")),
        "payments_pending": count(select(Payment).where(Payment.payer_id.in_(users), Payment.status == "pending")),
    }
