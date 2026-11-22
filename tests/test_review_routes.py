import pytest

from app.extensions import db
from app.models import Review
from tests.factories import make_completed_ride, make_review, make_ride, make_user


@pytest.fixture
def completed(app):
    ride, driver, passenger = make_completed_ride(make_user(name="Driver Dina"), make_user(name="Passenger Pat"))
    db.session.commit()
    return ride, driver, passenger


def post_review(client, ride_id, **data):
    data.setdefault("csrf_token", client.csrf_token)
    return client.post(f"/rides/{ride_id}/review", data=data)


# Access and CSRF


@pytest.mark.parametrize("url", ["/rides/1/review", "/users/1", "/dashboard", "/history"])
def test_pages_require_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_review_post_without_csrf_token_is_rejected(completed, client_for):
    ride, _, passenger = completed

    response = client_for(passenger).post(f"/rides/{ride.id}/review", data={"rating": "5"})

    assert response.status_code == 400
    assert db.session.query(Review).count() == 0


# Review form


def test_participant_sees_form_and_submits(completed, client_for):
    ride, driver, passenger = completed
    c = client_for(passenger)

    form = c.get(f"/rides/{ride.id}/review").get_data(as_text=True)
    assert "Rate your driver</h1>" in form and '<p class="lead mb-1" id="reviewee">Driver Dina</p>' in form
    assert form.count('name="rating"') == 5

    response = post_review(c, ride.id, rating="4", comment="Great music.")

    assert response.headers["Location"] == f"/rides/{ride.id}"
    review = db.session.query(Review).one()
    assert (review.reviewer_id, review.reviewee_id, review.rating) == (passenger.id, driver.id, 4)


def test_forged_reviewee_id_is_ignored(completed, client_for):
    ride, driver, passenger = completed
    victim = make_user()
    db.session.commit()

    post_review(client_for(passenger), ride.id, rating="1", reviewee_id=str(victim.id), reviewee=str(victim.id))

    review = db.session.query(Review).one()
    assert review.reviewee_id == driver.id
    assert db.session.query(Review).filter_by(reviewee_id=victim.id).count() == 0


@pytest.mark.parametrize("rating", ["0", "6", "3.5", "abc", ""])
def test_invalid_rating_rerenders_form_with_error(completed, client_for, rating):
    ride, _, passenger = completed

    response = post_review(client_for(passenger), ride.id, rating=rating, comment="Keep me")

    html = response.get_data(as_text=True)
    assert response.status_code == 400
    assert "Please choose a rating from 1 to 5 stars." in html
    assert "Keep me" in html
    assert db.session.query(Review).count() == 0


def test_too_long_comment_rejected_via_route(completed, client_for):
    ride, _, passenger = completed

    response = post_review(client_for(passenger), ride.id, rating="5", comment="x" * 501)

    assert response.status_code == 400
    assert "at most 500 characters" in response.get_data(as_text=True)


def test_non_participant_is_redirected_with_reason(completed, client_for):
    ride, _, _ = completed

    response = client_for(make_user()).get(f"/rides/{ride.id}/review", follow_redirects=True)

    assert response.request.path == f"/rides/{ride.id}"
    assert "Only the driver and the accepted passenger" in response.get_data(as_text=True)


def test_review_on_open_ride_is_redirected_with_reason(app, client_for):
    driver = make_user()
    ride = make_ride(driver)
    db.session.commit()

    response = client_for(driver).get(f"/rides/{ride.id}/review", follow_redirects=True)

    assert "only review a ride after it has been completed" in response.get_data(as_text=True)


def test_second_review_is_redirected(completed, client_for):
    ride, _, passenger = completed
    c = client_for(passenger)
    post_review(c, ride.id, rating="5")

    response = post_review(c, ride.id, rating="1")

    assert response.status_code == 302
    assert db.session.query(Review).count() == 1


def test_missing_ride_redirects_to_rides(app, client_for):
    response = client_for(make_user()).get("/rides/999/review")

    assert response.headers["Location"] == "/rides"


# Ride page


def test_ride_page_shows_rate_button_then_given_review(completed, client_for):
    ride, driver, passenger = completed
    c = client_for(passenger)

    assert "Rate your driver" in c.get(f"/rides/{ride.id}").get_data(as_text=True)
    post_review(c, ride.id, rating="4", comment="Lovely chat about books.")

    html = c.get(f"/rides/{ride.id}").get_data(as_text=True)
    assert "Rate your driver" not in html
    assert "Your review of Driver Dina" in html and "Lovely chat about books." in html


