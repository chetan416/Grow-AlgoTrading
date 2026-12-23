"""The daily backtest engine (M8_PLAN §3, decision D1: one event-driven engine).

It calls the same strategy and allocation code that paper trading will use.
Each panel row ``t`` is one session:

1. **Open of t.** Apply corporate actions to held shares (an ex-date moves the
   raw price), then execute the orders sent for this open: exits first,
   entries second. Entries that cannot fill are cancelled.
2. **Close of t.** Ask each strategy about the positions it holds, size entry
   candidates with the shared allocator, then pass every order through risk
   (when the run has a gateway) and send the approved ones for the next open.
   Record equity.

**An exit, once decided, stands until the shares are sold** (M10 step 4). Each
close re-issues it as a new order for the shares then held, with a new risk
check, as paper trading must (an approval is good for one order and one
session). It is not asked of the strategy again. Its quantity is fixed at the
close; an exit that fills partly, or not at all, is re-issued at the next close.

Every order decided is kept in ``proposals`` with risk's verdict and whether it
was sent. ``BacktestConfig.not_sent`` lists orders paper trading decided but
never sent (a missed morning, a broker refusal): the replay check (M10_PLAN
§3.4) feeds them back so the engine follows the same path.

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
from datetime import date, timedelta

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
from growalgo.risk.model import OrderIntent, PendingEntry
from growalgo.strategies.base import (
    ExitReason,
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
    # Intent IDs decided but never sent in paper trading (replay only; M10_PLAN §3.4).
    not_sent: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.initial_cash > 0:
            raise ValueError("initial_cash must be positive")
        if self.not_sent and self.risk is None:
            raise ValueError("not_sent is for replaying paper trading, which always has risk")


@dataclass(frozen=True, slots=True)
class Proposal:
    """An order decided at the close of ``decided``, risk's verdict, and whether it was
    sent for the next open. Simulated."""

    decided: np.datetime64
    intent_id: str
    order: SimOrder
    approved: bool  # True when the run has no gateway
    sent: bool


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
    proposals: list[Proposal] = field(default_factory=list)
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
        self.entries: list[SimOrder] = []  # sent for the next open
        self.sells: list[SimOrder] = []  # sent for the next open
        self.exits: dict[str, tuple[ExitReason, ...]] = {}  # decided, until the shares are sold
        self.proposals: list[Proposal] = []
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
            self._close(t)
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
        for sent in self.sells:
            sym = sent.symbol
            # The quantity was fixed at the close; a split since then leaves the
            # extra shares held, and the exit is re-issued for them.
            held = math.floor(self.pf.positions[sym].shares + 1e-9)
            f = fill_order(
                self.md, _with_quantity(sent, min(sent.quantity, held)), t, self.config.fill_rules
            )
            self.fills.append(f)
            self.pf.apply(self.md, f, t)
            if sym not in self.pf.positions:
                del self.exits[sym]  # sold; otherwise re-issued at this close
        self.sells = []
        cap = self.config.policy.max_weight * self.prev_equity
        for order in self.entries:
            f = fill_order(self.md, order, t, self.config.fill_rules, max_notional=cap)
            self.fills.append(f)
            self.pf.apply(self.md, f, t)
        self.entries = []

    # --- close of t --------------------------------------------------------------

    def _close(self, t: int) -> None:
        """Decide at the close of ``t``; risk checks after the recorded external
        events that preceded the next session's checks (replay only)."""
        has_next = t + 1 < len(self.md.dates) or self.final
        if has_next:  # the panel's last row has no next open, unless the session is known
            self._decide_exits(t)
        sized = self._size_entries(t) if has_next and (t < self.last or self.final) else []
        if self.risk is not None:
            self.risk.before_decisions(t)
        if has_next:
            self._send_exits(t)
        self._send_entries(t, sized)

    @property
    def final(self) -> bool:
        """True when the session after the panel's last row is known (paper replay)."""
        return self.config.risk is not None and self.config.risk.next_session is not None

    def _decide_exits(self, t: int) -> None:
        for sym, pos in self.pf.positions.items():
            if sym in self.exits:
                continue  # decided earlier: stands until sold
            strategy = self.by_id[pos.identity.strategy_id]
            check = strategy.check_exit(
                OpenPosition(pos.identity.strategy_id, sym, pos.signal_date, pos.entry_date), t
            )
            if check.unchecked is not None:
                self.unchecked[check.unchecked] += 1
            if check.exit is not None:
                self.exits[sym] = check.exit.reasons

    def _send_exits(self, t: int) -> None:
        for sym, reasons in self.exits.items():
            pos = self.pf.positions[sym]
            ident = pos.identity
            order = SimOrder(
                ident,
                sym,
                Side.SELL,
                max(1, math.floor(pos.shares + 1e-9)),
                self.md.dates[t],
                self.by_id[ident.strategy_id].slippage_bps_per_side,
                None,
                reasons,
            )
            intent = exit_intent(
                strategy_id=ident.strategy_id,
                version=ident.version,
                config_hash=ident.config_hash,
                symbol=sym,
                shares=pos.shares,
                reference_price=last_close(self.md, sym, t),
                signal=_day(self.md.dates[t]),
                session=self._session_of(t),
            )
            if self._record(t, intent, order, self._exit_approved(t, intent)):
                self.sells.append(order)

    def _record(self, t: int, intent: OrderIntent, order: SimOrder, approved: bool) -> bool:
        sent = approved and intent.intent_id not in self.config.not_sent
        self.proposals.append(Proposal(self.md.dates[t], intent.intent_id, order, approved, sent))
        return sent

    def _session_of(self, t: int) -> date:
        if self.risk is not None:
            return self.risk.session_of(t)
        if t + 1 < len(self.md.dates):
            return _day(self.md.dates[t + 1])
        return _day(self.md.dates[t]) + timedelta(days=1)

    def _size_entries(self, t: int) -> list[AllocationDecision]:
        candidates = [c for s in self.strategies for c in s.entries(t)]
        if not candidates:
            return []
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
        return [d for d in today if d.accepted]

    def _send_entries(self, t: int, accepted: list[AllocationDecision]) -> None:
        batch = _Batch()
        for d in accepted:
            c = d.candidate
            ident = c.identity
            order = SimOrder(
                ident,
                c.symbol,
                Side.BUY,
                d.shares,
                c.signal_date,
                self.by_id[ident.strategy_id].slippage_bps_per_side,
                c.max_entry_price,
            )
            intent = entry_intent(
                strategy_id=ident.strategy_id,
                version=ident.version,
                config_hash=ident.config_hash,
                symbol=c.symbol,
                quantity=d.shares,
                reference_price=c.ref_price,
                limit=c.max_entry_price,
                stop_pct=c.stop_pct,
                signal=_day(c.signal_date),
                session=self._session_of(t),
            )
            if self._record(t, intent, order, self._entry_approved(t, intent, batch)):
                self.entries.append(order)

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
        return scaled_policy(policy, self.risk.size_factor(context))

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

    def _exit_approved(self, t: int, intent: OrderIntent) -> bool:
        if self.risk is None:
            return True
        context = self.risk.context(
            t,
            equity=self.prev_equity_at_close,
            cash=self.pf.cash,
            holdings=self._risk_holdings(t),
            pending=(),
            entries_today={},
        )
        return self.risk.check(intent, context)

    def _entry_approved(self, t: int, intent: OrderIntent, batch: _Batch) -> bool:
        if self.risk is None:
            return True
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
        sid = intent.strategy_id
        batch.pending.append(PendingEntry(intent.intent_id, intent.symbol, sid, intent.notional))
        batch.per_strategy[sid] = batch.per_strategy.get(sid, 0) + 1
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
            proposals=self.proposals,
        )


def scaled_policy(policy: AllocationPolicy, factor: float) -> AllocationPolicy:
    """The allocation policy sized by the factor risk publishes (shared with paper)."""
    if factor >= 1:
        return policy
    return dataclasses.replace(
        policy, max_weight=policy.max_weight * factor, risk_per_trade=policy.risk_per_trade * factor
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
