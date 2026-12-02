"""Scene 8, phone view: the same app at phone width (390x844 CSS pixels, scale 2), shown in the middle of the frame
above the caption band. Mariam opens Find a ride and scrolls the list."""

from pathlib import Path

from video import editing
from video.browser import PHONE
from video.scenes import Recording, open_session

USER = "mariam@demo.wnesny.test"
PHONE_SIZE = (416, 900)          # 780x1688 frames scaled to the 900 px app area


def record(app, browser, raw_dir: Path) -> Recording:
    s = open_session(app, browser, raw_dir, "phone", USER, "/rides", profile=PHONE, frame_size=(780, 1688))
    s.cast.mark("start")
    s.page.mouse.wheel(0, 500)
    s.actor.pause(2200)
    s.page.mouse.wheel(0, 500)
    s.actor.pause(2200)
    s.cast.stop()
    s.context.close()
    phone = editing.frames_to_clip(s.cast.frames, raw_dir / "phone_raw.mp4", ended_at=s.cast.ended_at,
                                   size=PHONE_SIZE, canvas=PHONE_SIZE)
    clip = editing.center_phone(phone, raw_dir / "phone.mp4")
    return Recording(clip, dict(s.cast.marks), editing.duration_of(clip))
