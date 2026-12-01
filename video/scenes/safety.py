"""Scene 6, privacy and reports: three short shots joined with cuts.

1. Mariam opens another demo user's profile; the "More" menu holds Report and Block; she sends a report.
2. The demo admin sees it on the reports page.
3. A third demo user (Hana) opens a ride that Mariam has requested: the ride is visible, Mariam's pickup and drop-off
   are not (request_service.private_points shows them only to that rider and the ride's driver).
Locators follow templates/users/profile.html, safety/report.html and admin/reports.html."""

import re
from pathlib import Path

from video import appclient, editing
from video.browser import DESKTOP, new_recording_context
from video.scenes import Recording, finish_single, open_session
from video.scenes.find import publish_ride
from video.scenes.trip import request_with_price

RIDER = "mariam@demo.wnesny.test"
REPORTED_NAME = "Youssef Mahmoud"            # a demo rider (app/services/demo_seed.py)
ADMIN = "admin@demo.wnesny.test"
THIRD_USER = "hana@demo.wnesny.test"


def user_id_of(app, browser, name: str) -> int:
    """Before the recording: find a demo user's profile id by name (profiles are /users/<id>)."""
    context = new_recording_context(browser, DESKTOP)
    appclient.sign_in(context, app.base_url, RIDER)
    try:
        for user_id in range(1, 40):
            response = context.request.get(f"{app.base_url}/users/{user_id}")
            if response.ok and re.search(rf"<h1[^>]*>\s*{re.escape(name)}", response.text()):
                return user_id
    finally:
        context.close()
    raise RuntimeError(f"No demo user named {name}.")


def record(app, browser, raw_dir: Path) -> Recording:
    reported_id = user_id_of(app, browser, REPORTED_NAME)
    ride_id = publish_ride(app, browser)
    request_with_price(app, browser, ride_id)
    clips, marks, offset = [], {}, 0.0

    s = open_session(app, browser, raw_dir, "safety_report", RIDER, f"/users/{reported_id}")
    s.cast.mark("start")
    s.actor.click(s.page.get_by_role("button", name="More"), pause_ms=1000)
    s.actor.click(s.page.get_by_role("link", name="Report"), pause_ms=300)
    s.page.wait_for_load_state("networkidle")
    s.actor.click(s.page.locator('label[for="reason-other"]'), pause_ms=200)      # reason "Other"
    s.actor.type(s.page.get_by_label("What happened?"), "Demo report.", pause_ms=200)
    s.actor.click(s.page.get_by_role("button", name="Send report"), pause_ms=1000)
    part = finish_single(s, raw_dir, "safety_report")
    clips.append(part.clip)
    marks.update({name: at + offset for name, at in part.marks.items()})
    offset += part.duration

    s = open_session(app, browser, raw_dir, "safety_admin", ADMIN, "/admin/reports")
    s.cast.mark("admin")
    s.actor.scroll_to(s.page.get_by_text("Demo report.").first, pause_ms=2600)
    part = finish_single(s, raw_dir, "safety_admin")
    clips.append(part.clip)
    marks.update({name: at + offset for name, at in part.marks.items()})
    offset += part.duration

    s = open_session(app, browser, raw_dir, "safety_privacy", THIRD_USER, f"/rides/{ride_id}")
    s.cast.mark("privacy")
    s.actor.pause(3800)
    part = finish_single(s, raw_dir, "safety_privacy")
    clips.append(part.clip)
    marks.update({name: at + offset for name, at in part.marks.items()})

    clip = editing.concat_clips(clips, raw_dir / "safety.mp4")
    return Recording(clip, marks, editing.duration_of(clip))
