"""Turn any Python value into small, safe JSON. Runs in the agent's thread, so work is bounded."""

import dataclasses
from collections.abc import Mapping
from typing import Any

from agent_run_observatory._redaction import MAX_DEPTH, clean_json, clean_text

MAX_TEXT = 16_000  # the backend's limit for one field
MAX_RAW_TEXT = 64_000  # never scan more than this of a huge string
MAX_ITEMS = 5_000  # never visit more than this many nested values


def prepare_text(value: object, limit: int = MAX_TEXT) -> str:
    try:
        text = value if isinstance(value, str) else str(value)
        return clean_text(_shorten(text), limit)
    except Exception:
        return f"[unprintable {type(value).__name__}]"


def prepare_json(value: object) -> Any:  # noqa: ANN401 (any JSON value)
    """Copy the value now, because the agent may change it before it is sent."""
    try:
        return clean_json(_to_json(value, 0, [MAX_ITEMS]), MAX_TEXT)
    except Exception:
        return f"[{type(value).__name__} could not be recorded]"


def describe_error(error: BaseException) -> str:
    message = prepare_text(error)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _shorten(text: str) -> str:
    if len(text) <= MAX_RAW_TEXT:
        return str(text)
    # The cut may split a secret in half and make it unrecognisable, so drop the last word too.
    kept = text[:MAX_RAW_TEXT].rsplit(None, 1)
    return (kept[0] if len(kept) == 2 else "") + "... [truncated]"


def _to_json(value: object, depth: int, budget: list[int]) -> Any:  # noqa: ANN401
    budget[0] -= 1
    if budget[0] < 0:
        return "[too many items]"
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value) if value.bit_length() < 1_000 else "[very large integer]"
    if isinstance(value, float):
        return float(value)
    if isinstance(value, str):
        return _shorten(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return f"[{len(value)} bytes]"
    if depth >= MAX_DEPTH:  # also ends lists that contain themselves
        return "[nested too deeply]"
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = {field.name: getattr(value, field.name) for field in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            if budget[0] <= 0:
                result["..."] = "[too many items]"
                break
            result[_shorten(str(key))] = _to_json(item, depth + 1, budget)
        return result
    if isinstance(value, list | tuple | set | frozenset):
        items = []
        for item in value:
            if budget[0] <= 0:
                items.append("[too many items]")
                break
            items.append(_to_json(item, depth + 1, budget))
        return items
    try:
        return _shorten(repr(value))
    except Exception:
        return f"[unprintable {type(value).__name__}]"
