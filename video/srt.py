"""SubRip (.srt) captions: write them from (start, end, text) cues, and read them back to check them."""

import re
from dataclasses import dataclass

TIME = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$")


@dataclass(frozen=True)
class Cue:
    start: float                # seconds
    end: float
    text: str


def timestamp(seconds: float) -> str:
    """12.5 -> '00:00:12,500'."""
    millis = int(round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def to_srt(cues: list[Cue]) -> str:
    """Numbered blocks separated by a blank line. Refuses cues that end before they start or overlap."""
    ordered = sorted(cues, key=lambda cue: cue.start)
    for previous, current in zip(ordered, ordered[1:]):
        if current.start < previous.end:
            raise ValueError(f"Overlapping captions at {timestamp(current.start)}.")
    blocks = []
    for number, cue in enumerate(ordered, start=1):
        if cue.end <= cue.start:
            raise ValueError(f"Caption {number} ends before it starts.")
        blocks.append(f"{number}\n{timestamp(cue.start)} --> {timestamp(cue.end)}\n{cue.text.strip()}\n")
    return "\n".join(blocks)


def parse_srt(text: str) -> list[Cue]:
    """Read an .srt file back; raises ValueError on a malformed block or decreasing timestamps."""
    cues, last_start = [], -1.0
    for number, block in enumerate(text.strip().split("\n\n"), start=1):
        lines = block.strip().splitlines()
        if len(lines) < 3 or lines[0].strip() != str(number):
            raise ValueError(f"Block {number} is malformed.")
        match = TIME.match(lines[1].strip())
        if not match:
            raise ValueError(f"Block {number} has a malformed time line.")
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, match.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        if end <= start or start < last_start:
            raise ValueError(f"Block {number} has times out of order.")
        cues.append(Cue(start, end, "\n".join(lines[2:])))
        last_start = start
    return cues
