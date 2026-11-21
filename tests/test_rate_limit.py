"""Failed-login rate limit. Uses a fake clock: nothing ever sleeps."""

import threading

import pytest

from app.rate_limit import SlidingWindowLimiter
from tests.conftest import PASSWORD


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock(app):
    fake = FakeClock()
    app.config["LOGIN_RATE_LIMIT_ENABLED"] = True
    app.extensions["login_guard"].set_clock(fake)
    return fake


def attempt(client, csrf_post, email, password="wrong-password", ip="10.0.0.1"):
    return csrf_post("/login", {"email": email, "password": password}, environ_base={"REMOTE_ADDR": ip})


# ---- The limiter itself ---------------------------------------------------------------------------


def test_sliding_window_counts_only_recent_events():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=3, window_seconds=60, clock=clock)
    for _ in range(3):
        limiter.hit("k")

    assert limiter.is_limited("k")
    clock.advance(59)
    assert limiter.is_limited("k")
    clock.advance(2)  # the first events slide out of the window
    assert not limiter.is_limited("k")


def test_stale_keys_are_cleaned_up():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=5, window_seconds=10, clock=clock)
    for i in range(SlidingWindowLimiter.CLEANUP_EVERY - 1):
        limiter.hit(f"user-{i}")
    clock.advance(11)
    limiter.hit("fresh")  # triggers a sweep

    assert len(limiter) == 1


def test_limiter_is_thread_safe():
    limiter = SlidingWindowLimiter(limit=10_000, window_seconds=60)
    threads = [threading.Thread(target=lambda: [limiter.hit("k") for _ in range(500)]) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(limiter._events["k"]) == 4000


# ---- Login route ----------------------------------------------------------------------------------


def test_sixth_failed_login_gets_429(client, csrf_post, user, clock):
    for _ in range(5):
        assert attempt(client, csrf_post, user.email).status_code == 401

    response = attempt(client, csrf_post, user.email)

    assert response.status_code == 429
    assert "Too many failed login attempts" in response.get_data(as_text=True)


def test_even_the_correct_password_is_refused_while_limited_then_allowed_after_window(client, csrf_post, user, clock):
    for _ in range(5):
        attempt(client, csrf_post, user.email)

    assert attempt(client, csrf_post, user.email, PASSWORD).status_code == 429
    clock.advance(15 * 60 + 1)
    assert attempt(client, csrf_post, user.email, PASSWORD).status_code == 302


def test_limit_per_email_applies_across_ips(client, csrf_post, user, clock):
    for i in range(5):
        attempt(client, csrf_post, user.email, ip=f"10.0.0.{i + 1}")

    assert attempt(client, csrf_post, "  SARA@example.com ", ip="10.9.9.9").status_code == 429  # normalised email


def test_limit_per_ip_applies_across_emails(client, csrf_post, user, clock):
    for i in range(5):
        attempt(client, csrf_post, f"someone{i}@example.com", ip="10.0.0.7")

    assert attempt(client, csrf_post, user.email, PASSWORD, ip="10.0.0.7").status_code == 429
    assert attempt(client, csrf_post, user.email, PASSWORD, ip="10.0.0.8").status_code == 302  # other IP is fine


def test_x_forwarded_for_is_ignored(client, csrf_post, user, clock):
    for i in range(5):
        csrf_post("/login", {"email": f"x{i}@example.com", "password": "bad"},
                  headers={"X-Forwarded-For": f"203.0.113.{i}"}, environ_base={"REMOTE_ADDR": "10.0.0.5"})

    response = csrf_post("/login", {"email": user.email, "password": PASSWORD},
                         headers={"X-Forwarded-For": "198.51.100.1"}, environ_base={"REMOTE_ADDR": "10.0.0.5"})

    assert response.status_code == 429  # a fake header cannot dodge the per-IP limit


def test_successful_login_resets_the_email_counter(client, csrf_post, user, clock):
    for _ in range(4):
        attempt(client, csrf_post, user.email, ip="10.0.0.1")
    assert attempt(client, csrf_post, user.email, PASSWORD, ip="10.0.0.2").status_code == 302

    client.post("/logout", data={"csrf_token": __import__("tests.conftest", fromlist=["get_csrf_token"]).get_csrf_token(client)})
    for _ in range(4):
        assert attempt(client, csrf_post, user.email, ip="10.0.0.3").status_code == 401


def test_rate_limit_is_off_by_default_in_testing(client, csrf_post, user, app):
    assert app.config["LOGIN_RATE_LIMIT_ENABLED"] is False
    for _ in range(8):
        assert attempt(client, csrf_post, user.email).status_code == 401
