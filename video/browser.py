"""Recording the real app with Playwright: a sharp screencast, a visible cursor, and human-paced actions.

Why a screencast and not Playwright's own video: Playwright records at the CSS viewport size and ignores the device
scale factor, so text looks small and soft. The Chrome DevTools screencast sends frames at the full device
resolution (1280x600 CSS pixels at scale 1.5 = 1920x900), each with its own timestamp; editing.py turns them into a
constant 30 fps clip.

The app is recorded at 1920x900; editing.py adds a 180 px caption band below it, so captions never cover the app.

The cursor and the click ripple are injected with add_init_script into the RECORDING context only; the app's own code
and pages are never changed.
"""

import base64
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

DESKTOP = {"viewport": {"width": 1280, "height": 600}, "device_scale_factor": 1.5}        # -> 1920x900 frames
SPLIT = {"viewport": {"width": 640, "height": 560}, "device_scale_factor": 1.5}            # -> 960x840 per half
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}

TYPE_DELAY_MS = 45          # human-like typing speed
READ_PAUSE_MS = 900         # a pause after each action so the viewer can read
MOVE_STEPS = 18             # mouse moves in small steps so the cursor glides

CURSOR_SCRIPT = r"""
(() => {
  if (window.__wnCursor) return;
  window.__wnCursor = true;
  const style = document.createElement('style');
  style.textContent = `
    #wn-video-cursor { position: fixed; left: 0; top: 0; width: 22px; height: 22px; z-index: 2147483647;
      pointer-events: none; transform: translate(-3px, -2px); }
    .wn-video-ripple { position: fixed; z-index: 2147483646; pointer-events: none; width: 44px; height: 44px;
      margin: -22px 0 0 -22px; border-radius: 50%; border: 3px solid #0A6E69; opacity: .9;
      animation: wn-video-ripple 520ms ease-out forwards; }
    @keyframes wn-video-ripple { from { transform: scale(.3); opacity: .9 } to { transform: scale(1.4); opacity: 0 } }`;
  const cursor = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  cursor.id = 'wn-video-cursor';
  cursor.setAttribute('viewBox', '0 0 22 22');
  cursor.innerHTML = '<path d="M2 1 L2 18 L6.5 13.8 L9.6 20.5 L12.6 19.2 L9.6 12.6 L15.5 12.6 Z" ' +
                     'fill="#102A43" stroke="#FFFFFF" stroke-width="1.6" stroke-linejoin="round"/>';
  const place = (x, y) => { cursor.style.left = x + 'px'; cursor.style.top = y + 'px'; };
  const mount = () => {
    if (!document.body || document.getElementById('wn-video-cursor')) return;
    document.head.appendChild(style); document.body.appendChild(cursor);
    place(window.__wnCursorX ?? -50, window.__wnCursorY ?? -50);
  };
  document.addEventListener('DOMContentLoaded', mount); mount();
  window.addEventListener('mousemove', e => { window.__wnCursorX = e.clientX; window.__wnCursorY = e.clientY;
    place(e.clientX, e.clientY); }, true);
  window.addEventListener('mousedown', e => { const r = document.createElement('div'); r.className = 'wn-video-ripple';
    r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px'; document.body.appendChild(r);
    setTimeout(() => r.remove(), 600); }, true);
})();
"""

# Smooth scrolling for page.mouse.wheel and scrollIntoView, in the recording context only.
SMOOTH_SCROLL_SCRIPT = "document.addEventListener('DOMContentLoaded', () => " \
                       "{ document.documentElement.style.scrollBehavior = 'smooth'; });"


@dataclass
class Frame:
    path: Path
    timestamp: float            # seconds, as sent by the browser


@dataclass
class Screencast:
    """Collects the DevTools screencast frames of one page into a folder, and named time marks for the captions."""
    folder: Path
    max_size: tuple[int, int] = (1920, 900)
    frames: list[Frame] = field(default_factory=list)
    marks: dict[str, float] = field(default_factory=dict)
    ended_at: float | None = None       # seconds after the first frame when the recording stopped
    _session: object = None
    _start: float | None = None

    def start(self, page) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._session = page.context.new_cdp_session(page)
        self._session.on("Page.screencastFrame", self._on_frame)
        self._session.send("Page.startScreencast", {"format": "png", "everyNthFrame": 1,
                                                    "maxWidth": self.max_size[0], "maxHeight": self.max_size[1]})

    @property
    def start_epoch(self) -> float:
        """When the first frame was taken (seconds since the epoch), to line two recordings up."""
        if self._start is None:
            raise RuntimeError("No frame has been recorded yet.")
        return self._start

    def _on_frame(self, event: dict) -> None:
        stamp = float(event["metadata"]["timestamp"])
        if self._start is None:
            self._start = stamp
        path = self.folder / f"frame_{len(self.frames):05d}.png"
        path.write_bytes(base64.b64decode(event["data"]))
        self.frames.append(Frame(path, stamp - self._start))
        self._session.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

    def mark(self, name: str) -> None:
        """Remember when something happens, in seconds since the first frame, to time a caption against it.
        The frame timestamps are seconds since the epoch, so the wall clock lines up with them."""
        self.marks[name] = 0.0 if self._start is None else max(0.0, time.time() - self._start)

    def stop(self) -> None:
        """Stop the screencast and remember when: a still page sends no frames, so the last frame must be held
        until this moment, or a final pause would be cut off."""
        self.mark("end")
        self.ended_at = self.marks.pop("end")
        if self._session is not None:
            try:
                self._session.send("Page.stopScreencast")
            except Exception:       # the page may already be closed
                pass


