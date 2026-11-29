from datetime import datetime


_clock = None  # tests may set a callable returning a naive datetime (see set_clock); never used in production


def local_now() -> datetime:
    """Current time as a naive local datetime.

    MVP assumption (see docs/development-guide.md): every datetime is stored and compared as naive local time.
    Always use this instead of datetime.now()/utcnow() so the convention lives in one place,
    and so tests can control the clock with set_clock().
    """
    now = _clock() if _clock is not None else datetime.now()
    return now.replace(microsecond=0)


def set_clock(clock) -> None:
    """Tests only: make local_now() return clock() (or the real time again with None)."""
    global _clock
    _clock = clock
