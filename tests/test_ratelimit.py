"""Unit tests for the sliding-window limiter (injected clock, no sleeps)."""

from hios.web.ratelimit import RateLimiter


def test_allows_up_to_limit() -> None:
    limiter = RateLimiter(max_events=2, window_seconds=60)
    assert limiter.allow("k", now=0) is True
    assert limiter.allow("k", now=1) is True


def test_rejects_beyond_limit() -> None:
    limiter = RateLimiter(max_events=2, window_seconds=60)
    limiter.allow("k", now=0)
    limiter.allow("k", now=1)
    assert limiter.allow("k", now=2) is False


def test_window_expiry_frees_capacity() -> None:
    limiter = RateLimiter(max_events=2, window_seconds=60)
    limiter.allow("k", now=0)
    limiter.allow("k", now=1)
    assert limiter.allow("k", now=61) is True


def test_keys_are_independent() -> None:
    limiter = RateLimiter(max_events=1, window_seconds=60)
    assert limiter.allow("a", now=0) is True
    assert limiter.allow("a", now=0) is False
    assert limiter.allow("b", now=0) is True
