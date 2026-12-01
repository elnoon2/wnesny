"""One module per recorded scene. Each has record(app, browser, raw_dir) -> Recording.

Shared helpers: open a recorded page for one demo person (single scenes), and finish it into a clip."""

import time
from dataclasses import dataclass, field
from pathlib import Path

from video import appclient, editing
from video.browser import DESKTOP, SPLIT, Actor, Clock, Screencast, new_recording_context
from video.editing import SPLIT_HALF, SpeedUp

TOMORROW_HOUR = "08:30"


@dataclass
class Recording:
    """What a scene recorder returns: the clip it made and the times of its marks (seconds into the clip)."""
    clip: Path
    marks: dict[str, float] = field(default_factory=dict)
    duration: float = 0.0
    speedups: list[SpeedUp] = field(default_factory=list)   # parts played faster, shown with a badge


@dataclass
class Session:
    context: object
    page: object
    cast: Screencast
    actor: Actor


def open_session(app, browser, raw_dir: Path, key: str, email: str | None, url: str, profile: dict = DESKTOP,
                 geolocation: dict | None = None, frame_size: tuple[int, int] = (1920, 900)) -> Session:
    """A fresh context, signed in as `email` (or a visitor), on `url`, with the screencast running once the page has
    loaded (so a clip never opens on a blank page)."""
    context = new_recording_context(browser, profile, geolocation)
    if email:
        appclient.sign_in(context, app.base_url, email)
    page = context.new_page()
    page.on("dialog", lambda dialog: dialog.accept())        # the app's own "Are you sure?" confirmations
    page.goto(app.base_url + url, wait_until="networkidle")
    cast = Screencast(raw_dir / f"{key}_frames", max_size=frame_size)
    cast.start(page)
    actor = Actor(page, cast)
    actor.pause(600)
    return Session(context, page, cast, actor)


def finish_single(session: Session, raw_dir: Path, key: str, speedups=None) -> Recording:
    session.cast.stop()
    session.context.close()
    clip = editing.frames_to_clip(session.cast.frames, raw_dir / f"{key}.mp4", ended_at=session.cast.ended_at)
    return Recording(clip, dict(session.cast.marks), editing.duration_of(clip), list(speedups or []))


def tomorrow(hour: str = TOMORROW_HOUR) -> str:
    """Tomorrow at `hour`, as a datetime-local value."""
    from datetime import date, timedelta
    return f"{date.today() + timedelta(days=1):%Y-%m-%d}T{hour}"


@dataclass
class Pair:
    """Two people recorded at the same time (left: driver, right: rider), on one clock."""
    left: Session
    right: Session
    clock: Clock = field(default_factory=Clock)
    fast: list[tuple[float, float, float]] = field(default_factory=list)   # (start, end, factor), wall clock

    def mark(self, name: str) -> None:
        self.clock.mark(name)

    def speed_up_from(self) -> float:
        """Call before a wait (for example a page that refreshes itself); pass the result to speed_up_until."""
        return time.time()

    def speed_up_until(self, started: float, factor: float = 4.0) -> None:
        if time.time() - started > 1.0:
            self.fast.append((started, time.time(), factor))


def open_pair(app, browser, raw_dir: Path, key: str, left: tuple, right: tuple) -> Pair:
    """left/right = (email, url, geolocation or None). Each half is 640x560 CSS pixels at scale 1.5 = 960x840."""
    sessions = []
    for side, (email, url, geolocation) in zip(("left", "right"), (left, right)):
        sessions.append(open_session(app, browser, raw_dir, f"{key}_{side}", email, url, profile=SPLIT,
                                     geolocation=geolocation, frame_size=SPLIT_HALF))
    return Pair(*sessions)


def finish_pair(pair: Pair, raw_dir: Path, key: str) -> Recording:
    """Line the two recordings up from the later first frame, put them side by side, and convert the marks and the
    speed-ups to seconds into the joined clip."""
    pair.left.cast.stop()
    pair.right.cast.stop()
    for session in (pair.left, pair.right):
        session.context.close()
    origin = max(pair.left.cast.start_epoch, pair.right.cast.start_epoch)
    end = max(session.cast.start_epoch + session.cast.ended_at for session in (pair.left, pair.right))
    halves = []
    for side, session in (("left", pair.left), ("right", pair.right)):
        skip = origin - session.cast.start_epoch
        halves.append(editing.frames_to_clip(session.cast.frames, raw_dir / f"{key}_{side}.mp4",
                                             ended_at=end - session.cast.start_epoch, size=SPLIT_HALF,
                                             canvas=SPLIT_HALF, skip_s=skip))
    clip = editing.side_by_side(halves[0], halves[1], raw_dir / f"{key}.mp4")
    marks = {name: max(0.0, at - origin) for name, at in pair.clock.marks.items()}
    speedups = [SpeedUp(max(0.0, a - origin), b - origin, f) for a, b, f in pair.fast]
    return Recording(clip, marks, editing.duration_of(clip), speedups)
