"""Redact secrets from log output.

Two layers of protection:
1. Exact values of secrets loaded at runtime are registered and replaced.
2. Generic credential patterns (Bearer tokens, ``key=value`` credentials,
   long hex strings, JWTs, private-key blocks) are replaced even if they
   were never registered.

Attach :class:`RedactingFilter` to every handler (done by the logging setup
in later milestones).
"""

from __future__ import annotations

import logging
import re
import threading

REDACTED = "[REDACTED]"
_MIN_SECRET_LENGTH = 4

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), f"Bearer {REDACTED}"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|api[_-]?secret|secret|access[_-]?token|token|totp[_-]?secret"
            r"|password|passwd|authorization)(\"?\s*[:=]\s*\"?)[^\s\"',;}&]+"
        ),
        rf"\1\2{REDACTED}",
    ),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), REDACTED),
    (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
        REDACTED,
    ),
)


class _SecretRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: set[str] = set()

    def add(self, value: str) -> None:
        if len(value) >= _MIN_SECRET_LENGTH:
            with self._lock:
                self._values.add(value)

    def snapshot(self) -> list[str]:
        with self._lock:
            # Longest first so a secret that contains another is fully replaced.
            return sorted(self._values, key=len, reverse=True)

    def clear(self) -> None:
        with self._lock:
            self._values.clear()


_REGISTRY = _SecretRegistry()


def register_secret(value: str) -> None:
    """Register a runtime secret value so it is always redacted from logs."""
    _REGISTRY.add(value)


def clear_registered_secrets() -> None:
    """Forget registered secrets (for tests)."""
    _REGISTRY.clear()


def redact(text: str) -> str:
    """Return ``text`` with registered secrets and credential patterns removed."""
    for value in _REGISTRY.snapshot():
        text = text.replace(value, REDACTED)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Logging filter that redacts the fully formatted message and exception text."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            formatter = logging.Formatter()
            record.exc_text = redact(formatter.formatException(record.exc_info))
            record.exc_info = None
        return True
