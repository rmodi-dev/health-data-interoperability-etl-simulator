"""In-memory sliding-window rate limiter for credential endpoints.

Per-process by design: one uvicorn worker in the lab, state resets on restart.
Keys are route + client IP; client IP relies on uvicorn's proxy-header handling
(tailscaled connects from loopback under host networking, so X-Forwarded-For
is honoured). Rejections are logged, never written to the audit table.
"""

from __future__ import annotations

import time
from collections import deque


class RateLimiter:
    """Allow at most max_events per key within a sliding window_seconds."""

    def __init__(self, max_events: int = 10, window_seconds: float = 300.0) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = {}

    def allow(self, key: str, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        events = self._events.setdefault(key, deque())
        cutoff = t - self.window_seconds
        while events and events[0] <= cutoff:
            events.popleft()
        if len(events) >= self.max_events:
            return False
        events.append(t)
        return True
