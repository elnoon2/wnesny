"""A tiny in-memory sliding-window rate limiter (thread-safe).

Limits live in this process's memory: with several worker processes or servers each has its own counters, and a
restart clears them. Good enough for an MVP; use a shared store (e.g. Redis) before scaling out. See docs/development-guide.md.
"""

import threading
import time
from collections import deque


class SlidingWindowLimiter:
    """Allow at most `limit` events per `window_seconds` for each key."""

    CLEANUP_EVERY = 200  # events between sweeps of stale keys

    def __init__(self, limit: int, window_seconds: float, clock=time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self.clock = clock  # replaceable in tests, so nothing ever sleeps
        self._events: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._since_cleanup = 0

    def _prune(self, events: deque, now: float) -> None:
        while events and events[0] <= now - self.window:
            events.popleft()

    def is_limited(self, key: str) -> bool:
        """True when the key already used all its events in the current window."""
        with self._lock:
            events = self._events.get(key)
            if not events:
                return False
            self._prune(events, self.clock())
            return len(events) >= self.limit

    def hit(self, key: str) -> None:
        with self._lock:
            now = self.clock()
            events = self._events.setdefault(key, deque())
            self._prune(events, now)
            events.append(now)
            self._since_cleanup += 1
            if self._since_cleanup >= self.CLEANUP_EVERY:
                self._cleanup(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def _cleanup(self, now: float) -> None:
        """Drop keys with no events left in the window, so memory does not grow forever."""
        for key in [k for k, events in self._events.items() if not events or events[-1] <= now - self.window]:
            del self._events[key]
        self._since_cleanup = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)


class LoginGuard:
    """Failed-login limits per client IP AND per normalised email. Both must pass."""

    def __init__(self, limit: int, window_seconds: float, clock=time.monotonic):
        self.by_ip = SlidingWindowLimiter(limit, window_seconds, clock)
        self.by_email = SlidingWindowLimiter(limit, window_seconds, clock)

    def set_clock(self, clock) -> None:
        self.by_ip.clock = clock
        self.by_email.clock = clock

    def is_blocked(self, ip: str, email: str) -> bool:
        return self.by_ip.is_limited(ip) or (bool(email) and self.by_email.is_limited(email))

    def record_failure(self, ip: str, email: str) -> None:
        self.by_ip.hit(ip)
        if email:
            self.by_email.hit(email)

    def record_success(self, email: str) -> None:
        self.by_email.reset(email)  # the IP counter is kept: it limits guessing across many accounts


def init_login_guard(app) -> None:
    app.extensions["login_guard"] = LoginGuard(app.config["LOGIN_MAX_FAILURES"], app.config["LOGIN_WINDOW_SECONDS"])


def init_instant_limiters(app) -> None:
    """Per-user limits for the instant ("Ride now") endpoints."""
    location_limit, location_window = app.config["INSTANT_LOCATION_LIMIT"]
    request_limit, request_window = app.config["INSTANT_REQUEST_LIMIT"]
    app.extensions["instant_location_limiter"] = SlidingWindowLimiter(location_limit, location_window)
    app.extensions["instant_request_limiter"] = SlidingWindowLimiter(request_limit, request_window)


def init_payment_limiter(app) -> None:
    """Per-user limit for POST /requests/<id>/pay (simulated payments)."""
    limit, window = app.config["PAYMENT_LIMIT"]
    app.extensions["payment_limiter"] = SlidingWindowLimiter(limit, window)


def init_quote_limiter(app) -> None:
    """Per-user limit for price quotes (POST /api/quotes and /rides/<id>/quote)."""
    limit, window = app.config["QUOTE_LIMIT"]
    app.extensions["quote_limiter"] = SlidingWindowLimiter(limit, window)
