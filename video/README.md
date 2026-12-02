# Wnesny demo video

A scripted demo video of the whole system, recorded from the real app. A browser (Playwright, Chromium) drives a
throwaway copy of the app with the demo accounts, and ffmpeg edits the frames into the final video. Nothing is mocked
up, and no page content is changed for the recording.

## What it produces (in `video/out/`, not committed)

| File | What |
|---|---|
| `wnesny_demo.mp4` | 1920x1080, 30 fps, H.264 yuv420p, a silent audio track, 4:58 |
| `wnesny_demo.srt` | the same captions as a subtitle file |
| `contact_sheet.png` | one frame from the middle of every scene |

Committed next to this file: `storyboard.md` (scenes, captions, where each claim was checked in the code) and
`narration_script.md` (one paragraph per scene at its time in the video, plus what to say if asked). Both are
written from `storyboard.py`, the one source of truth.

## Before you show it

1. Put your names in `video/config.json`: `team_number`, `team` (five names) and `supervisor` are placeholders in
   square brackets. Then rebuild the two cards (below). Nothing else changes.
2. Record the narration in your own voice from `narration_script.md`. The video has a silent track, so you can add
   your recording in any editor. No synthetic voice and no music are used.

## Set up (once)

The tooling has its own virtual environment, `venv-video`, so the app's environments are untouched.

```powershell
py -m venv venv-video
```

```powershell
venv-video\Scripts\python -m pip install -r requirements-video.txt
```

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = "venv-video\ms-playwright"; venv-video\Scripts\python -m playwright install chromium
```

`make_video.py` sets `PLAYWRIGHT_BROWSERS_PATH` itself, so the commands below need nothing else. The app's own
packages must also be installed in `venv` (the throwaway copy runs with `venv\Scripts\python`).

## Build

```powershell
venv-video\Scripts\python -m video.make_video --list
```

```powershell
venv-video\Scripts\python -m video.make_video
```

The second command records every scene and edits the video. Other options:

| Command | Does |
|---|---|
| `--scene trip` | re-record one scene (repeatable), then re-edit the video |
| `--scene trip --no-assemble` | re-record one scene only |
| `--reedit trip` | new captions or labels for a recorded scene, no new recording |
| `--scene title --scene closing` | rebuild the two cards (after editing `config.json`) |
| `--assemble` | re-edit the full video from the clips already recorded |
| `--storyboard` | rewrite `storyboard.md` and `narration_script.md` |

Raw frames, clips and recordings go to `video/raw/` (not committed).

## How it keeps your machine and data out of it

- Each scene runs its own copy of the app (`scratch_app.py`) on port 5098 with a fresh SQLite database in a temporary
  folder (never `instance/`), debug and reloader off, a random `SECRET_KEY`, seeded with `seed-interests`,
  `load-zones` and `seed-demo`. The folder is deleted afterwards. It refuses to run with `FLASK_CONFIG=production`.
- Only demo accounts (`@demo.wnesny.test`) appear. No terminal, no `.env`, no paths of this machine.
- Network: the map tiles and the public OSRM routing server only. Place names are typed and points are clicked on the
  map, so no geocoding search is sent (the geocoder is pointed at a closed local port).
- One setting differs from the real app, in the throwaway copy only: the Ride now offer countdown is 20 s instead of
  30 s (`INSTANT_OFFER_TTL_S`). The caption does not state its length.

## Files

| File | Role |
|---|---|
| `make_video.py` | the command line: record, edit, assemble |
| `storyboard.py` | scenes, lengths, captions, narration |
| `scratch_app.py` | the throwaway copy of the app |
| `browser.py` | recording profiles, the DevTools screencast, the visible cursor, the `Actor` that clicks and types |
| `appclient.py` | sign-in and form posts for the set-up steps before a recording |
| `scenes/*.py` | one recorder per scene |
| `cards.py` | the title and closing cards and the caption band (HTML rendered to PNG) |
| `editing.py` | ffmpeg: frames to clips, captions, speed-ups, cross-fades, the silent track, the contact sheet |
| `srt.py` | subtitle files |

Tests: `venv\Scripts\python -m pytest tests/test_video_tooling.py` (no browser and no network; the card render test
runs only where Playwright is installed).
