"""Deterministic order references (C-07, ADR-0007 §6).

Why deterministic: if we crash or time out after sending an order, the restarted
engine must be able to ask the broker "does order X exist?" using a reference it
can recompute from persisted state. A random reference (what the Groww SDK does
by default) makes that impossible and defeats Groww's GA007 duplicate check.

The reference is the first 20 base32 characters of SHA-256(intent key):
100 bits, alphabet ``A-Z2-7``. The full intent key is stored locally (M5).
"""

from __future__ import annotations

import base64
import hashlib
import re

from growalgo.domain.trading import ORDER_REF_PATTERN

_REF = re.compile(ORDER_REF_PATTERN)
_PART = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
ORDER_REF_LENGTH = 20


def intent_key(strategy_id: str, signal_id: str, leg: str, attempt: int = 0) -> str:
    """Canonical intent key.

    ``attempt`` increases **only** after the previous attempt is proven not to
    exist at the broker (definitive rejection, or reconciled as absent). It is
    never increased to "retry" an order whose outcome is unknown.
    """
    if attempt < 0:
        raise ValueError("attempt must be >= 0")
    for part in (strategy_id, signal_id, leg):
        if not _PART.match(part):
            raise ValueError("intent key parts must be 1-64 chars of [A-Za-z0-9_.:-]")
    return f"{strategy_id}|{signal_id}|{leg}|{attempt}"


def make_order_ref(key: str) -> str:
    if not key:
        raise ValueError("intent key must not be empty")
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    ref = base64.b32encode(digest).decode("ascii")[:ORDER_REF_LENGTH]
    if not _REF.match(ref):  # pragma: no cover - guaranteed by base32 alphabet
        raise AssertionError("generated order_ref violates ORDER_REF_PATTERN")
    return ref
