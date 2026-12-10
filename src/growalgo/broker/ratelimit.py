"""Client-side rate limiting with several sliding windows (A1, ADR-0007 §5).

Groww publishes limits per *category* and per *window* (e.g. orders: 10/s and
250/min). A token bucket models one window well; we need several at once, so
this keeps the timestamps of recent calls and checks every window before
letting a call through. Memory is bounded by the largest window's limit.

Clock and sleep are injectable so tests run instantly and deterministically.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from growalgo.broker.errors import BrokerRateLimitedError


@dataclass(frozen=True, slots=True)
class Window:
    limit: int
    seconds: float

    def __post_init__(self) -> None:
        if self.limit < 1 or self.seconds <= 0:
            raise ValueError("window needs limit >= 1 and seconds > 0")

    def scaled(self, safety: float) -> Window:
        """This window reduced to ``safety`` x its limit (at least 1)."""
        return Window(max(1, math.floor(self.limit * safety)), self.seconds)


class SlidingWindowLimiter:
    def __init__(
        self,
        windows: Sequence[Window],
        *,
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not windows:
            raise ValueError("at least one window is required")
        self.windows = tuple(windows)
        self._now = now
        self._sleep = sleep
        self._longest = max(w.seconds for w in self.windows)
        self._calls: deque[float] = deque(maxlen=max(w.limit for w in self.windows))
        self._lock = asyncio.Lock()

    def wait_time(self) -> float:
        """Seconds until one more call would be allowed (0 if allowed now)."""
        t = self._now()
        while self._calls and self._calls[0] <= t - self._longest:
            self._calls.popleft()
        wait = 0.0
        for w in self.windows:
            in_window = [c for c in self._calls if c > t - w.seconds]
            if len(in_window) >= w.limit:
                oldest_blocking = in_window[len(in_window) - w.limit]
                wait = max(wait, oldest_blocking + w.seconds - t)
        return wait

    async def acquire(self, *, max_wait: float | None = None) -> None:
        """Wait for a slot, then record the call.

        With ``max_wait``, raise :class:`BrokerRateLimitedError` instead of
        waiting longer than that (used for the daily token budget).
        """
        async with self._lock:
            while True:
                wait = self.wait_time()
                if wait <= 0:
                    self._calls.append(self._now())
                    return
                if max_wait is not None and wait > max_wait:
                    raise BrokerRateLimitedError(
                        f"client-side rate budget exhausted; next slot in {wait:.0f}s"
                    )
                await self._sleep(wait)
