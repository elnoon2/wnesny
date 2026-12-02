"""Title card, closing card, caption panel and progress bar: small HTML pages rendered to PNG by the same Chromium.

Design (docs/design-system.md): the app's own tokens from app/static/css/theme.css, the self-hosted Overpass
(display) and Atkinson Hyperlegible Next (text) fonts, and the logo file from app/static/brand/, on Paper only.
No decoration without a meaning: the band under the app names the scene and carries the caption, so a caption never
covers the app; the thin teal bar at the bottom is the video's progress. Amber is reserved for "live" (Ride now), as in the app.
"""

import html
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC = PROJECT_ROOT / "app" / "static"
CONFIG_FILE = Path(__file__).resolve().parent / "config.json"
WIDTH, HEIGHT = 1920, 1080
MARGIN_X = 160                     # left and right margin, well inside the picture edge

TOKENS = {"paper": "#F4F7F6", "surface": "#FFFFFF", "ink": "#102A43", "muted": "#4F5F6B", "teal": "#0A6E69",
          "teal_tint": "#E2F0EE", "amber": "#F2A900", "rule": "#D5DEDC"}


def load_config(path: Path = CONFIG_FILE) -> dict:
    """The title and team placeholders. Names are never invented: whatever the file says is shown."""
    config = json.loads(path.read_text(encoding="utf-8"))
    for key in ("title", "course", "school", "team", "supervisor", "team_number"):
        if key not in config:
            raise KeyError(f"video/config.json has no {key!r}.")
    return config


def _font_faces() -> str:
    faces = [("Atkinson Hyperlegible Next", 400, "atkinson-hyperlegible-next-latin-400-normal.woff2"),
             ("Atkinson Hyperlegible Next", 700, "atkinson-hyperlegible-next-latin-700-normal.woff2"),
             ("Overpass", 600, "overpass-latin-600-normal.woff2"),
             ("Overpass", 800, "overpass-latin-800-normal.woff2")]
    return "\n".join(f'@font-face {{ font-family: "{family}"; font-weight: {weight}; '
                     f'src: url("{(STATIC / "fonts" / name).as_uri()}") format("woff2"); }}'
                     for family, weight, name in faces)


def _page(body: str, css: str, transparent: bool = False) -> str:
    background = "transparent" if transparent else TOKENS["paper"]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
{_font_faces()}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {WIDTH}px; height: {HEIGHT}px; background: {background}; overflow: hidden; }}
body {{ font-family: "Atkinson Hyperlegible Next", sans-serif; color: {TOKENS["ink"]};
        -webkit-font-smoothing: antialiased; }}
{css}
</style></head><body>{body}</body></html>"""


def _logo_tag(height_px: int) -> str:
    return f'<img class="logo" src="{(STATIC / "brand" / "wnesny-logo.svg").as_uri()}" alt="Wnesny" ' \
           f'style="height:{height_px}px">'


def _team_lines(config: dict) -> str:
    team = " · ".join(html.escape(name) for name in config["team"])
    return (f'<p class="team">{html.escape(config["team_number"])} · {team}</p>'
            f'<p class="meta">Supervisor: {html.escape(config["supervisor"])}</p>')


CARD_CSS = f"""
.card {{ position: absolute; left: {MARGIN_X}px; right: {MARGIN_X}px; top: 0; bottom: 0; display: flex;
         flex-direction: column; justify-content: center; align-items: flex-start; }}
.logo {{ display: block; width: auto; margin-bottom: 56px; }}
h1 {{ font-family: "Overpass", sans-serif; font-weight: 800; font-size: 84px; line-height: 1.05;
      letter-spacing: -0.01em; max-width: 1400px; }}
.tagline {{ font-size: 38px; line-height: 1.35; color: {TOKENS["muted"]}; margin-top: 24px; max-width: 1300px; }}
.rule {{ width: 120px; height: 6px; background: {TOKENS["teal"]}; margin: 56px 0 40px; }}
.course, .team, .meta {{ font-size: 30px; line-height: 1.5; }}
.course {{ font-weight: 700; }}
.meta {{ color: {TOKENS["muted"]}; }}
.list {{ font-size: 36px; line-height: 1.55; margin-top: 8px; }}
.list li {{ list-style: none; padding-left: 40px; position: relative; }}
.list li::before {{ content: ""; position: absolute; left: 0; top: 0.62em; width: 18px; height: 6px;
                    background: {TOKENS["teal"]}; }}
