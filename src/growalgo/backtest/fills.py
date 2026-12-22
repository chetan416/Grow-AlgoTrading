"""Fill simulation at the next open (M8 T-35, M8_PLAN §3.2, SPEC §1.4).

Orders are decided at the close of day ``t`` and executed against the open of
the next session that has a bar. Fills are simulated: every record says so.

Rules:

- Price = raw open, moved against us by the strategy's slippage (x stress).
- **Gaps:** an exit fills at the open whatever the stop level was.
- **Limit (VB-1 gap filter):** an entry whose open is above the limit is not
  filled. A filled limit order never pays more than its limit.
- **Locked open** (``open = high = low = close`` on the fill day): no fill.
- **Participation:** at most ``max_participation`` of the fill day's volume.
- **Weight:** an entry's quantity is reduced, never increased, so its notional
  at the fill price stays within ``max_notional`` (ADR-0012 §4). If that leaves
  less than ``min_notional``, the entry is cancelled.
- **Entries** that cannot fill are cancelled (a stale breakout is a new trade).
  **Exits** that cannot fill, or fill partly, carry the rest to the next session.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from growalgo.domain.trading import Side
from growalgo.strategies.base import ExitReason, StrategyIdentity
from growalgo.strategies.market import MarketData


class FillStatus(StrEnum):
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"  # exits only; the rest carries over
    NO_BAR = "NO_BAR"  # exits carry over; entries are cancelled
    LOCKED = "LOCKED"
    LIMIT_NOT_REACHED = "LIMIT_NOT_REACHED"
    NO_VOLUME = "NO_VOLUME"
    BELOW_MIN_NOTIONAL = "BELOW_MIN_NOTIONAL"


@dataclass(frozen=True, slots=True)
class SimOrder:
    identity: StrategyIdentity
    symbol: str
    side: Side
    quantity: int
    signal_date: np.datetime64
    slippage_bps: float  # the strategy's assumption per side (SPEC §1.4), recorded with the order
    limit: float | None = None  # raw price; buys only
    exit_reasons: tuple[ExitReason, ...] = ()


@dataclass(frozen=True, slots=True)
class SimFill:
    """Outcome of one order on one session. ``simulated`` is always True here."""

    order: SimOrder
    session: np.datetime64
    status: FillStatus
    quantity: int = 0
    price: float = 0.0  # including slippage
    raw_open: float = 0.0
    slippage_bps: float = 0.0
    simulated: bool = True

    @property
    def remaining(self) -> int:
        return self.order.quantity - self.quantity


@dataclass(frozen=True, slots=True)
class FillRules:
    max_participation: float = 0.01
    min_notional_inr: float = 50_000.0
    # 1.5 for the stress run: multiplies slippage here and every explicit charge in
    # the portfolio (engine passes it on), so a stress run is stressed on both.
    cost_stress: float = 1.0

    def __post_init__(self) -> None:
        if not 0 < self.max_participation <= 1 or self.cost_stress < 1:
            raise ValueError("participation must be in (0, 1] and stress >= 1")


def fill_order(
    md: MarketData,
    order: SimOrder,
    t: int,
    rules: FillRules,
    *,
    max_notional: float | None = None,
) -> SimFill:
    """Try ``order`` at the open of panel row ``t`` (the session after its signal)."""
    j = md.symbol_index(order.symbol)
    session = md.dates[t]
    o, h, lo, c, vol = (float(a[t, j]) for a in (md.open, md.high, md.low, md.close, md.volume))

    def no(status: FillStatus) -> SimFill:
        return SimFill(order, session, status)

    if math.isnan(o):
        return no(FillStatus.NO_BAR)
    if o == h == lo == c:
        return no(FillStatus.LOCKED)
    buy = order.side is Side.BUY
    if buy and order.limit is not None and o > order.limit:
        return no(FillStatus.LIMIT_NOT_REACHED)

    bps = order.slippage_bps * rules.cost_stress
    price = o * (1 + bps / 1e4) if buy else o * (1 - bps / 1e4)
    if buy and order.limit is not None:
        price = min(price, order.limit)
    qty = min(order.quantity, math.floor(rules.max_participation * max(vol, 0.0)))
    if buy and max_notional is not None:
        qty = min(qty, math.floor(max_notional / price))
    if qty <= 0:
        return no(FillStatus.NO_VOLUME)
    if buy and qty * price < rules.min_notional_inr:
        return no(FillStatus.BELOW_MIN_NOTIONAL)
    status = FillStatus.FILLED if qty == order.quantity or buy else FillStatus.PARTIAL
    return SimFill(order, session, status, qty, price, o, bps)
