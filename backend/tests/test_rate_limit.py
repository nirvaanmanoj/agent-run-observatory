import pytest
from app import rate_limit
from app.rate_limit import RateLimiter, network_of
from fastapi import HTTPException


def test_limit_resets_after_the_window() -> None:
    now = 100.0
    limiter = RateLimiter(clock=lambda: now)
    limiter.check("a", limit=1, seconds=10)
    limiter.check("b", limit=1, seconds=10)
    with pytest.raises(HTTPException) as error:
        limiter.check("a", limit=1, seconds=10)
    assert error.value.status_code == 429
    now = 110.0
    limiter.check("a", limit=1, seconds=10)


def test_memory_stays_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit, "MAX_TRACKED_KEYS", 50)
    limiter = RateLimiter()
    for i in range(500):
        limiter.check(str(i), limit=1, seconds=60)
    assert len(limiter._windows) <= 50


@pytest.mark.parametrize(
    ("address", "network"),
    [
        ("203.0.113.9", "203.0.113.9"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::9", "2001:db8:1:2::/64"),
        ("::ffff:203.0.113.9", "203.0.113.9"),
        ("not an address", "unknown"),
        ("", "unknown"),
    ],
)
def test_addresses_are_grouped_by_network(address: str, network: str) -> None:
    assert network_of(address) == network
