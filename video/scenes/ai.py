"""Scene 7, AI results: the results page (the pre-registered H1 test on held-out simulated data), the "Try the model"
form with real inputs and its answer, then the AI demo page (fare and interest experiments on synthetic data).
Locators follow templates/matching/demo.html and ai/demo.html."""

from pathlib import Path

from video.scenes import Recording, finish_single, open_session

USER = "mariam@demo.wnesny.test"


def record(app, browser, raw_dir: Path) -> Recording:
    s = open_session(app, browser, raw_dir, "ai", USER, "/matching-demo")
    page, me, cast = s.page, s.actor, s.cast
    me.scroll_to(page.locator("#h1-verdict"), pause_ms=200)          # "Hypothesis H1: supported" in view
    cast.mark("start")
    me.pause(4200)

    form = page.locator("#try-model")
    me.scroll_to(form, pause_ms=300, block="start")
    for side in ("a", "b"):                                   # two shared interests
        me.click(form.locator(f'label[for="{side}_interest_3"]'), pause_ms=120)
        me.click(form.locator(f'label[for="{side}_interest_5"]'), pause_ms=120)
    me.type(page.locator("#detour_min"), "3", pause_ms=100)
    me.type(page.locator("#gap_min"), "5", pause_ms=100)
    me.type(page.locator("#trip_km"), "12", pause_ms=100)
    me.click(page.get_by_role("button", name="Score this pair"), pause_ms=200)
    page.wait_for_load_state("networkidle")
    me.scroll_to(page.locator("#try-result h3"), pause_ms=300)      # "N% match ...", the prior and the reasons
    cast.mark("try")
    me.pause(4400)

    me.goto(app.base_url + "/ai-demo", pause_ms=300)
    cast.mark("fares")
    me.pause(3800)
    return finish_single(s, raw_dir, "ai")