def test_ride_page_shows_rate_passenger_to_driver(completed, client_for):
    ride, driver, _ = completed

    assert "Rate your passenger" in client_for(driver).get(f"/rides/{ride.id}").get_data(as_text=True)


def test_ride_page_has_no_rate_button_for_others_or_open_rides(completed, client_for):
    ride, driver, _ = completed
    open_ride = make_ride(driver)
    db.session.commit()

    assert "Rate your" not in client_for(make_user()).get(f"/rides/{ride.id}").get_data(as_text=True)
    assert "Rate your" not in client_for(driver).get(f"/rides/{open_ride.id}").get_data(as_text=True)


def test_ride_page_shows_driver_rating_and_profile_link(completed, client_for):
    ride, driver, passenger = completed
    make_review(ride, passenger, driver, rating=5)
    db.session.commit()

    html = client_for(make_user()).get(f"/rides/{ride.id}").get_data(as_text=True)

    assert f'href="/users/{driver.id}"' in html
    assert "5.0" in html and "(1 review)" in html


def test_incoming_requests_link_passenger_names(app, client_for):
    driver, passenger = make_user(), make_user(name="Linked Lina")
    from tests.factories import make_request
    make_request(make_ride(driver), passenger)
    db.session.commit()

    html = client_for(driver).get("/requests/incoming").get_data(as_text=True)

    assert f'<a href="/users/{passenger.id}">Linked Lina</a>' in html


# XSS


def test_script_in_comment_is_escaped_on_profile_and_ride_page(completed, client_for):
    ride, driver, passenger = completed
    payload = "<script>alert('x')</script>"
    post_review(client_for(passenger), ride.id, rating="5", comment=payload)

    for url in (f"/users/{driver.id}", f"/rides/{ride.id}"):
        viewer = driver if url.startswith("/users") else passenger
        html = client_for(viewer).get(url).get_data(as_text=True)
        assert payload not in html
        assert "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;" in html


# Public profile


def test_public_profile_shows_rating_reviews_and_never_email(completed, client_for):
    ride, driver, passenger = completed
    make_review(ride, passenger, driver, rating=4, comment="Smooth driving.")
    db.session.commit()

    html = client_for(make_user()).get(f"/users/{driver.id}").get_data(as_text=True)

    assert "Driver Dina" in html
    assert "4.0" in html and "from 1 review" in html
    assert "Smooth driving." in html and "Passenger Pat" in html
    assert driver.email not in html
    assert passenger.email not in html


def test_public_profile_without_reviews_shows_no_reviews_yet_not_zero(app, client_for):
    person = make_user(name="New Nadia")
    db.session.commit()

    html = client_for(make_user()).get(f"/users/{person.id}").get_data(as_text=True)

    assert "No reviews yet" in html
    assert "0.0" not in html
    assert "(0 reviews)" not in html


@pytest.mark.parametrize(("visibility", "visible"), [("public", True), ("matches", False), ("private", False)])
def test_public_profile_education_follows_visibility(app, client_for, visibility, visible):
    person = make_user(institution="Badya University", education_visibility=visibility)
    db.session.commit()

    html = client_for(make_user()).get(f"/users/{person.id}").get_data(as_text=True)

    assert ("Badya University" in html) is visible


def test_own_profile_always_shows_own_education(app, client_for):
    me = make_user(institution="Secret Uni", education_visibility="private")
    db.session.commit()

    assert "Secret Uni" in client_for(me).get(f"/users/{me.id}").get_data(as_text=True)


def test_unknown_user_is_404(app, client_for):
    assert client_for(make_user()).get("/users/424242").status_code == 404


def test_ratings_are_never_called_safety_or_trust(completed, client_for):
    ride, driver, passenger = completed
    make_review(ride, passenger, driver, rating=5)
    db.session.commit()
    c = client_for(passenger)

    for url in (f"/users/{driver.id}", f"/rides/{ride.id}", "/dashboard"):
        html = c.get(url).get_data(as_text=True).lower()
        html = __import__("re").sub(r"<footer.*?</footer>", "", html, flags=__import__("re").S)  # site footer links
        assert "safety" not in html and "trust" not in html
