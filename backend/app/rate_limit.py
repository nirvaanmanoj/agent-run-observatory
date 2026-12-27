"""In-memory rate limits. They suit one server process and reset when it restarts."""

import math
import threading
import time
from collections.abc import Callable

from fastapi import HTTPException, Request

MAX_TRACKED_KEYS = 10_000


class RateLimiter:
    """Allow a number of requests per key in each fixed time window."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[tuple[str, ...], tuple[float, int]] = {}  # key: (window end, count)

    def check(self, *key: str, limit: int, seconds: int) -> None:
        """Count one request, or raise 429 if the key has used up its limit."""
        now = self._clock()
        with self._lock:
            if len(self._windows) >= MAX_TRACKED_KEYS:
                self._windows = {k: w for k, w in self._windows.items() if w[0] > now}
                if len(self._windows) >= MAX_TRACKED_KEYS:
                    self._windows.pop(next(iter(self._windows)))  # oldest, to bound memory
            ends_at, count = self._windows.get(key, (0.0, 0))
            if ends_at <= now:
                ends_at, count = now + seconds, 0
            if count < limit:
                self._windows[key] = (ends_at, count + 1)
                return
        raise HTTPException(
            429,
            "Too many requests. Please try again later.",
            headers={"Retry-After": str(math.ceil(ends_at - now))},
        )


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"