def new_recording_context(browser, profile: dict, geolocation: dict | None = None):
    """A fresh browser context (own cookies) with the cursor and smooth scrolling injected."""
    options = dict(profile)
    if geolocation:
        options.update(geolocation=geolocation, permissions=["geolocation"])
    context = browser.new_context(locale="en-GB", timezone_id="Africa/Cairo", **options)
    context.add_init_script(CURSOR_SCRIPT)
    context.add_init_script(SMOOTH_SCROLL_SCRIPT)
    return context


class Clock:
    """Marks on one wall clock for a scene with two recordings (driver and rider)."""

    def __init__(self):
        self.marks: dict[str, float] = {}

    def mark(self, name: str) -> None:
        self.marks[name] = time.time()


def lng_lat_to_pixel(lat: float, lng: float, zoom: float) -> tuple[float, float]:
    """Web Mercator world pixel (256 px tiles), as Leaflet uses."""
    scale = 256 * 2 ** zoom
    x = (lng + 180) / 360 * scale
    sin = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + sin) / (1 - sin)) / (4 * math.pi)) * scale
    return x, y


class Actor:
    """One person on screen: a page plus calm, human-paced actions (move, click, type, scroll, read)."""

    def __init__(self, page, cast: Screencast):
        self.page = page
        self.cast = cast
        self.mouse_xy = (640.0, 300.0)

    def pause(self, ms: int = READ_PAUSE_MS) -> None:
        self.page.wait_for_timeout(ms)

    def move_to(self, locator) -> tuple[float, float]:
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is None:
            raise RuntimeError("The element to point at is not visible.")
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.page.mouse.move(x, y, steps=MOVE_STEPS)
        self.mouse_xy = (x, y)
        return x, y

    def click(self, locator, pause_ms: int = READ_PAUSE_MS) -> None:
        self.move_to(locator)
        self.page.wait_for_timeout(180)
        locator.click()
        self.pause(pause_ms)

    def type(self, locator, text: str, pause_ms: int = 350) -> None:
        self.click(locator, pause_ms=150)
        locator.press_sequentially(text, delay=TYPE_DELAY_MS)
        self.pause(pause_ms)

    def scroll_to(self, locator, pause_ms: int = READ_PAUSE_MS, block: str = "center") -> None:
        """Scroll smoothly until the element is in view ("center", or "start" to put its top first)."""
        locator.evaluate(f"el => el.scrollIntoView({{behavior: 'smooth', block: '{block}'}})")
        self.page.wait_for_timeout(700)
        self.pause(pause_ms)

    def click_map(self, picker, lat: float, lng: float, lat_input: str, tolerance_m: float = 250) -> None:
        """Click a point on a picker's map. The map starts at the app's configured centre and zoom (map_config),
        so the pixel follows from Web Mercator. Afterwards the coordinate the app stored is checked."""
        area = picker.locator("[data-map]")
        area.evaluate("el => el.scrollIntoView({behavior: 'smooth', block: 'center'})")   # the whole map in view
        self.page.wait_for_timeout(900)                  # the scroll, the tiles and the coverage circles
        box = area.bounding_box()
        config = self.page.evaluate("JSON.parse(document.getElementById('map-config').textContent)")
        cx, cy = lng_lat_to_pixel(config["center"][0], config["center"][1], config["zoom"])
        tx, ty = lng_lat_to_pixel(lat, lng, config["zoom"])
        x, y = box["x"] + box["width"] / 2 + (tx - cx), box["y"] + box["height"] / 2 + (ty - cy)
        if not (box["x"] < x < box["x"] + box["width"] and box["y"] < y < box["y"] + box["height"]):
            raise RuntimeError(f"({lat}, {lng}) is outside the visible map.")
        self.page.mouse.move(x, y, steps=MOVE_STEPS)
        self.page.wait_for_timeout(200)
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(500)
        stored_lat = float(self.page.locator(f"#{lat_input}").input_value())
        if abs(stored_lat - lat) * 111_000 > tolerance_m:
            raise RuntimeError(f"Map click landed at latitude {stored_lat}, wanted {lat}.")
        self.pause(500)

    def goto(self, url: str, pause_ms: int = READ_PAUSE_MS) -> None:
        self.page.goto(url, wait_until="networkidle")
        self.pause(pause_ms)
