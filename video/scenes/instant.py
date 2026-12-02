"""Scene 5, Ride now and Drive now (split screen: driver Omar left, rider Mariam right).

Before the recording: both demo "Drive now" drivers go offline, so the offer goes to Omar, who goes online on camera.
On camera: Omar's browser shares its location (set to Tahrir for this context), he sets his destination on the map
and goes online; Mariam marks the demo seed's "Ride now" trip, sees the fare and requests; the offer reaches Omar with
its countdown and he accepts; the trip runs on both screens step by step (her screen updates itself); he types her PIN,
completes the ride, and her screen offers payment and rating. Waits for a screen to update are played four times
faster with a visible badge. Locators follow templates/instant/drive.html and ride.html."""

from pathlib import Path

from video import appclient
from video.browser import DESKTOP, new_recording_context
from video.scenes import Recording, finish_pair, open_pair
from video.scenes.places import ABBASSIA, ABDEL_MONEIM_RIAD, NASR_CITY, TAHRIR

DRIVER = "omar@demo.wnesny.test"
OTHER_DRIVER = "nour@demo.wnesny.test"
RIDER = "mariam@demo.wnesny.test"
DRIVER_POSITION = {"latitude": TAHRIR[0], "longitude": TAHRIR[1], "accuracy": 15}


def both_drivers_offline(app, browser) -> None:
    """Before the recording: the seeded "Drive now" drivers stop, so Omar starts offline and Nour gets no offer."""
    for email in (DRIVER, OTHER_DRIVER):
        context = new_recording_context(browser, DESKTOP)
        appclient.sign_in(context, app.base_url, email)
        appclient.post_form(context, app.base_url, "/api/instant/offline", {}, token_page="/instant/drive")
        context.close()


def wait_for_text(page, selector: str, text: str, timeout: int = 25000) -> None:
    page.wait_for_function(f"(() => {{ const el = document.querySelector({selector!r}); "
                           f"return el && !el.hidden && el.offsetParent !== null && "
                           f"el.textContent.includes({text!r}); }})()", timeout=timeout)


def record(app, browser, raw_dir: Path) -> Recording:
    both_drivers_offline(app, browser)
    pair = open_pair(app, browser, raw_dir, "instant",
                     left=(DRIVER, "/instant/drive", DRIVER_POSITION),
                     right=(RIDER, "/instant/ride", None))
    driver, rider = pair.left.actor, pair.right.actor
    dpage, rpage = pair.left.page, pair.right.page

    pair.mark("start")
    driver.type(dpage.locator("#dest_text"), "City Stars, Nasr City")
    driver.click_map(dpage.locator('[data-picker][data-text-input="dest_text"]'), *NASR_CITY, lat_input="dest_lat")
    driver.click(dpage.locator("#online-btn"), pause_ms=1200)

    pair.mark("request")
    rider.type(rpage.locator("#pickup_text"), "Abdel Moneim Riad Square")
    rider.click_map(rpage.locator('[data-picker][data-text-input="pickup_text"]'), *ABDEL_MONEIM_RIAD,
                    lat_input="pickup_lat")
    rider.type(rpage.locator("#dropoff_text"), "Abbassia Square")
    rider.click_map(rpage.locator('[data-picker][data-text-input="dropoff_text"]'), *ABBASSIA,
                    lat_input="dropoff_lat")
    wait_for_text(rpage, "#instant-fare-total", "EGP")
    rider.scroll_to(rpage.locator("#instant-fare"), pause_ms=1500)
    rider.click(rpage.locator("#request-btn"), pause_ms=300)

    started = pair.speed_up_from()
    accept = dpage.locator("[data-accept]").first
    accept.wait_for(state="visible", timeout=25000)
    pair.speed_up_until(started)
    pair.mark("offer")
    driver.scroll_to(accept, pause_ms=2600)                     # the offer card with its countdown
    driver.click(accept, pause_ms=1200)

    pair.mark("steps")
    driver.scroll_to(dpage.locator("#trip-next"), pause_ms=400)
    driver.click(dpage.locator("#trip-next"), pause_ms=500)    # I'm on my way
    started = pair.speed_up_from()
    wait_for_text(rpage, "#live-stage", "on the way")
    pair.speed_up_until(started)
    rider.scroll_to(rpage.locator("#live-trip"), pause_ms=2600, block="start")   # her steps and the map
    driver.click(dpage.locator("#trip-next"), pause_ms=500)    # I've arrived
    started = pair.speed_up_from()
    wait_for_text(rpage, "#live-stage", "arrived")
    pair.speed_up_until(started)
    rider.scroll_to(rpage.locator("#live-pin"), pause_ms=1500)
    pin = rpage.locator("#live-pin-code").inner_text().strip()
    driver.type(dpage.locator("#trip-pin"), pin)
    driver.click(dpage.locator("#trip-start-btn"), pause_ms=1500)
    driver.click(dpage.locator("#trip-next"), pause_ms=400)    # Complete ride (the app asks to confirm)

    started = pair.speed_up_from()
    rpage.locator("#end-completed").wait_for(state="visible", timeout=25000)
    pair.speed_up_until(started)
    rider.scroll_to(rpage.locator("#end-completed"), pause_ms=200, block="start")   # "complete", rate, pay
    driver.scroll_to(dpage.locator("#state-done"), pause_ms=200, block="start")     # "Ride completed."
    pair.mark("done")
    rider.pause(4500)
    return finish_pair(pair, raw_dir, "instant")
