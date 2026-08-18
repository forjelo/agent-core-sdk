from __future__ import annotations

import re
from typing import Any


SENSITIVE_KEY_RE = re.compile(
    r"(^|[._-])(secret|token|password|passwd|api[_-]?key|private[_-]?key|recovery|unseal|fernet|vault[_-]?key)([._-]|$)",
    re.I,
)

_TEXT_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\b(?:sk|sk-orca|sk-ant|AIza)[-_A-Za-z0-9]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:password|passwd|token|secret|api[_-]?key)\s*[:=]\s*)[^\s,;]+"), r"\1[REDACTED]"),
]


def redact_text(text: str, *, max_chars: int | None = None) -> str:
    value = str(text)
    for pattern, replacement in _TEXT_PATTERNS:
        value = pattern.sub(replacement, value)
    if max_chars is not None and len(value) > max_chars:
        value = value[:max_chars] + "…"
    return value


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if SENSITIVE_KEY_RE.search(str(key)):
                # Secret references may be represented by name, never by value.
                if str(key).lower() in {"secret", "secret_ref", "secret_refs"}:
                    out[str(key)] = sanitize(item)
                else:
                    out[str(key)] = "[REDACTED]"
            else:
                out[str(key)] = sanitize(item)
        return out
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, tuple):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def assert_safe_config_key(key: str) -> None:
    if SENSITIVE_KEY_RE.search(key):
        raise ValueError(f"calibration cannot write sensitive key: {key}")


def assert_no_secret_material(value: Any) -> None:
    """Reject mutation payloads that look like inline credential material.

    Secret *names/references* are allowed. Secret values are not.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            lower = str(key).lower()
            if lower in {"secret_refs", "secret_ref"}:
                if isinstance(item, list) and all(isinstance(v, str) for v in item):
                    continue
                if isinstance(item, str):
                    continue
            if SENSITIVE_KEY_RE.search(str(key)):
                raise ValueError(f"inline secret-bearing field is forbidden: {key}")
            assert_no_secret_material(item)
    elif isinstance(value, list):
        for item in value:
            assert_no_secret_material(item)
    elif isinstance(value, str):
        redacted = redact_text(value)
        if redacted != value:
            raise ValueError("mutation payload appears to contain secret material; use SecretRef names only")
