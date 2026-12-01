"""Scene 4, accept and the trip (split screen: driver Karim left, rider Mariam right).

Before the recording: Karim publishes El Matareya -> Tahrir and Mariam requests it with a price for her part (the same
two steps the page uses: see the price, then confirm). On camera: Karim sees the request with the measured detour and
accepts; Mariam's page shows the trip and her PIN; Karim shares his location and moves the trip step by step (her page
updates itself), types her PIN to start and completes the ride; she pays with the demo card; both rate each other.

Waits for a page to refresh itself are played four times faster with a visible badge."""

import re
from pathlib import Path

from video import appclient
from video.browser import DESKTOP, new_recording_context
from video.scenes import Recording, finish_pair, open_pair
from video.scenes.find import DRIVER, RIDER, publish_ride
from video.scenes.places import MATAREYA, QOBBA, RAMSES

POINTS = {"pickup_text": "Hadayek El Qobba", "pickup_lat": QOBBA[0], "pickup_lng": QOBBA[1],
          "dropoff_text": "Ramses Square", "dropoff_lat": RAMSES[0], "dropoff_lng": RAMSES[1]}
DRIVER_POSITION = {"latitude": 30.1050, "longitude": 31.3000, "accuracy": 20}   # on the way to the pickup
TEST_CARD = "4242 4242 4242 4242"     # the app's published test card (no real card is ever used)


def request_with_price(app, browser, ride_id: int) -> None:
    """Before the recording: Mariam sees her price and confirms the request at that price."""
    context = new_recording_context(browser, DESKTOP)
    appclient.sign_in(context, app.base_url, RIDER)
    path = f"/rides/{ride_id}/request"
    appclient.post_form(context, app.base_url, path, POINTS, token_page=f"/rides/{ride_id}")
    page_text = context.request.get(f"{app.base_url}/rides/{ride_id}").text()
    quote = re.search(r'name="quote_id" value="(\d+)"', page_text)
    if not quote:
        raise RuntimeError("No price was shown for the request.")
    appclient.post_form(context, app.base_url, path, {**POINTS, "quote_id": quote.group(1)},
                        token_page=f"/rides/{ride_id}")
    context.close()


def record(app, browser, raw_dir: Path) -> Recording:
    ride_id = publish_ride(app, browser)
    request_with_price(app, browser, ride_id)
    pair = open_pair(app, browser, raw_dir, "trip",
                     left=(DRIVER, "/requests/incoming", DRIVER_POSITION),
                     right=(RIDER, f"/rides/{ride_id}", None))
    driver, rider = pair.left.actor, pair.right.actor
    dpage, rpage = pair.left.page, pair.right.page

    pair.mark("start")
    driver.scroll_to(dpage.get_by_text("measured on the road").first, pause_ms=2500)
    driver.click(dpage.get_by_role("button", name="Accept").first, pause_ms=1200)
    rider.pause(300)
    rpage.reload(wait_until="networkidle")                       # Mariam refreshes her ride page
    rider.scroll_to(rpage.locator("#trip"), pause_ms=1500)

    driver.goto(f"{app.base_url}/rides/{ride_id}", pause_ms=600)
    driver.scroll_to(dpage.locator("#trip"), pause_ms=500)
    driver.click(dpage.locator("#share-start"), pause_ms=600)    # the browser's location (set for this context)
    pair.mark("stages")
    driver.click(dpage.locator("#trip-next"), pause_ms=600)      # I'm on my way
    started = pair.speed_up_from()
    rpage.wait_for_function("document.querySelector('#trip-stage') && "
                            "document.querySelector('#trip-stage').textContent.includes('on the way')", timeout=20000)
    pair.speed_up_until(started)
    rider.scroll_to(rpage.locator("#ride-tracking"), pause_ms=3000)

    driver.scroll_to(dpage.locator("#trip"), pause_ms=300)
    driver.click(dpage.locator("#trip-next"), pause_ms=600)      # I've arrived
    started = pair.speed_up_from()
    rpage.wait_for_function("document.querySelector('#trip-stage') && "
                            "document.querySelector('#trip-stage').textContent.includes('arrived')", timeout=20000)
    pair.speed_up_until(started)
    rider.scroll_to(rpage.locator("#pickup-pin"), pause_ms=600)
    pair.mark("pin")
    pin = rpage.locator(".wn-pin__code").inner_text().strip()
    rider.pause(1500)
    driver.scroll_to(dpage.locator("#pin"), pause_ms=300)
    driver.type(dpage.locator("#pin"), pin)
    driver.click(dpage.get_by_role("button", name="Start ride"), pause_ms=900)

    rider.click(rpage.get_by_role("link", name=re.compile("Open chat")), pause_ms=500)
    pair.mark("chat")
    rider.type(rpage.locator("#chat-input"), "Thanks! I'm in the car.")
    rider.click(rpage.locator("#chat-send"), pause_ms=1500)

    driver.scroll_to(dpage.get_by_role("button", name="Complete ride"), pause_ms=300)
    driver.click(dpage.get_by_role("button", name="Complete ride"), pause_ms=900)
    rider.goto(f"{app.base_url}/rides/{ride_id}#contribution", pause_ms=600)
    rider.scroll_to(rpage.locator("[data-pay-form]"), pause_ms=400)
    pair.mark("pay")
    rider.click(rpage.locator("[data-pay-form]").get_by_text("Demo card", exact=True), pause_ms=400)
    rider.type(rpage.get_by_label("Card number"), TEST_CARD)
    rider.type(rpage.get_by_label("Expiry (MM/YY)"), "12/30")
    rider.type(rpage.get_by_label("CVV"), "123")
    rider.click(rpage.locator("[data-pay-button]"), pause_ms=2200)

    pair.mark("rate")
    for actor, page, comment in ((driver, dpage, "Friendly and on time."), (rider, rpage, "Great company.")):
        actor.goto(f"{app.base_url}/rides/{ride_id}/review", pause_ms=300)
        actor.click(page.locator('label[for="rating-5"]'), pause_ms=200)
        actor.type(page.get_by_label("Comment"), comment, pause_ms=200)
        actor.click(page.get_by_role("button", name="Submit rating"), pause_ms=300)
    rider.pause(2200)
    return finish_pair(pair, raw_dir, "trip")
