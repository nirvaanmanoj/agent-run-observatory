import json
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from agent_run_observatory._redaction import clean_json, clean_text
from agent_run_observatory._values import MAX_TEXT, describe_error, prepare_json, prepare_text


class Unprintable:
    def __repr__(self) -> str:
        raise RuntimeError("no")

    __str__ = __repr__


@dataclass
class Login:
    user: str
    password: str
    tags: set[str] = field(default_factory=lambda: {"x"})


def test_python_values_become_json() -> None:
    value = {1: (1, 2.5, None, True), "path": PurePosixPath("a/b"), "raw": b"abc"}
    assert prepare_json(value) == {
        "1": [1, 2.5, None, True],
        "path": "PurePosixPath('a/b')",
        "raw": "[3 bytes]",
    }


def test_secrets_in_objects_are_removed() -> None:
    assert prepare_json(Login("bob", "hunter2")) == {
        "user": "bob",
        "password": "[REDACTED]",
        "tags": ["x"],
    }
    assert prepare_text("token=hunter2") == "token=[REDACTED]"


def test_strange_values_are_always_storable() -> None:
    circular: list[Any] = []
    circular.extend([circular, circular])  # doubles at every level
    values = [Unprintable(), {Unprintable(): 1}, circular, float("nan"), 10**5000, "\ud800\x00"]
    for value in [*values, values]:
        json.dumps(prepare_json(value), allow_nan=False).encode()
    assert prepare_text(Unprintable()) == "[unprintable Unprintable]"

    class Broken(Exception):  # noqa: N818
        __str__ = Unprintable.__repr__

    assert describe_error(Broken()) == "Broken: [unprintable Broken]"


def test_huge_values_are_shortened_quickly() -> None:
    started = time.perf_counter()
    assert len(prepare_text("word " * 10_000_000)) <= MAX_TEXT
    assert len(json.dumps(prepare_json(list(range(1_000_000))))) <= MAX_TEXT
    assert len(json.dumps(prepare_json({i: "x" * 100 for i in range(100_000)}))) <= MAX_TEXT
    assert time.perf_counter() - started < 3


def test_shortening_a_huge_text_cannot_expose_half_a_secret() -> None:
    fillers = "password=" + "a" * 700 + " "  # shrinks a lot when redacted
    text = (fillers * 100)[:63_990] + " ghp_" + "a1B2" * 9
    assert "ghp_" not in prepare_text(text)


def test_cleaning_twice_changes_nothing() -> None:
    """The backend cleans again, and must not cut or redact the SDK's result a second time."""
    texts = [
        "word " * 9_000,
        "password=hunter2 Bearer abcdefghij",
        "postgres://a:b@c/d",
        '"\\' * 9_000,
    ]
    for text in texts:
        once = prepare_text(text)
        assert clean_text(once, MAX_TEXT) == once
        shortened = prepare_json({"text": text, "api_key": "x"})
        assert clean_json(shortened, MAX_TEXT) == shortened
