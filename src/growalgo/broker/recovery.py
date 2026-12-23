"""Resolving an unknown submission outcome (CLAUDE.md §8, ADR-0007 §2).

After ``OrderOutcomeUnknownError`` or ``DuplicateOrderRefError`` the only safe
next step is to ask the broker about *our* reference. This function never
calls ``place_order``.

``None`` means "the broker did not report this reference after N lookups". It
is **not** proof that the order does not exist (the broker may be slow to
index it); the execution policy in M12 decides what happens next and must keep
the intent blocked until reconciliation agrees.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from growalgo.broker.errors import BrokerNotFoundError
from growalgo.broker.ports import BrokerPort
from growalgo.domain.trading import OrderSnapshot, Segment


async def find_submitted_order(  # noqa: PLR0913 - keyword-only tuning/test hooks
    broker: BrokerPort,
    order_ref: str,
    segment: Segment,
    *,
    lookups: int = 3,
    delay_s: float = 2.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> OrderSnapshot | None:
    if lookups < 1:
        raise ValueError("lookups must be >= 1")
    for attempt in range(lookups):
        try:
            return await broker.get_order(order_ref, segment)
        except BrokerNotFoundError:
            if attempt + 1 < lookups:
                await sleep(delay_s)
    return None
