"""Scene 3, find a ride: the demo rider Mariam marks a pickup (Hadayek El Qobba) and a drop-off (Ramses) on the map
and searches. Only rides that pass the 12 rules are listed, ranked by the Naive Bayes estimate with plain-language
reasons; the note under the list explains the percentage. She opens Karim's ride from El Matareya to Tahrir (published
before the recording), marks her own pickup and drop-off so the price is for her part, and sends the request.

Locators follow templates/rides/list.html, rides/_macros.html and rides/detail.html."""

from pathlib import Path

from video import appclient
from video.browser import DESKTOP, new_recording_context
from video.scenes import Recording, finish_single, open_session, tomorrow
from video.scenes.places import MATAREYA, QOBBA, RAMSES, TAHRIR

DRIVER = "karim@demo.wnesny.test"
RIDER = "mariam@demo.wnesny.test"


def publish_ride(app, browser) -> int:
    """Before the recording: Karim publishes the ride El Matareya -> Tahrir, tomorrow 08:30 (as in scene 2)."""
    context = new_recording_context(browser, DESKTOP)
    appclient.sign_in(context, app.base_url, DRIVER)
    url = appclient.post_form(context, app.base_url, "/rides/new", {
        "origin": "El Matareya Square", "destination": "Tahrir Square", "departure_time": tomorrow(),
        "origin_lat": MATAREYA[0], "origin_lng": MATAREYA[1], "destination_lat": TAHRIR[0],
        "destination_lng": TAHRIR[1], "conversation_style": "talkative"})
    context.close()
    return appclient.last_id(url, "rides")


def record(app, browser, raw_dir: Path) -> Recording:
    ride_id = publish_ride(app, browser)
    s = open_session(app, browser, raw_dir, "find", RIDER, "/rides")
    page, me, cast = s.page, s.actor, s.cast
    cast.mark("start")

    me.click(page.get_by_role("button", name="Choose your pickup and drop-off on the map"), pause_ms=500)
    me.type(page.get_by_label("Pickup point", exact=True), "Hadayek El Qobba")
    me.click_map(page.locator('[data-picker][data-text-input="pickup_label"]'), *QOBBA, lat_input="pickup_lat")
    me.type(page.get_by_label("Drop-off point", exact=True), "Ramses Square")
    me.click_map(page.locator('[data-picker][data-text-input="dropoff_label"]'), *RAMSES, lat_input="dropoff_lat")
    me.click(page.locator("#search-form button[type=submit]"), pause_ms=200)   # the form's own Search, not a map's

    page.wait_for_load_state("networkidle")
    # First the heading and the note under it, then a card's match percentage with its reasons.
    me.scroll_to(page.get_by_text("best matches first").first, pause_ms=300)
    cast.mark("ranked")
    me.pause(4600)
    me.scroll_to(page.locator(".wn-match").first, pause_ms=300)
    cast.mark("note")
    me.pause(5800)

    ride_link = page.locator(f'a[href^="/rides/{ride_id}?"]').first          # the card's link carries the points
    me.click(ride_link, pause_ms=200)
    page.wait_for_load_state("networkidle")
    # The ride page prices the whole ride until the rider marks her own points (the search points are not
    # carried into the request form), so she marks them here and the price updates to her part.
    me.scroll_to(page.locator("#join"), pause_ms=300)
    me.click(page.get_by_role("button", name="Pick your pickup and drop-off on the map"), pause_ms=400)
    me.type(page.locator("#pickup_text"), "Hadayek El Qobba")
    me.click_map(page.locator('[data-picker][data-text-input="pickup_text"]'), *QOBBA, lat_input="pickup_lat")
    me.type(page.locator("#dropoff_text"), "Ramses Square")
    me.click_map(page.locator('[data-picker][data-text-input="dropoff_text"]'), *RAMSES, lat_input="dropoff_lat")
    submit = page.locator("#request-submit")
    page.wait_for_function("document.querySelector('[data-fare-basis]') && "
                           "document.querySelector('[data-fare-basis]').textContent.includes('From your pickup to your drop-off')",
                           timeout=20000)
    me.scroll_to(page.locator("#fare-box"), pause_ms=300)
    cast.mark("request")
    me.pause(3800)
    me.click(submit, pause_ms=200)
    page.wait_for_load_state("networkidle")
    me.pause(2600)
    return finish_single(s, raw_dir, "find")
