"""Build the Wnesny demo video from the scripted scenes.

    venv-video\\Scripts\\python -m video.make_video                      # record every scene, then edit the full video
    venv-video\\Scripts\\python -m video.make_video --list               # the scenes and whether a clip exists
    venv-video\\Scripts\\python -m video.make_video --scene trip         # re-record one scene, then re-edit the video
    venv-video\\Scripts\\python -m video.make_video --scene trip --no-assemble   # only that scene's clip
    venv-video\\Scripts\\python -m video.make_video --assemble           # re-edit from the clips already recorded
    venv-video\\Scripts\\python -m video.make_video --reedit trip        # new captions/labels, no new recording
    venv-video\\Scripts\\python -m video.make_video --storyboard         # rewrite storyboard.md and narration_script.md

Every scene is recorded against its own throwaway copy of the app (video/scratch_app.py): a fresh database seeded
with the demo data, on a spare port. The project's database is never used.
"""

import argparse
import importlib
import json
import os
import sys
from pathlib import Path

VIDEO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = VIDEO_DIR.parent
RAW_DIR = VIDEO_DIR / "raw"
OUT_DIR = VIDEO_DIR / "out"
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(PROJECT_ROOT / "venv-video" / "ms-playwright"))
sys.path.insert(0, str(PROJECT_ROOT))

from video import cards, editing, storyboard  # noqa: E402
from video.scratch_app import ScratchApp, refuse_production  # noqa: E402
from video.srt import Cue, to_srt  # noqa: E402

RECORDERS = {"account": "video.scenes.account", "offer": "video.scenes.offer", "find": "video.scenes.find",
             "trip": "video.scenes.trip", "instant": "video.scenes.instant", "safety": "video.scenes.safety",
             "ai": "video.scenes.ai", "phone": "video.scenes.phone"}
# Demo-only settings of the scratch copy (never the real app): a shorter "Ride now" offer countdown.
SCENE_ENV = {"instant": {"INSTANT_OFFER_TTL_S": "20"}}
CAPTION_GAP_S = 0.15
LIVE_SCENES = {"instant"}                              # amber accent: the app keeps amber for "live" only
CLOSING_BUILT = ["A web app to offer, find and share rides in Cairo and Giza",
                 "12 hard rules, then a Naive Bayes estimate of a good trip, with reasons",
                 "Scheduled rides and Ride now, step by step with a pickup PIN",
                 "Chat, demo payments, ratings, reports and an admin review"]
CLOSING_STACK = "Flask · SQLAlchemy · Jinja · Leaflet · OSRM · SQLite"


def edited_path(key: str) -> Path:
    return RAW_DIR / f"{key}_edited.mp4"


def cues_path(key: str) -> Path:
    return RAW_DIR / f"{key}_cues.srt"


# ---- one scene -----------------------------------------------------------------------------------


def caption_cues(scene: storyboard.Scene, marks: dict[str, float], length: float) -> list[Cue]:
    """Caption times inside the scene clip, from the recording's marks. A caption never runs into the next one or
    past the end of the clip."""
    marks = {"start": 0.0, **marks}
    planned = sorted(((marks[c.mark] + c.offset, c) for c in scene.captions if c.mark in marks),
                     key=lambda pair: pair[0])
    missing = [c.mark for c in scene.captions if c.mark not in marks]
    if missing:
        raise RuntimeError(f"Scene {scene.key}: the recording set no mark named {missing}.")
    cues = []
    for index, (start, caption) in enumerate(planned):
        end = start + caption.seconds
        if index + 1 < len(planned):
            end = min(end, planned[index + 1][0] - CAPTION_GAP_S)
        end = min(end, length - 0.1)
        if end - start >= 1.0:
            cues.append(Cue(round(start, 3), round(end, 3), caption.text))
    return cues


def render_overlays(browser, scene: storyboard.Scene, cues: list[Cue], length: float) -> list[editing.Overlay]:
    """The band with the scene name for the whole clip, then one fading overlay per caption."""
    band = cards.render_png(browser, cards.band_html(scene.title, scene.number, live=scene.key in LIVE_SCENES),
                            RAW_DIR / "overlays" / f"{scene.key}_band.png", transparent=True)
    overlays = [editing.Overlay(band, 0.0, length, fade=False)]
    if scene.kind == "split":
        labels = cards.render_png(browser, cards.split_labels_html(*scene.split_labels),
                                  RAW_DIR / "overlays" / f"{scene.key}_labels.png", transparent=True)
        overlays.append(editing.Overlay(labels, 0.0, length, fade=False))
    for index, cue in enumerate(cues):
        png = cards.render_png(browser, cards.caption_html(cue.text),
                               RAW_DIR / "overlays" / f"{scene.key}_{index:02d}.png", transparent=True)
        overlays.append(editing.Overlay(png, cue.start, cue.end))
    return overlays


