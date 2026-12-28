"""Remove likely secrets from trace data and limit its size.

Pattern matching reduces risk but cannot catch every secret.

The SDK and the backend each have a copy of this file, because they are installed separately.
A backend test fails if the copies differ. Cleaning twice gives the same result as cleaning once.
"""

import json
import math
import re
from typing import Any

REDACTED = "[REDACTED]"
MAX_DEPTH = 30
_CUT = "... [truncated]"

# Compared with the key's letters and digits only, so "API-Key" and "api_key" both match.
_SENSITIVE_KEY_PARTS = re.compile(
    r"password|passwd|passphrase|secret|apikey|privatekey|authorization|cookie|credential"
    r"|(access|refresh|auth|id|session|bearer|csrf)token"
)
_SENSITIVE_KEYS = {"token", "auth", "pwd"}  # exact, so "max_tokens" is kept

_SECRET_VALUES = re.compile(
    r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,30}PRIVATE KEY-----|\Z)"
    r"|\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}"  # OpenAI, Anthropic, Stripe
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b|\bAIza[\w-]{30,}|\bxox[abeprs]-[\w-]{10,}"  # AWS, Google, Slack
    r"|\baro_[\w-]{20,}"  # our own API keys
    r"|\bglpat-[\w-]{20,}|\bnpm_[A-Za-z0-9]{30,}|\bhf_[A-Za-z0-9]{30,}"  # GitLab, npm, Hugging Face
    # JSON web tokens. "(?>" never tries a word twice, so crafted text cannot make this slow.
    r"|(?<![\w-])(?>[\w-]*?eyJ[\w-]{5,})\.[\w-]{5,}\.[\w-]*"
    r"|(?<=bearer )\S{8,}|(?<=authorization: basic )\S+",
    re.IGNORECASE | re.DOTALL,
)
_URL_LOGIN = re.compile(r"(?<=://)[^/\s:@]{0,200}:[^/\s@]{1,200}(?=@)")
_ASSIGNMENT = re.compile(
    r"""((?:password|passwd|pwd|secret|api[_-]?key|token)["']?\s{0,5}[:=]\s{0,5}["']?)[^\s"',;&]+""",
    re.IGNORECASE,
)


def clean_text(text: str, limit: int) -> str:
    """Redact first, then shorten, so cutting cannot leave part of a secret unrecognised."""
    text = text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    text = _SECRET_VALUES.sub(REDACTED, text)
    text = _URL_LOGIN.sub(REDACTED, text)
    text = _ASSIGNMENT.sub(rf"\1{REDACTED}", text)
    return text if len(text) <= limit else text[: limit - len(_CUT)] + _CUT


def _is_sensitive(key: str) -> bool:
    letters = re.sub(r"[^a-z0-9]", "", key.lower())
    return letters in _SENSITIVE_KEYS or bool(_SENSITIVE_KEY_PARTS.search(letters))


def _redact(value: Any, limit: int, depth: int) -> Any:  # noqa: ANN401 (any JSON value)
    if isinstance(value, str):
        return clean_text(value, limit)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # NaN and Infinity are not valid JSON
    if isinstance(value, dict | list) and depth >= MAX_DEPTH:
        return "[nested too deeply]"
    if isinstance(value, dict):
        return {
            clean_text(key, 200): REDACTED
            if _is_sensitive(key)
            else _redact(item, limit, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item, limit, depth + 1) for item in value]
    return value


def clean_json(value: Any, limit: int) -> Any:  # noqa: ANN401 (any JSON value)
    """Redact a JSON value. If it is still too large, keep only the start of it as text."""
    value = _redact(value, limit, 0)
    text = json.dumps(value)
    if len(text) <= limit:
        return value
    # Quotes and backslashes take two characters once this text is itself written as JSON.
    return {"_truncated": True, "preview": text[: (limit - 100) // 2]}
