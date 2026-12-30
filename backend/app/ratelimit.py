from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable


class LoginLimiter:
    """Blocks a client after too many failed logins in a sliding window (kept in memory).

    Two keys are tracked: the client address, and the address plus the email tried. That stops one
    machine hammering many accounts without letting a stranger lock a real user out from elsewhere.
    """

    def __init__(self, *, max_per_email: int = 5, max_per_address: int = 20, window: float = 900.0,
                 clock: Callable[[], float] = time.monotonic):
        self.max_per_email, self.max_per_address, self.window, self._clock = max_per_email, max_per_address, window, clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> deque[float]:
        events = self._failures[key]
        cutoff = self._clock() - self.window
        while events and events[0] <= cutoff:
            events.popleft()
        if not events:
            self._failures.pop(key, None)
        return self._failures[key] if key in self._failures else deque()

    def retry_after(self, address: str, email: str) -> int:
        """Seconds to wait, or 0 when the attempt may go ahead."""
        wait = 0.0
        for key, limit in ((f"a:{address}", self.max_per_address), (f"e:{address}:{email.lower()}", self.max_per_email)):
            events = self._recent(key)
            if len(events) >= limit:
                wait = max(wait, events[0] + self.window - self._clock())
        return int(wait) + 1 if wait > 0 else 0

    def failed(self, address: str, email: str) -> None:
        now = self._clock()
        self._failures[f"a:{address}"].append(now)
        self._failures[f"e:{address}:{email.lower()}"].append(now)

    def succeeded(self, address: str, email: str) -> None:
        self._failures.pop(f"e:{address}:{email.lower()}", None)


class RateLimiter:
    """Allows at most `limit` hits per `window` seconds for each key, counted in a sliding window kept in memory.

    One instance per application, so every test (and every server) starts with empty counters."""

    MAX_KEYS = 20_000        # a flood of different keys must not grow the table without bound

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int, window: float) -> int:
        """Count one request. Returns 0 when it may go ahead, else the seconds to wait (the request is not counted then)."""
        if limit <= 0:
            return 0
        now = self._clock()
        events = self._hits.get(key)
        if events is None:
            if len(self._hits) >= self.MAX_KEYS:
                self._forget_idle(now, window)
            events = self._hits.setdefault(key, deque())
        while events and events[0] <= now - window:
            events.popleft()
        if len(events) >= limit:
            return int(events[0] + window - now) + 1
        events.append(now)
        return 0

    def _forget_idle(self, now: float, window: float) -> None:
        for key in [k for k, e in self._hits.items() if not e or e[-1] <= now - window]:
            del self._hits[key]
        if len(self._hits) >= self.MAX_KEYS:        # still full of busy keys: drop the oldest half rather than refuse everybody
            for key in sorted(self._hits, key=lambda k: self._hits[k][-1])[: self.MAX_KEYS // 2]:
                del self._hits[key]
