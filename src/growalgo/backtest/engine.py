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

import dataclasses
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.fills import FillRules, FillStatus, SimFill, SimOrder, fill_order
from growalgo.backtest.portfolio import SimPortfolio, TradeRecord, last_close
from growalgo.backtest.risk_bridge import (
    ASSUMPTIONS,
    BacktestRisk,
    RiskBridge,
    RiskLedger,
    entry_intent,
    exit_intent,
)
from growalgo.domain.trading import Side
from growalgo.portfolio.allocation import (
    AllocationDecision,
    AllocationPolicy,
    Book,
    Holding,
    allocate,
)
from growalgo.risk.model import Holding as RiskHolding
from growalgo.risk.model import PendingEntry
from growalgo.strategies.base import (
    EntryCandidate,
    OpenPosition,
    Strategy,
    StrategyIdentity,
    Unchecked,
)
from growalgo.strategies.market import MarketData


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    initial_cash: float  # required: no capital amount is assumed anywhere
    policy: AllocationPolicy
    fill_rules: FillRules = field(default_factory=FillRules)
    first_row: int = 0  # first session simulated (features may warm up before it)
    last_row: int | None = None
    # None: no risk gateway (M8 behaviour). Set: every order passes growalgo.risk (M9 D5).
    risk: BacktestRisk | None = None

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
    risk: RiskLedger | None = None  # None when the run had no risk gateway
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
        self.prev_equity_at_close = config.initial_cash
        self.risk = RiskBridge(md, config.risk) if config.risk is not None else None

    def run(self) -> BacktestResult:
        rows = range(self.config.first_row, self.last + 1)
        n = len(rows)
        series = {name: np.zeros(n) for name in ("equity", "cash", "costs", "exposure", "traded")}
        pnl = {sid: np.zeros(n) for sid in self.by_id}
        costs = {sid: np.zeros(n) for sid in self.by_id}
        for k, t in enumerate(rows):
            fills_before = len(self.fills)
            self._open(t)
            self.prev_equity_at_close = self.pf.equity(self.md, t)
            if self.risk is not None:  # the close of t, before orders for t+1 are decided
                self.risk.close(t, self.prev_equity_at_close)
            if t + 1 < len(self.md.dates):  # the panel's last row has no next open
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
                if not self._exit_approved(t, sym):
                    continue  # re-checked at the next close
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
        today = allocate(candidates, book, self._policy(t))
        self.decisions.extend(today)
        batch = _Batch()
        for d in today:
            if d.accepted:
                c = d.candidate
                if not self._entry_approved(t, d.shares, c, batch):
                    continue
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

    # --- risk gateway (M9 D5) -----------------------------------------------------

    def _policy(self, t: int) -> AllocationPolicy:
        """The allocation policy, scaled by the size factor risk publishes."""
        policy = self.config.policy
        if self.risk is None:
            return policy
        context = self.risk.context(
            t,
            equity=self.prev_equity_at_close,
            cash=self.pf.cash,
            holdings=self._risk_holdings(t),
            pending=(),
            entries_today={},
        )
        f = self.risk.size_factor(context)
        if f >= 1:
            return policy
        return dataclasses.replace(
            policy, max_weight=policy.max_weight * f, risk_per_trade=policy.risk_per_trade * f
        )

    def _risk_holdings(self, t: int) -> tuple[RiskHolding, ...]:
        return tuple(
            RiskHolding(
                sym,
                p.identity.strategy_id,
                math.floor(p.shares + 1e-9),
                last_close(self.md, sym, t),
            )
            for sym, p in self.pf.positions.items()
        )

    def _exit_approved(self, t: int, sym: str) -> bool:
        if self.risk is None:
            return True
        pos = self.pf.positions[sym]
        ident = pos.identity
        intent = exit_intent(
            strategy_id=ident.strategy_id,
            version=ident.version,
            config_hash=ident.config_hash,
            symbol=sym,
            shares=pos.shares,
            reference_price=last_close(self.md, sym, t),
            signal=_day(self.md.dates[t]),
            session=self.risk.session_of(t),
        )
        context = self.risk.context(
            t,
            equity=self.prev_equity_at_close,
            cash=self.pf.cash,
            holdings=self._risk_holdings(t),
            pending=(),
            entries_today={},
        )
        return self.risk.check(intent, context)

    def _entry_approved(self, t: int, shares: int, c: EntryCandidate, batch: _Batch) -> bool:
        if self.risk is None:
            return True
        ident = c.identity
        intent = entry_intent(
            strategy_id=ident.strategy_id,
            version=ident.version,
            config_hash=ident.config_hash,
            symbol=c.symbol,
            quantity=shares,
            reference_price=c.ref_price,
            limit=c.max_entry_price,
            stop_pct=c.stop_pct,
            signal=_day(c.signal_date),
            session=self.risk.session_of(t),
        )
        context = self.risk.context(
            t,
            equity=self.prev_equity_at_close,
            cash=self.pf.cash,
            holdings=self._risk_holdings(t),
            pending=tuple(batch.pending),
            entries_today=batch.per_strategy,
        )
        if not self.risk.check(intent, context):
            return False
        batch.pending.append(
            PendingEntry(intent.intent_id, c.symbol, ident.strategy_id, intent.notional)
        )
        batch.per_strategy[ident.strategy_id] = batch.per_strategy.get(ident.strategy_id, 0) + 1
        return True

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
        if self.risk is not None:
            biases.append(ASSUMPTIONS)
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
            risk=self.risk.ledger if self.risk is not None else None,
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


@dataclass
class _Batch:
    """Entries approved so far for one session: they already use budget."""

    pending: list[PendingEntry] = field(default_factory=list)
    per_strategy: dict[str, int] = field(default_factory=dict)


def _day(d: np.datetime64) -> date:
    result: date = d.astype("datetime64[D]").item()
    return result