def build_card(browser, key: str) -> Path:
    config = cards.load_config()
    page_html = (cards.title_card_html(config) if key == "title"
                 else cards.closing_card_html(config, CLOSING_BUILT, CLOSING_STACK))
    png = cards.render_png(browser, page_html, RAW_DIR / "cards" / f"{key}.png", transparent=False)
    cues_path(key).write_text("", encoding="utf-8")
    return editing.still_clip(png, storyboard.scene(key).seconds, edited_path(key))


def save_recording(key: str, recording) -> None:
    """Keep what the editing needs, so captions and labels can change later without recording again."""
    data = {"clip": recording.clip.name, "marks": recording.marks, "duration": recording.duration,
            "speedups": [[r.start, r.end, r.factor] for r in recording.speedups]}
    (RAW_DIR / f"{key}_recording.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


def load_recording(key: str):
    from video.scenes import Recording
    path = RAW_DIR / f"{key}_recording.json"
    if not path.exists():
        raise SystemExit(f"Scene {key!r} has not been recorded yet.")
    data = json.loads(path.read_text(encoding="utf-8"))
    return Recording(RAW_DIR / data["clip"], data["marks"], data["duration"],
                     [editing.SpeedUp(*ramp) for ramp in data["speedups"]])


def build_recorded_scene(browser, key: str, record: bool = True) -> Path:
    """Record one scene from a fresh throwaway copy (or reuse the last recording), apply its speed-ups, burn in the
    band, the labels and the captions."""
    scene = storyboard.scene(key)
    if record:
        with ScratchApp(use_routing=True, extra_env=SCENE_ENV.get(key)) as app:
            recording = importlib.import_module(RECORDERS[key]).record(app, browser, RAW_DIR)
        save_recording(key, recording)
    else:
        recording = load_recording(key)
    clip, marks, length = recording.clip, recording.marks, recording.duration
    badges = []
    if recording.speedups:      # play the waits faster, move the marks with them, and show the speed on screen
        clip = editing.speed_up(clip, recording.speedups, RAW_DIR / f"{key}_fast.mp4")
        marks = {name: editing.retime(at, recording.speedups) for name, at in marks.items()}
        length = editing.duration_of(clip)
        for ramp in recording.speedups:
            png = cards.render_png(browser, cards.speed_badge_html(f"×{ramp.factor:g}"),
                                   RAW_DIR / "overlays" / f"badge_x{ramp.factor:g}.png", transparent=True)
            badges.append(editing.Overlay(png, editing.retime(ramp.start, recording.speedups),
                                          editing.retime(ramp.end, recording.speedups)))
    cues = caption_cues(scene, marks, length)
    cues_path(key).write_text(to_srt(cues) if cues else "", encoding="utf-8")
    editing.burn_overlays(clip, render_overlays(browser, scene, cues, length) + badges, edited_path(key))
    print(f"{key}: recorded {recording.duration:.1f} s, edited {length:.1f} s (target {scene.seconds} s); marks "
          + ", ".join(f"{name}={at:.1f}" for name, at in marks.items()))
    return edited_path(key)


def build_scenes(keys: list[str], record: bool = True) -> None:
    from playwright.sync_api import sync_playwright
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for key in keys:
            scene = storyboard.scene(key)
            if scene.kind == "card":
                build_card(browser, key)
            else:
                build_recorded_scene(browser, key, record=record)
        browser.close()


# ---- the whole video -----------------------------------------------------------------------------


def read_cues(key: str) -> list[Cue]:
    from video.srt import parse_srt
    text = cues_path(key).read_text(encoding="utf-8") if cues_path(key).exists() else ""
    return parse_srt(text) if text.strip() else []


def assemble() -> Path:
    """Join the scene clips with cross-fades, draw the progress bar over the whole video, add the silent track,
    and write the captions with their final times."""
    from playwright.sync_api import sync_playwright
    keys = [scene.key for scene in storyboard.SCENES]
    missing = [key for key in keys if not edited_path(key).exists()]
    if missing:
        raise SystemExit(f"Record these scenes first: {', '.join(missing)}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    clips = [edited_path(key) for key in keys]
    joined = editing.join_with_crossfades(clips, RAW_DIR / "joined.mp4")
    total = editing.duration_of(joined)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        bar = cards.render_png(browser, cards.progress_bar_html(), RAW_DIR / "overlays" / "progress.png",
                               transparent=True)
        browser.close()
    with_bar = editing.burn_overlays(joined, [], RAW_DIR / "joined_bar.mp4", progress_png=bar, progress_offset=0.0,
                                     progress_total=total)
    final = editing.add_silent_audio(with_bar, OUT_DIR / "wnesny_demo.mp4")
    cues, clock = [], 0.0
    for index, key in enumerate(keys):
        cues += [Cue(round(c.start + clock, 3), round(c.end + clock, 3), c.text) for c in read_cues(key)]
        clock += editing.duration_of(clips[index]) - editing.FADE_S
    (OUT_DIR / "wnesny_demo.srt").write_text(to_srt(cues), encoding="utf-8")
    contact_sheet(final, keys, clips, OUT_DIR / "contact_sheet.png")
    write_narration()
    print(f"wrote {final} ({total:.1f} s, {storyboard.mmss(total)}) and {OUT_DIR / 'wnesny_demo.srt'}")
    return final


def write_narration() -> Path:
    """The narration script at the scenes' real start times when every clip exists, the planned ones otherwise."""
    keys = [scene.key for scene in storyboard.SCENES]
    clips = [edited_path(key) for key in keys]
    if all(clip.exists() for clip in clips):
        starts, clock = {}, 0.0
        for key, clip in zip(keys, clips):
            starts[key] = clock
            clock += editing.duration_of(clip) - editing.FADE_S
        total = clock + editing.FADE_S
    else:
        starts, total = storyboard.start_times(), storyboard.total_seconds()
    out = VIDEO_DIR / "narration_script.md"
    out.write_text(storyboard.to_narration(starts, total), encoding="utf-8")
    return out


def contact_sheet(video: Path, keys: list[str], clips: list[Path], out: Path) -> Path:
    """One frame from the middle of every scene, in a grid with the scene numbers."""
    frames, clock = [], 0.0
    for key, clip in zip(keys, clips):
        length = editing.duration_of(clip)
        frame = editing.extract_frame(video, clock + length * 0.55, RAW_DIR / "sheet" / f"{key}.png")
        frames.append(frame)
        clock += length - editing.FADE_S
    return editing.grid(frames, out, columns=4)


def list_scenes() -> None:
    starts = storyboard.start_times()
    for item in storyboard.SCENES:
        clip = edited_path(item.key)
        state = f"clip {editing.duration_of(clip):5.1f} s" if clip.exists() else "no clip yet"
        print(f"{item.number}  {item.key:<9} {storyboard.mmss(starts[item.key])}  {item.seconds:>3} s  "
              f"{item.kind:<6} {state}")
    print(f"planned total: {storyboard.mmss(storyboard.total_seconds())}")


def main(argv=None) -> int:
    refuse_production()
    parser = argparse.ArgumentParser(description="Build the Wnesny demo video (see the module docstring).")
    parser.add_argument("--list", action="store_true", help="list the scenes")
    parser.add_argument("--storyboard", action="store_true", help="write video/storyboard.md")
    parser.add_argument("--scene", action="append", help="re-record this scene (may be repeated)")
    parser.add_argument("--assemble", action="store_true", help="only re-edit the video from existing clips")
    parser.add_argument("--reedit", action="append", help="redo this scene's captions and labels, no recording")
    parser.add_argument("--no-assemble", action="store_true", help="with --scene: do not re-edit the full video")
    args = parser.parse_args(argv)
    if args.list:
        list_scenes()
        return 0
    if args.storyboard:
        (VIDEO_DIR / "storyboard.md").write_text(storyboard.to_markdown(), encoding="utf-8")
        write_narration()
        print("wrote video/storyboard.md and video/narration_script.md")
        return 0
    if args.reedit:
        build_scenes(args.reedit, record=False)
        if args.no_assemble:
            return 0
    elif not args.assemble:
        keys = args.scene or [scene.key for scene in storyboard.SCENES]
        for key in keys:
            storyboard.scene(key)                      # fail early on a typo
        build_scenes(keys)
        if args.no_assemble:
            return 0
    assemble()
    return 0


if __name__ == "__main__":
    sys.exit(main())
