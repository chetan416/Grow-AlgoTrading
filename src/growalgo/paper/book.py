"""The paper portfolio as a fold of recorded facts (M10_PLAN §3.3, D4).

Cash, positions, costs and P&L are never stored as mutable state. They are what
the recorded fills and share rescales add up to, booked through the same
``SimPortfolio`` primitives the backtest uses. A restart, an audit and the
nightly reconciliation all rebuild the portfolio the same way.

Within a session the order is the engine's: corporate-action rescales at the
open, then exits, then entries.
"""

from __future__ import annotations

import math

import numpy as np

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.fills import FillStatus, SimFill, SimOrder
from growalgo.backtest.portfolio import SimPortfolio
from growalgo.domain.trading import Side
from growalgo.storage.paper_ledger import FillRecord, IntentRecord, RescaleRecord
from growalgo.strategies.base import ExitReason, StrategyIdentity
from growalgo.strategies.market import MarketData

_RESCALE, _SELL, _BUY = 0, 1, 2


def sim_order(r: IntentRecord) -> SimOrder:
    i = r.intent
    return SimOrder(
        StrategyIdentity(i.strategy_id, i.strategy_version, i.strategy_config_hash),
        i.symbol,
        i.side,
        i.quantity,
        np.datetime64(i.signal_date, "D"),
        r.slippage_bps,
        i.limit_price,
        tuple(ExitReason(x) for x in r.exit_reasons),
    )


def sim_fill(f: FillRecord, r: IntentRecord) -> SimFill:
    return SimFill(
        sim_order(r),
        np.datetime64(f.session, "D"),
        FillStatus(f.status),
        f.quantity,
        f.price,
        f.raw_open,
        f.slippage_bps,
    )


def fold(
    capital: float,
    schedule: CostSchedule,
    fills: list[tuple[FillRecord, IntentRecord]],
    rescales: list[RescaleRecord],
) -> SimPortfolio:
    """Rebuild the paper portfolio from its records, in the engine's order."""
    pf = SimPortfolio(capital, schedule)
    events: list[tuple[tuple[object, ...], object]] = []
    for k, x in enumerate(rescales):
        events.append(((x.session, _RESCALE, k), x))
    for k, (f, r) in enumerate(fills):
        kind = _SELL if r.intent.side is Side.SELL else _BUY
        events.append(((f.session, kind, k), (f, r)))
    for _, e in sorted(events, key=lambda kv: kv[0]):
        if isinstance(e, RescaleRecord):
            if e.symbol not in pf.positions:
                raise ValueError(f"rescale of {e.symbol} on {e.session}, which is not held")
            pf.scale_shares(e.symbol, e.ratio)
        else:
            f, r = e  # type: ignore[misc]
            pf.book(sim_fill(f, r), f.costs, math.nan if f.factor is None else f.factor)
    return pf


def split_ratio(md: MarketData, symbol: str, t: int) -> float | None:
    """The share multiplier a corporate action applies at row ``t``, measured on one
    panel: adj/raw at ``t`` over adj/raw at the symbol's previous bar. ``None``
    when there is nothing to apply: no bar at ``t``, no earlier bar, or no change."""
    j = md.symbol_index(symbol)
    raw, adj = md.close[: t + 1, j], md.adj_close[: t + 1, j]
    valid = np.flatnonzero(~np.isnan(raw) & (raw > 0))
    if len(valid) < 2 or valid[-1] != t:
        return None
    now, before = valid[-1], valid[-2]
    ratio = float((adj[now] / raw[now]) / (adj[before] / raw[before]))
    return None if abs(ratio - 1) <= 1e-9 else ratio