.stack {{ font-size: 30px; color: {TOKENS["muted"]}; margin-top: 32px; }}
"""


def title_card_html(config: dict) -> str:
    body = (f'<main class="card">{_logo_tag(112)}<h1>{html.escape(config["title"])}</h1>'
            f'<p class="tagline">{html.escape(config.get("tagline", ""))}</p><div class="rule"></div>'
            f'<p class="course">{html.escape(config["course"])}</p><p class="meta">{html.escape(config["school"])}</p>'
            f'{_team_lines(config)}</main>')
    return _page(body, CARD_CSS)


def closing_card_html(config: dict, built: list[str], stack: str) -> str:
    items = "".join(f"<li>{html.escape(line)}</li>" for line in built)
    body = (f'<main class="card">{_logo_tag(88)}<h1>What we built</h1><ul class="list">{items}</ul>'
            f'<p class="stack">{html.escape(stack)}</p><div class="rule"></div>{_team_lines(config)}</main>')
    return _page(body, CARD_CSS)


BAND_TOP = 900                     # the app is recorded at 1920x900; the band fills the 180 px below it

BAND_CSS = f"""
.band {{ position: absolute; left: 0; right: 0; top: {BAND_TOP}px; bottom: 0; background: {TOKENS["surface"]};
         border-top: 2px solid {TOKENS["rule"]}; }}
.chapter {{ position: absolute; left: {MARGIN_X}px; top: {BAND_TOP + 22}px; font-family: "Overpass", sans-serif;
            font-weight: 800; font-size: 22px; letter-spacing: 0.06em; text-transform: uppercase;
            color: {TOKENS["teal"]}; }}
.chapter .number {{ margin-right: 16px; }}
.live .chapter {{ color: #8A6100; }}
.text {{ position: absolute; left: {MARGIN_X}px; top: {BAND_TOP + 58}px; width: {WIDTH - 2 * MARGIN_X}px;
         font-size: 34px; line-height: 1.3; color: {TOKENS["ink"]}; text-wrap: balance; }}
.keep {{ white-space: nowrap; }}
"""


def _keep_hyphenated_words(text: str) -> str:
    """Escape the text and keep words such as "Franco-Arabic" on one line (no break at the hyphen)."""
    words = []
    for word in text.split(" "):
        escaped = html.escape(word)
        words.append(f'<span class="keep">{escaped}</span>' if "-" in word.strip("-") else escaped)
    return " ".join(words)


def band_html(chapter: str, number: int | None = None, live: bool = False) -> str:
    """The caption band under the app: white like the app's header, with the scene number and name. Amber text
    marks only the live (Ride now) scene, as in the app."""
    eyebrow = (f'<span class="number">{number}</span>' if number is not None else "") + html.escape(chapter)
    body = f'<div class="{"live" if live else ""}"><div class="band"></div><p class="chapter">{eyebrow}</p></div>'
    return _page(body, BAND_CSS, transparent=True)


def caption_html(text: str) -> str:
    """One caption sentence, placed in the band under the scene name (rendered on a transparent page)."""
    return _page(f'<p class="text">{_keep_hyphenated_words(text)}</p>', BAND_CSS, transparent=True)


def split_labels_html(left: str, right: str) -> str:
    """The 60 px strip above a two-person scene: who is on each side, and a thin line between the two halves."""
    css = f"""
.strip {{ position: absolute; left: 0; right: 0; top: 0; height: 60px; background: {TOKENS["surface"]};
          border-bottom: 2px solid {TOKENS["rule"]}; }}
.label {{ position: absolute; top: 14px; font-family: "Overpass", sans-serif; font-weight: 800; font-size: 26px;
          color: {TOKENS["ink"]}; }}
.left {{ left: 40px; }} .right {{ left: 1000px; }}
.divider {{ position: absolute; left: 959px; width: 2px; top: 0; height: {BAND_TOP}px; background: {TOKENS["rule"]}; }}
"""
    body = (f'<div class="strip"></div><div class="divider"></div>'
            f'<p class="label left">{html.escape(left)}</p><p class="label right">{html.escape(right)}</p>')
    return _page(body, css, transparent=True)


def progress_bar_html() -> str:
    """A full-width teal bar; editing.py slides it in from the left as the video plays."""
    css = f".bar {{ position: absolute; left: 0; right: 0; bottom: 0; height: 6px; background: {TOKENS['teal']}; }}"
    return _page('<div class="bar"></div>', css, transparent=True)


def speed_badge_html(label: str = "×4") -> str:
    """The badge shown while a wait is sped up."""
    css = (f".badge {{ position: absolute; right: {MARGIN_X}px; top: 120px; background: {TOKENS['ink']}; "
           f"color: {TOKENS['surface']}; font-family: 'Overpass', sans-serif; font-weight: 800; font-size: 40px; "
           f"padding: 8px 22px; border-radius: 8px; }}")
    return _page(f'<div class="badge">{html.escape(label)}</div>', css, transparent=True)


def render_png(browser, page_html: str, out: Path, transparent: bool) -> Path:
    """Render one card or overlay at exactly 1920x1080 and device scale 1 (deterministic)."""
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    source = out.with_suffix(".html")
    source.write_text(page_html, encoding="utf-8")
    context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
    page = context.new_page()
    page.goto(source.as_uri())
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(150)
    page.screenshot(path=str(out), omit_background=transparent, animations="disabled")
    context.close()
    return out
