"""Scene 1, account and profile: a new demo rider registers, answers the five questions, keeps the suggested
interests with her field of study, and the profile shows the optional, private-by-default education section.

Every locator uses the label or role the real template renders (templates/auth/register.html,
onboarding/questions.html, onboarding/review.html, profile/edit.html)."""

from pathlib import Path

from video import editing
from video.browser import DESKTOP, Actor, Screencast, new_recording_context
from video.scenes import Recording

# A made-up person on the demo domain (seed-demo removes every @demo.wnesny.test account on the next run).
NAME = "Nadia Samir"
EMAIL = "nadia@demo.wnesny.test"
PASSWORD = "ride2026demo"                  # typed into a masked field; the demo copy is deleted afterwards


def record(app, browser, raw_dir: Path) -> Recording:
    context = new_recording_context(browser, DESKTOP)
    page = context.new_page()
    page.goto(app.base_url + "/register", wait_until="networkidle")   # load first: the clip never opens on a blank page
    cast = Screencast(raw_dir / "account_frames")
    cast.start(page)
    me = Actor(page, cast)
    me.pause(700)
    cast.mark("register")
    me.type(page.get_by_label("Name", exact=True), NAME)
    me.type(page.get_by_label("Email", exact=True), EMAIL)
    me.type(page.get_by_label("Password", exact=True), PASSWORD)
    me.click(page.get_by_label("Female", exact=True), pause_ms=400)
    me.click(page.get_by_text("Talkative", exact=True), pause_ms=500)
    terms = page.get_by_label("I am 18 or older")
    me.scroll_to(terms, pause_ms=200)
    cast.mark("terms")
    me.click(terms, pause_ms=600)
    me.click(page.get_by_role("button", name="Create an account"), pause_ms=200)

    page.wait_for_url("**/welcome/interests")
    me.pause(500)
    cast.mark("questions")
    me.click(page.get_by_label("Outdoors or on the move"), pause_ms=300)
    cast.mark("fill_start")
    me.type(page.get_by_role("textbox", name="What could you talk about for hours and still enjoy it?"),
            "Football, old films and travel")
    me.type(page.get_by_role("textbox", name="What was the last activity you tried and enjoyed?"),
            "I tried padel last week")
    me.click(page.get_by_label("A match or sports"), pause_ms=300)
    me.click(page.get_by_label("I like to chat"), pause_ms=400)
    cast.mark("fill_end")
    me.click(page.get_by_role("button", name="See my suggestions"), pause_ms=200)

    page.wait_for_url("**/profile/interests/suggestions")
    me.pause(600)
    cast.mark("suggestions")
    # The suggested interests stay on screen for the whole caption about them, then they are kept as they are.
    me.scroll_to(page.get_by_role("heading", name="Suggested interests"), pause_ms=5200)
    me.click(page.get_by_role("button", name="Save"), pause_ms=200)

    page.wait_for_url("**/profile")
    me.pause(800)
    # Scroll until the "Who can see your education?" control (set to "Only me") is on screen, then mark: the
    # caption about it appears only while it is visible.
    me.scroll_to(page.get_by_text("Who can see your education?"), pause_ms=200)
    cast.mark("education")
    me.pause(4600)

    cast.stop()
    context.close()
    clip = editing.frames_to_clip(cast.frames, raw_dir / "account.mp4", ended_at=cast.ended_at)
    # No speed-up here: filling in the questions takes about three seconds, too short for a readable x2 badge.
    return Recording(clip, dict(cast.marks), editing.duration_of(clip))
