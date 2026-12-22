"""Simulated portfolio: cash, positions, costs, gross and net P&L (M8_PLAN §3).

Everything here is a simulation (``mode = BACKTEST``); records are labelled.

Share counts follow corporate actions. Prices before a split are scaled in the
adjusted series but not in the raw one. ``f = adj / raw`` is 0.2 before a 1:5
split and 1.0 after it, so a held position's shares are multiplied by
``f_new / f_old``: 100 shares become 500 and the position's value stays
continuous. A fraction of a share left by an odd ratio is dropped when the
position closes (an exchange pays fractions in cash; negligible at our sizes).

Dividends are not credited: adjusted prices cover splits and bonuses only. This
understates returns for strategies and benchmarks alike.

P&L per trade:
- **gross** = (exit price - entry price) x shares, with slippage inside the prices;
- **net** = gross - every explicit cost (both legs).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from growalgo.backtest.costs import CostBreakdown, CostSchedule, order_costs
from growalgo.backtest.fills import SimFill
from growalgo.domain.trading import Side
from growalgo.strategies.base import ExitReason, StrategyIdentity
from growalgo.strategies.market import MarketData


@dataclass(slots=True)
class SimPosition:
    identity: StrategyIdentity
    symbol: str
    signal_date: np.datetime64
    entry_date: np.datetime64
    shares: float  # raw shares now (rescaled by corporate actions)
    entry_value: float  # cash paid for the shares, before explicit costs
    entry_costs: float
    exit_value: float = 0.0  # cash received so far from partial exits, before costs
    exit_costs: float = 0.0

    def market_value(self, price: float) -> float:
        return self.shares * price


@dataclass(frozen=True, slots=True)
class TradeRecord:
    """A closed round trip. Simulated."""

    identity: StrategyIdentity
    symbol: str
    signal_date: np.datetime64
    entry_date: np.datetime64
    exit_date: np.datetime64
    entry_value: float
    exit_value: float
    costs: float
    exit_reasons: tuple[ExitReason, ...]
    simulated: bool = True

    @property
    def gross_pnl(self) -> float:
        return self.exit_value - self.entry_value

    @property
    def net_pnl(self) -> float:
        return self.gross_pnl - self.costs

    @property
    def net_return(self) -> float:
        return self.net_pnl / self.entry_value


@dataclass
class SimPortfolio:
    cash: float
    schedule: CostSchedule
    cost_multiplier: float = 1.0  # > 1 only in cost-stress runs
    positions: dict[str, SimPosition] = field(default_factory=dict)
    trades: list[TradeRecord] = field(default_factory=list)
    costs_paid: float = 0.0
    _factor: dict[str, float] = field(default_factory=dict)  # last adj/raw per held symbol
    _realised: dict[str, list[float]] = field(default_factory=dict)  # sid -> [net P&L, costs]

    def __post_init__(self) -> None:
        if not self.cash > 0:
            raise ValueError("starting cash must be positive (no capital is assumed)")
        if self.cost_multiplier < 1:
            raise ValueError("cost_multiplier must be >= 1")

    def _costs(self, fill: SimFill, notional: float, dp: bool = True) -> CostBreakdown:
        day = fill.session.astype("datetime64[D]").item()
        return order_costs(self.schedule, fill.order.side, notional, day, dp_charge=dp)

    def apply(self, md: MarketData, fill: SimFill, t: int) -> None:
        """Book a fill that happened at the open of panel row ``t``."""
        if fill.quantity <= 0:
            return
        o = fill.order
        notional = fill.quantity * fill.price
        c = self._costs(fill, notional).total * self.cost_multiplier
        self.costs_paid += c
        if o.side is Side.BUY:
            if o.symbol in self.positions:
                raise ValueError(f"{o.symbol} is already held: one owner per stock")
            self.cash -= notional + c
            self.positions[o.symbol] = SimPosition(
                o.identity, o.symbol, o.signal_date, fill.session, float(fill.quantity), notional, c
            )
            self._factor[o.symbol] = _factor(md, o.symbol, t)
            return
        pos = self.positions[o.symbol]
        if fill.quantity > math.floor(pos.shares + 1e-9):
            raise ValueError(f"selling {fill.quantity} of {o.symbol} but only {pos.shares} held")
        self.cash += notional - c
        pos.exit_value += notional
        pos.exit_costs += c
        pos.shares -= fill.quantity
        if pos.shares < 1:  # fully sold (a sub-share fraction may remain after a split)
            self.trades.append(
                TradeRecord(
                    pos.identity,
                    pos.symbol,
                    pos.signal_date,
                    pos.entry_date,
                    fill.session,
                    pos.entry_value,
                    pos.exit_value,
                    pos.entry_costs + pos.exit_costs,
                    o.exit_reasons,
                )
            )
            done = self._realised.setdefault(pos.identity.strategy_id, [0.0, 0.0])
            done[0] += self.trades[-1].net_pnl
            done[1] += self.trades[-1].costs
            del self.positions[o.symbol]
            self._factor.pop(o.symbol, None)

    def apply_corporate_actions(self, md: MarketData, t: int) -> None:
        """Rescale held shares when ``adj / raw`` changed since the last session."""
        for sym, pos in self.positions.items():
            f = _factor(md, sym, t)
            if math.isnan(f):
                continue  # no bar today: rescale when the next bar arrives
            prev = self._factor.get(sym, f)
            if not math.isnan(prev) and abs(f / prev - 1) > 1e-9:
                pos.shares *= f / prev
            self._factor[sym] = f

    def strategy_pnl(self, md: MarketData, t: int) -> dict[str, tuple[float, float]]:
        """(net P&L to date, costs to date) per strategy, open positions marked at the
        close of ``t``. Summed over strategies, net P&L equals equity minus starting cash:
        every rupee of change comes from a trade (no dividends, no interest)."""
        out = {sid: (pc[0], pc[1]) for sid, pc in self._realised.items()}
        for sym, pos in self.positions.items():
            sid = pos.identity.strategy_id
            p, c = out.get(sid, (0.0, 0.0))
            cost = pos.entry_costs + pos.exit_costs
            value = pos.market_value(last_close(md, sym, t)) + pos.exit_value
            out[sid] = (p + value - pos.entry_value - cost, c + cost)
        return out

    def equity(self, md: MarketData, t: int) -> float:
        """Cash plus positions at the raw close (last available close if no bar)."""
        value = self.cash
        for sym, pos in self.positions.items():
            value += pos.market_value(last_close(md, sym, t))
        return value


def _factor(md: MarketData, symbol: str, t: int) -> float:
    j = md.symbol_index(symbol)
    raw, adj = float(md.close[t, j]), float(md.adj_close[t, j])
    return adj / raw if raw > 0 else math.nan


def last_close(md: MarketData, symbol: str, t: int) -> float:
    j = md.symbol_index(symbol)
    col = md.close[: t + 1, j]
    valid = np.flatnonzero(~np.isnan(col))
    if len(valid) == 0:
        raise ValueError(f"{symbol} has no close up to row {t}")
    return float(col[valid[-1]])
