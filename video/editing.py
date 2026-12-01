"""Editing with the ffmpeg binary bundled by imageio-ffmpeg: frames to a clip, still cards, burned-in captions, the
progress bar, cross-fades and the silent audio track. Every output is H.264, yuv420p, 1920x1080, 30 fps."""

import subprocess
from dataclasses import dataclass
from pathlib import Path

FPS = 30
APP_HEIGHT = 900                  # the recorded app; the 180 px below it is the caption band
PAPER = "0xF4F7F6"
FADE_S = 0.4                      # cross-fade between scenes
CAPTION_FADE_S = 0.25             # captions fade in and out
VIDEO_ARGS = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS)]
BITEXACT = ["-fflags", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1"]


@dataclass(frozen=True)
class Overlay:
    png: Path
    start: float
    end: float
    fade: bool = True            # captions fade in and out; the band itself does not


def ffmpeg_exe() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args: list[str]) -> None:
    """Run ffmpeg quietly; on failure show its last lines."""
    result = subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", *args],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + "\n".join(result.stderr.strip().splitlines()[-12:]))


def duration_of(video: Path) -> float:
    import imageio_ffmpeg
    frames, seconds = imageio_ffmpeg.count_frames_and_secs(str(video))
    return frames / FPS if frames else seconds


def _timeline(frames, skip_s: float, ended_at: float | None, hold_last_s: float):
    """(path, seconds on screen) for each frame, starting `skip_s` into the recording. A frame stays on screen until
    the next one arrives (a still page sends no frames); the last one until the recording really stopped."""
    kept = [f for f in frames if f.timestamp >= skip_s]
    before = [f for f in frames if f.timestamp < skip_s]
    if before:                        # what was on screen at skip_s
        kept = [type(before[-1])(before[-1].path, skip_s)] + kept
    if not kept:
        raise ValueError("No frames were recorded.")
    timeline = []
    for current, following in zip(kept, kept[1:] + [None]):
        if following is not None:
            seconds = following.timestamp - current.timestamp
        else:
            seconds = max(hold_last_s, (ended_at or 0.0) - current.timestamp)
        timeline.append((current.path, max(seconds, 0.001)))
    return timeline


