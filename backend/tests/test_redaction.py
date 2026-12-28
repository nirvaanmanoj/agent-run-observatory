import json
import time

import pytest
from app.redaction import REDACTED, clean_json, clean_text

# Built from pieces so that secret scanners do not mistake these fakes for real leaks.
FAKE_SECRETS = {
    "openai": "sk-" + "a1B2" * 8,
    "github": "ghp_" + "a1B2" * 9,
    "aws": "AKIA" + "ABCD1234EFGH5678",
    "google": "AIza" + "a1B2" * 9,
    "slack": "xoxb-" + "1234567890-abcdef",
    "ours": "aro_" + "a1B2" * 8,
    "jwt": "eyJhbGciOi." + "eyJzdWIiOi." + "c2lnbmF0dXJl",
    "jwt after a prefix": "session-eyJhbGciOi." + "eyJzdWIiOi." + "c2lnbmF0dXJl",
    "gitlab": "glpat-" + "a1B2" * 5,
    "npm": "npm_" + "a1B2" * 9,
    "hugging face": "hf_" + "a1B2" * 9,
    "private key": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----",
    "cut private key": "-----BEGIN " + "PRIVATE KEY-----\nMIIabc",
}


@pytest.mark.parametrize("secret", FAKE_SECRETS.values(), ids=FAKE_SECRETS)
def test_known_secret_formats_are_removed(secret: str) -> None:
    assert clean_text(f"before {secret}", 1000) == f"before {REDACTED}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Authorization: Bearer abcdef123456", f"Authorization: Bearer {REDACTED}"),
        ("Authorization: Basic Ym9iOmh1bnRlcjI=", f"Authorization: Basic {REDACTED}"),
        ("postgresql://bob:hunter2@db/x", f"postgresql://{REDACTED}@db/x"),
        ("password=hunter2 user=bob", f"password={REDACTED} user=bob"),
        ('{"api_key": "hunter2"}', f'{{"api_key": "{REDACTED}"}}'),
    ],
)
def test_secrets_inside_text_are_removed(text: str, expected: str) -> None:
    assert clean_text(text, 1000) == expected


def test_sensitive_keys_are_removed_at_any_depth() -> None:
    value = {"user": "bob", "list": [{"API-Key": "x", "accessToken": ["y"], "Cookie": {"z": 1}}]}
    assert clean_json(value, 1000) == {
        "user": "bob",
        "list": [{"API-Key": REDACTED, "accessToken": REDACTED, "Cookie": REDACTED}],
    }


def test_ordinary_data_is_unchanged() -> None:
    value = {
        "max_tokens": 100,
        "author": "Ada",
        "url": "https://example.com:8080/a@b",
        "path": "tests/test_login.py",
        "ok": True,
        "none": None,
        "ratio": 0.5,
        "text": "The task-runner skipped 3 tests",
    }
    assert clean_json(value, 1000) == value


def test_cutting_cannot_expose_part_of_a_secret() -> None:
    text = clean_text("x" * 90 + " " + FAKE_SECRETS["openai"], 100)
    assert "sk-" not in text


def test_large_and_unusual_values_become_storable() -> None:
    assert clean_json({"a": "x" * 500}, 100)["_truncated"] is True
    assert clean_json([float("nan"), float("inf")], 100) == ["nan", "inf"]
    assert clean_text("a\x00b\ud800", 100) == "ab?"
    deep: list[object] = []
    for _ in range(200):
        deep = [deep]
    assert "nested too deeply" in json.dumps(clean_json(deep, 1000))


@pytest.mark.parametrize(
    "text",
    # As large as a request can be. "eyJ-" once needed about an hour at this size.
    [part * (1_000_000 // len(part)) for part in ("eyJ-", "eyJaaaaa.", "sk-", "a", "npm_")]
    + ["password " * 20_000, "://a:" * 40_000, "-----BEGIN " * 20_000],
    ids=lambda text: text[:9],
)
def test_hostile_text_is_processed_quickly(text: str) -> None:
    started = time.perf_counter()
    clean_text(text, 1000)
    assert time.perf_counter() - started < 10  # about 2 on a slow laptop
