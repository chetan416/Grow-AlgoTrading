"""Time-ordered unique identifiers (ULIDs) for events, traces, tasks and intents.

A ULID is 128 bits: a 48-bit millisecond Unix timestamp followed by 80 random
bits, written as 26 Crockford base32 characters. Sorting ULIDs as strings
sorts them by creation time, and they can be generated in any process without
coordination (ADR-0002).

Within one process, IDs generated in the same millisecond are kept strictly
increasing by incrementing the random part ("monotonic" ULIDs).
"""

from __future__ import annotations

import re
import secrets
import threading
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32 (no I, L, O, U)
_RANDOM_BITS = 80
_RANDOM_MAX = (1 << _RANDOM_BITS) - 1
_TIME_MAX = (1 << 48) - 1

ULID_PATTERN = r"^[0-9A-HJKMNP-TV-Z]{26}$"
_ULID_RE = re.compile(ULID_PATTERN)


class _MonotonicUlidGenerator:
    """Thread-safe generator guaranteeing strictly increasing IDs per process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_ms = -1
        self._last_rand = 0

    def new(self, now_ms: int | None = None) -> str:
        with self._lock:
            ms = now_ms if now_ms is not None else time.time_ns() // 1_000_000
            if not 0 <= ms <= _TIME_MAX:
                raise ValueError(f"timestamp out of ULID range: {ms}")
            if ms <= self._last_ms:
                # Same (or earlier, if the clock stepped back) millisecond:
                # keep the previous timestamp and increment the random part.
                ms = self._last_ms
                rand = self._last_rand + 1
                if rand > _RANDOM_MAX:
                    raise OverflowError("ULID random component exhausted within one millisecond")
            else:
                rand = secrets.randbits(_RANDOM_BITS)
            self._last_ms, self._last_rand = ms, rand
            return encode((ms << _RANDOM_BITS) | rand)


def encode(value: int) -> str:
    """Encode a 128-bit integer as 26 Crockford base32 characters."""
    if not 0 <= value < (1 << 128):
        raise ValueError("ULID value must fit in 128 bits")
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def timestamp_ms(ulid: str) -> int:
    """Return the millisecond timestamp embedded in a ULID."""
    if not is_ulid(ulid):
        raise ValueError(f"not a ULID: {ulid!r}")
    value = 0
    for ch in ulid:
        value = (value << 5) | _ALPHABET.index(ch)
    return value >> _RANDOM_BITS


def is_ulid(value: str) -> bool:
    """True if ``value`` is a syntactically valid ULID."""
    return bool(_ULID_RE.match(value))


_GENERATOR = _MonotonicUlidGenerator()


def new_id() -> str:
    """Return a new monotonic ULID for this process."""
    return _GENERATOR.new()
