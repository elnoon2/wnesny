"""Scene 2, offer a ride: the demo driver Karim marks El Matareya and Tahrir on the map (the shaded circles show the
covered area), sets tomorrow 08:30 and a conversation style, and publishes; the ride page shows the road route
(from the routing server) on the map. Locators follow templates/rides/new.html."""

from pathlib import Path

from video.scenes import Recording, finish_single, open_session, tomorrow
from video.scenes.places import MATAREYA, TAHRIR

DRIVER = "karim@demo.wnesny.test"


def record(app, browser, raw_dir: Path) -> Recording:
    s = open_session(app, browser, raw_dir, "offer", DRIVER, "/rides/new")
    page, me, cast = s.page, s.actor, s.cast
    cast.mark("start")

    # Type the place first: then a map click never asks the (offline) place search for a name.
    me.type(page.get_by_label("From", exact=True), "El Matareya Square")
    me.click(page.get_by_text("Mark the start on the map"), pause_ms=500)
    start_picker = page.locator('[data-picker][data-text-input="origin"]')
    cast.mark("covered")
    me.click_map(start_picker, *MATAREYA, lat_input="origin_lat")

    me.type(page.get_by_label("To", exact=True), "Tahrir Square")
    me.click(page.get_by_text("Mark the destination on the map"), pause_ms=500)
    end_picker = page.locator('[data-picker][data-text-input="destination"]')
    me.click_map(end_picker, *TAHRIR, lat_input="destination_lat")

    when = page.get_by_label("Departure date and time")
    me.scroll_to(when, pause_ms=200)
    cast.mark("details")
    me.click(when, pause_ms=200)
    when.fill(tomorrow())
    me.pause(500)
    me.click(page.get_by_text("Talkative", exact=True), pause_ms=900)
    me.click(page.get_by_role("button", name="Publish ride"), pause_ms=200)

    page.wait_for_url("**/rides/*")
    page.wait_for_load_state("networkidle")
    me.pause(400)
    cast.mark("published")
    me.pause(4200)
    return finish_single(s, raw_dir, "offer")
