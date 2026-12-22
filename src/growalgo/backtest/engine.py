"""The daily backtest engine (M8_PLAN §3, decision D1: one event-driven engine).

It calls the same strategy and allocation code that paper trading will use.
Each panel row ``t`` is one session:

1. **Open of t.** Apply corporate actions to held shares (an ex-date moves the
   raw price), then execute the orders decided at the close of ``t-1``: exits
   first, entries second. An exit sells every share held *now*. Entries that
   cannot fill are cancelled; exits that cannot fill carry over.
2. **Close of t.** Check exits for every position, collect entry candidates
   from each strategy, run the shared allocator on the book, queue the orders
   for the next open, record equity.

Nothing decided at the close of ``t`` sees row ``t+1``; it only enters through
the fills, which happen at that open. Everything produced is simulated and
labelled ``run_kind = "BACKTEST"``. A backtest is a run inside the RESEARCH
process mode (ADR-0003); it is not a separate process mode.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.fills import FillRules, FillStatus, SimFill, SimOrder, fill_order
from growalgo.backtest.portfolio import SimPortfolio, TradeRecord, last_close
from growalgo.domain.trading import Side
from growalgo.portfolio.allocation import (
    AllocationDecision,
    AllocationPolicy,
    Book,
    Holding,
    allocate,
)
from growalgo.strategies.base import OpenPosition, Strategy, StrategyIdentity, Unchecked
from growalgo.strategies.market import MarketData


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    initial_cash: float  # required: no capital amount is assumed anywhere
    policy: AllocationPolicy
    fill_rules: FillRules = field(default_factory=FillRules)
    first_row: int = 0  # first session simulated (features may warm up before it)
    last_row: int | None = None

    def __post_init__(self) -> None:
        if not self.initial_cash > 0:
            raise ValueError("initial_cash must be positive")


RUN_KIND = "BACKTEST"


@dataclass
class BacktestResult:
    run_kind: str
    initial_cash: float
    strategies: list[StrategyIdentity]
    dates: np.ndarray  # sessions simulated
    equity: np.ndarray  # at each close, net of every cost
    cash: np.ndarray
    costs_cum: np.ndarray  # explicit costs paid up to each close
    exposure: np.ndarray  # market value of positions at each close
    traded: np.ndarray  # notional bought and sold at each session's open
    strategy_pnl: dict[str, np.ndarray]  # net P&L to date per strategy, marked at the close
    strategy_costs: dict[str, np.ndarray]  # explicit costs to date per strategy
    trades: list[TradeRecord]
    open_positions: dict[str, float]  # symbol -> shares still held at the end
    decisions: list[AllocationDecision]
    fills: list[SimFill]
    unchecked: Counter[Unchecked]
    costs_paid: float
    unverified_costs: dict[str, str]
    known_biases: list[str] = field(default_factory=list)
    simulated: bool = True

    @property
    def cancelled_entries(self) -> list[SimFill]:
        return [
            f for f in self.fills if f.order.side is Side.BUY and f.status is not FillStatus.FILLED
        ]


def run_backtest(
    md: MarketData,
    strategies: Sequence[Strategy],
    schedule: CostSchedule,
    config: BacktestConfig,
) -> BacktestResult:
    return _Run(md, strategies, schedule, config).run()


class _Run:
    def __init__(
        self,
        md: MarketData,
        strategies: Sequence[Strategy],
        schedule: CostSchedule,
        config: BacktestConfig,
    ) -> None:
        self.by_id = {s.strategy_id: s for s in strategies}
        if len(self.by_id) != len(strategies):
            raise ValueError("each strategy may appear once")
        if set(self.by_id) != set(config.policy.priority):
            raise ValueError("the allocation policy must list exactly the strategies being run")
        for s in strategies:
            if s.md is not md:
                raise ValueError(f"{s.strategy_id} was built on a different panel")
        self.last = len(md.dates) - 1 if config.last_row is None else config.last_row
        if not 0 <= config.first_row <= self.last < len(md.dates):
            raise ValueError("first_row and last_row must lie inside the panel")
        self.md, self.strategies, self.schedule, self.config = md, strategies, schedule, config
        self.pf = SimPortfolio(
            config.initial_cash, schedule, cost_multiplier=config.fill_rules.cost_stress
        )
        self.entries: list[SimOrder] = []
        self.exits: dict[str, SimOrder] = {}
        self.decisions: list[AllocationDecision] = []
        self.fills: list[SimFill] = []
        self.unchecked: Counter[Unchecked] = Counter()
        self.prev_equity = config.initial_cash

    def run(self) -> BacktestResult:
        rows = range(self.config.first_row, self.last + 1)
        n = len(rows)
        series = {name: np.zeros(n) for name in ("equity", "cash", "costs", "exposure", "traded")}
        pnl = {sid: np.zeros(n) for sid in self.by_id}
        costs = {sid: np.zeros(n) for sid in self.by_id}
        for k, t in enumerate(rows):
            fills_before = len(self.fills)
            self._open(t)
            self._queue_exits(t)
            if t < self.last:
                self._queue_entries(t)
            self.prev_equity = self.pf.equity(self.md, t)
            series["equity"][k], series["cash"][k] = self.prev_equity, self.pf.cash
            series["costs"][k] = self.pf.costs_paid
            series["exposure"][k] = self.prev_equity - self.pf.cash
            series["traded"][k] = sum(f.quantity * f.price for f in self.fills[fills_before:])
            for sid, (p, c) in self.pf.strategy_pnl(self.md, t).items():
                pnl[sid][k], costs[sid][k] = p, c
        return self._result(series, pnl, costs)

    # --- open of t ---------------------------------------------------------------

    def _open(self, t: int) -> None:
        self.pf.apply_corporate_actions(self.md, t)
        for sym, pending in list(self.exits.items()):
            order = _with_quantity(pending, math.floor(self.pf.positions[sym].shares + 1e-9))
            f = fill_order(self.md, order, t, self.config.fill_rules)
            self.fills.append(f)
            self.pf.apply(self.md, f, t)
            if sym not in self.pf.positions:
                del self.exits[sym]  # sold; otherwise it carries over to the next open
        cap = self.config.policy.max_weight * self.prev_equity
        for order in self.entries:
            f = fill_order(self.md, order, t, self.config.fill_rules, max_notional=cap)
            self.fills.append(f)
            self.pf.apply(self.md, f, t)
        self.entries = []

    # --- close of t --------------------------------------------------------------

    def _queue_exits(self, t: int) -> None:
        for sym, pos in self.pf.positions.items():
            if sym in self.exits:
                continue
            strategy = self.by_id[pos.identity.strategy_id]
            check = strategy.check_exit(
                OpenPosition(pos.identity.strategy_id, sym, pos.signal_date, pos.entry_date), t
            )
            if check.unchecked is not None:
                self.unchecked[check.unchecked] += 1
            if check.exit is not None:
                self.exits[sym] = SimOrder(
                    pos.identity,
                    sym,
                    Side.SELL,
                    max(1, math.floor(pos.shares + 1e-9)),
                    self.md.dates[t],
                    strategy.slippage_bps_per_side,
                    None,
                    check.exit.reasons,
                )

    def _queue_entries(self, t: int) -> None:
        candidates = [c for s in self.strategies for c in s.entries(t)]
        if not candidates:
            return
        book = Book(
            cash=self.pf.cash,
            holdings=tuple(
                Holding(
                    sym, p.identity.strategy_id, math.floor(p.shares), last_close(self.md, sym, t)
                )
                for sym, p in self.pf.positions.items()
            ),
            pending_exits=frozenset(self.exits),
        )
        today = allocate(candidates, book, self.config.policy)
        self.decisions.extend(today)
        for d in today:
            if d.accepted:
                c = d.candidate
                self.entries.append(
                    SimOrder(
                        c.identity,
                        c.symbol,
                        Side.BUY,
                        d.shares,
                        c.signal_date,
                        self.by_id[c.identity.strategy_id].slippage_bps_per_side,
                        c.max_entry_price,
                    )
                )

    # --- result ------------------------------------------------------------------

    def _result(
        self,
        series: dict[str, np.ndarray],
        pnl: dict[str, np.ndarray],
        costs: dict[str, np.ndarray],
    ) -> BacktestResult:
        biases = [
            "dividends are not credited (adjusted prices cover splits and bonuses only)",
            "ca_review marks a symbol's whole queried range (M7 K1)",
        ]
        if self.md.surveillance is None:
            biases.append("no point-in-time surveillance lists (ADR-0013 P6)")
        dates = self.md.dates[self.config.first_row : self.last + 1]
        first, final = (d.astype("datetime64[D]").item() for d in (dates[0], dates[-1]))
        return BacktestResult(
            run_kind=RUN_KIND,
            initial_cash=self.config.initial_cash,
            strategies=[s.identity for s in self.strategies],
            dates=dates,
            equity=series["equity"],
            cash=series["cash"],
            costs_cum=series["costs"],
            exposure=series["exposure"],
            traded=series["traded"],
            strategy_pnl=pnl,
            strategy_costs=costs,
            trades=self.pf.trades,
            open_positions={sym: p.shares for sym, p in self.pf.positions.items()},
            decisions=self.decisions,
            fills=self.fills,
            unchecked=self.unchecked,
            costs_paid=self.pf.costs_paid,
            unverified_costs=self.schedule.unverified(first, final),
            known_biases=biases,
        )


def _with_quantity(order: SimOrder, quantity: int) -> SimOrder:
    return SimOrder(
        order.identity,
        order.symbol,
        order.side,
        max(quantity, 1),
        order.signal_date,
        order.slippage_bps,
        order.limit,
        order.exit_reasons,
    )