def frames_to_clip(frames, out: Path, ended_at: float | None = None, hold_last_s: float = 0.8,
                   size: tuple[int, int] = (1920, APP_HEIGHT), canvas: tuple[int, int] = (1920, 1080),
                   skip_s: float = 0.0) -> Path:
    """Screencast frames (each with its own timestamp) to a constant 30 fps clip. By default 1920x1080: the app on
    top (1920x900) and an empty Paper band below for the captions. Durations are kept EXACTLY (some frames are only
    16 ms apart); the fps filter then picks the right frame for each 1/30 s, so the clip runs in real time.
    `skip_s` starts the clip later (to line two recordings up on one clock)."""
    listing = out.with_suffix(".frames.txt")
    lines = []
    timeline = _timeline(frames, skip_s, ended_at, hold_last_s)
    for path, seconds in timeline:
        lines += [f"file '{path.as_posix()}'", f"duration {seconds:.4f}"]
    lines.append(f"file '{timeline[-1][0].as_posix()}'")          # the concat demuxer needs the last file twice
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    scale = f"scale={size[0]}:{size[1]}:flags=lanczos"
    pad = f",pad={canvas[0]}:{canvas[1]}:0:0:color={PAPER}" if canvas != size else ""
    run(["-f", "concat", "-safe", "0", "-i", str(listing), "-vf", f"fps={FPS},{scale}{pad},format=yuv420p",
         *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


SPLIT_HALF = (960, 840)           # each half of a two-person scene; 60 px label strip above, band below
SPLIT_TOP = 60


def side_by_side(left: Path, right: Path, out: Path) -> Path:
    """Two half clips (960x840) next to each other, under a 60 px strip for the labels and above the caption band.
    The shorter clip holds its last frame."""
    length = max(duration_of(left), duration_of(right))
    run(["-i", str(left), "-i", str(right), "-filter_complex",
         "[0:v]tpad=stop_mode=clone:stop_duration=30[l];[1:v]tpad=stop_mode=clone:stop_duration=30[r];"
         f"[l][r]hstack=inputs=2,pad=1920:1080:0:{SPLIT_TOP}:color={PAPER}[v]",
         "-map", "[v]", "-t", f"{length:.3f}", *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


def still_clip(png: Path, seconds: float, out: Path) -> Path:
    """A card held on screen for `seconds`."""
    run(["-loop", "1", "-t", f"{seconds:.3f}", "-i", str(png), "-vf", f"fps={FPS},format=yuv420p",
         "-tune", "stillimage", *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


def burn_overlays(clip: Path, overlays: list[Overlay], out: Path, progress_png: Path | None = None,
                  progress_offset: float = 0.0, progress_total: float = 1.0) -> Path:
    """Burn captions (and the progress bar) into a clip. Each caption fades in and out; the bar slides in from the
    left in proportion to the time elapsed in the WHOLE video."""
    length = duration_of(clip)
    inputs = ["-i", str(clip)]
    chains, last = [], "[0:v]"
    for index, item in enumerate(overlays, start=1):
        inputs += ["-loop", "1", "-t", f"{length:.3f}", "-i", str(item.png)]
        fade_out = max(item.start, item.end - CAPTION_FADE_S)
        fades = (f",fade=in:st={item.start:.3f}:d={CAPTION_FADE_S}:alpha=1,"
                 f"fade=out:st={fade_out:.3f}:d={CAPTION_FADE_S}:alpha=1") if item.fade else ""
        chains.append(f"[{index}:v]format=rgba{fades}[c{index}]")
        chains.append(f"{last}[c{index}]overlay=0:0:enable='between(t,{item.start:.3f},{item.end:.3f})'[v{index}]")
        last = f"[v{index}]"
    if progress_png is not None:
        index = len(overlays) + 1
        inputs += ["-loop", "1", "-t", f"{length:.3f}", "-i", str(progress_png)]
        chains.append(f"{last}[{index}:v]overlay=x='-W+W*min(1,(t+{progress_offset:.3f})/{progress_total:.3f})':y=0"
                      f"[v{index}]")
        last = f"[v{index}]"
    if not chains:
        chains.append(f"{last}null[vout]")
        last = "[vout]"
    run([*inputs, "-filter_complex", ";".join(chains), "-map", last, "-t", f"{length:.3f}",
         *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


def join_with_crossfades(clips: list[Path], out: Path, fade_s: float = FADE_S) -> Path:
    """Join clips with a short cross-fade (each fade overlaps the end of one clip and the start of the next)."""
    if len(clips) == 1:
        run(["-i", str(clips[0]), "-c", "copy", str(out)])
        return out
    inputs, chains = [], []
    for clip in clips:
        inputs += ["-i", str(clip)]
    offset, last = 0.0, "[0:v]"
    for index in range(1, len(clips)):
        offset += duration_of(clips[index - 1]) - fade_s
        chains.append(f"{last}[{index}:v]xfade=transition=fade:duration={fade_s}:offset={offset:.3f}[x{index}]")
        last = f"[x{index}]"
    run([*inputs, "-filter_complex", ";".join(chains), "-map", last, *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


@dataclass(frozen=True)
class SpeedUp:
    start: float                 # seconds in the original clip
    end: float
    factor: float                # 2.0 plays the part twice as fast

    def saved(self) -> float:
        return (self.end - self.start) * (1 - 1 / self.factor)


def retime(seconds: float, ramps: list[SpeedUp]) -> float:
    """Where a moment of the original clip lands after the speed-ups (so captions still follow the screen)."""
    shift = 0.0
    for ramp in sorted(ramps, key=lambda r: r.start):
        if seconds >= ramp.end:
            shift += ramp.saved()
        elif seconds > ramp.start:
            shift += (seconds - ramp.start) * (1 - 1 / ramp.factor)
    return seconds - shift


def speed_up(clip: Path, ramps: list[SpeedUp], out: Path) -> Path:
    """Play the given parts of a clip faster and the rest at normal speed (video only; the track is silent)."""
    length = duration_of(clip)
    pieces, cursor = [], 0.0
    for ramp in sorted(ramps, key=lambda r: r.start):
        if ramp.start > cursor:
            pieces.append((cursor, ramp.start, 1.0))
        pieces.append((ramp.start, min(ramp.end, length), ramp.factor))
        cursor = ramp.end
    if cursor < length:
        pieces.append((cursor, length, 1.0))
    chains = [f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{f}[p{i}]"
              for i, (a, b, f) in enumerate(pieces)]
    chains.append("".join(f"[p{i}]" for i in range(len(pieces))) + f"concat=n={len(pieces)}:v=1:a=0,fps={FPS}[v]")
    run(["-i", str(clip), "-filter_complex", ";".join(chains), "-map", "[v]", *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


def concat_clips(clips: list[Path], out: Path) -> Path:
    """Join clips with plain cuts (all are 1920x1080, 30 fps)."""
    inputs = []
    for clip in clips:
        inputs += ["-i", str(clip)]
    streams = "".join(f"[{i}:v]" for i in range(len(clips)))
    run([*inputs, "-filter_complex", f"{streams}concat=n={len(clips)}:v=1:a=0[v]", "-map", "[v]",
         *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


def center_phone(phone: Path, out: Path) -> Path:
    """A phone-width clip (416x900) in the middle of the 1920x900 app area, above the caption band."""
    run(["-i", str(phone), "-vf", f"pad=1920:1080:(1920-iw)/2:0:color={PAPER},format=yuv420p",
         *VIDEO_ARGS, *BITEXACT, str(out)])
    return out


def add_silent_audio(video: Path, out: Path) -> Path:
    """A silent stereo AAC track, so every player treats the file as a normal video."""
    run(["-i", str(video), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest", "-map", "0:v",
         "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)])
    return out


def grid(images: list[Path], out: Path, columns: int = 4, cell: tuple[int, int] = (480, 270)) -> Path:
    """A contact sheet: the images scaled into a grid (empty cells stay Paper)."""
    rows = -(-len(images) // columns)
    inputs, chains, layout = [], [], []
    for index, image in enumerate(images):
        inputs += ["-i", str(image)]
        chains.append(f"[{index}:v]scale={cell[0]}:{cell[1]}[s{index}]")
        layout.append(f"{(index % columns) * cell[0]}_{(index // columns) * cell[1]}")
    stack = "".join(f"[s{i}]" for i in range(len(images)))
    chains.append(f"{stack}xstack=inputs={len(images)}:layout={'|'.join(layout)}:fill={PAPER}[g]")
    chains.append(f"[g]pad={columns * cell[0]}:{rows * cell[1]}:0:0:color={PAPER}[v]")
    out.parent.mkdir(parents=True, exist_ok=True)
    run([*inputs, "-filter_complex", ";".join(chains), "-map", "[v]", "-frames:v", "1", str(out)])
    return out


def extract_frame(video: Path, seconds: float, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["-ss", f"{seconds:.3f}", "-i", str(video), "-frames:v", "1", str(out)])
    return out
