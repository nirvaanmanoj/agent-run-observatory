"""In-memory rate limits. They suit one server process and reset when it restarts."""

import ipaddress
import math
import secrets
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
    """The visitor's address, for limits only.

    Our Cloudflare forwarder sends it in a header. Anyone could send that header, so it counts only
    together with the secret that the forwarder shares with us. Requests that skip the forwarder
    share the address of the hosting provider's proxy, and so share one limit.
    """
    secret = request.app.state.settings.proxy_secret
    given = request.headers.get("x-proxy-secret", "")
    if secret and secrets.compare_digest(given.encode(), secret.get_secret_value().encode()):
        return network_of(request.headers.get("x-client-address", ""))
    return "direct " + (request.client.host if request.client else "unknown")


def network_of(address: str) -> str:
    """One home usually controls a whole IPv6 /64 block, so count the block as one visitor."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network((parsed, 64), strict=False))
    return str(parsed)
