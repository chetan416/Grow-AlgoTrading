"""The evening cycle of paper trading (M10_PLAN §3.1 steps 1-6, ADR-0014).

Runs once P1 has ingested session ``S``'s bhavcopy, on a panel that ends at
``S``. The steps follow the backtest engine's order for one row:

1. ``rescales``: corporate actions on positions held at S's open, as share
   ratios measured on today's panel (``book.split_ratio``);
2. ``expire``: intents for S that were never submitted become EXPIRED;
3. ``fills``: orders submitted for S are settled from S's bar with the
   backtest's fill rules, exits first; the paper broker closes each DAY order;
4. ``snapshot``: the portfolio (a fold of the records) marked at S's close;
5. ``risk``: the close's mark, daily-loss and drawdown checks, and the next
   session's start (the lockout log in ``trading.db``);
6. ``propose``: exits (decided earlier and still held, or new) and sized
   entries for the next session, recorded PROPOSED. Risk decides them the next
   morning, with the morning's state;
7. ``reconcile``: the fold against the snapshot and against the paper broker;
8. ``replay``: the M8 engine over the paper period must reproduce paper.

**Every step is idempotent.** It reads what is already recorded before writing,
and its result is fully determined by the records and the panel, so a run that
crashed is simply run again (M10_PLAN §6). A completed step is marked in
``cycle_steps`` and skipped by later runs.

A difference found by 7 or 8 enters a RECONCILIATION lockout, stamped for the
next session: no entry and no exit is approved until the owner has looked and
resumed (M9 D3).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from growalgo.backtest.engine import scaled_policy
from growalgo.backtest.fills import FillStatus, SimFill, fill_order
from growalgo.backtest.portfolio import SimPortfolio, last_close
from growalgo.backtest.risk_bridge import entry_intent, exit_intent
from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Segment, Side
from growalgo.execution.lifecycle import IntentStatus
from growalgo.observability.events import ErrorInfo, EventType, Outcome
from growalgo.paper.book import fold, sim_order, split_ratio
from growalgo.paper.replay import ReplayReport
from growalgo.paper.replay import replay as replay_check
from growalgo.paper.run import DataMissingError, OutOfOrderError, PaperBooks, PaperRun
from growalgo.portfolio.allocation import Book, Holding, allocate
from growalgo.risk.gateway import size_factor
from growalgo.risk.lockout import (
    Cause,
    EventKind,
    RiskEvent,
    on_close,
    on_session_start,
    peak_equity,
    view,
)
from growalgo.risk.lockout import fold as fold_risk
from growalgo.risk.model import Reconciliation, RiskContext
from growalgo.storage.paper_ledger import (
    RECONCILER,
    FillRecord,
    IntentRecord,
    PaperLedger,
    RescaleRecord,
    Snapshot,
)
from growalgo.strategies.base import OpenPosition, Strategy
from growalgo.strategies.market import MarketData

STEPS = ("rescales", "expire", "fills", "snapshot", "risk", "propose", "reconcile", "replay")
DONE = "evening.done"
MATCHED = "matched"  # how the reconcile and replay steps' details start when clean
SOURCE = "paper-cycle"

_FILL_STATUS = {
    FillStatus.FILLED: IntentStatus.FILLED,
    FillStatus.PARTIAL: IntentStatus.PARTIAL,
}


def step_name(step: str) -> str:
    return f"evening.{step}"


@dataclass
class EveningReport:
    session: date
    next_session: date
    ran: list[str] = field(default_factory=list)  # steps run now (others were done before)
    rescales: int = 0
    expired: int = 0
    fills: int = 0
    proposed: int = 0
    unresolved: list[str] = field(default_factory=list)  # intents left SUBMITTING / UNKNOWN
    reconciliation: list[str] = field(default_factory=list)  # differences; empty = matched
    replay: ReplayReport | None = None

    @property
    def clean(self) -> bool:
        return not self.reconciliation and (self.replay is None or self.replay.matched)


async def run_evening(  # noqa: PLR0913 - the cycle's inputs, keyword-only after the panel
    run: PaperRun,
    books: PaperBooks,
    md: MarketData,
    strategies: Sequence[Strategy],
    session: date,
    *,
    now: datetime,
) -> EveningReport:
    """Run (or finish) the evening of ``session``. ``md`` must end at ``session``."""
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    ledger, cal = books.ledger, books.calendar
    if session < run.start:
        raise ValueError(f"{session} is before the paper start {run.start}")
    books.require_verified(session)
    if not cal.is_trading_day(session):
        raise ValueError(f"{session} is not an NSE trading day")
    nxt = cal.next_trading_day(session)
    books.require_verified(nxt)
    ledger.open_account(capital_inr=run.capital, start=run.start, at=now)
    report = EveningReport(session, nxt)
    done = ledger.steps_done(session)
    if DONE in done:
        return report  # already complete: nothing to do
    if session > run.start:
        prev = cal.previous_trading_day(session)
        if prev >= run.start and DONE not in ledger.steps_done(prev):
            raise OutOfOrderError(f"the evening of {prev} has not completed; run it first")
    t = _row_of(md, session)
    cycle = _Cycle(run, books, md, strategies, session, nxt, t, now, report)
    for step in STEPS:
        name = step_name(step)
        if name in done:
            continue
        detail = await getattr(cycle, step)()
        ledger.mark_step(session, name, at=now, detail=detail)
        report.ran.append(name)
    ledger.mark_step(session, DONE, at=now)
    report.ran.append(DONE)
    with books.db.transaction():
        books.db.emit(
            EventType.TASK_COMPLETED,
            Outcome.OK if report.clean else Outcome.REJECTED,
            f"paper evening of {session} completed"
            + ("" if report.clean else "; differences found, RECONCILIATION lockout entered"),
            at=now,
            source=SOURCE,
            payload={"simulated": True, "session": session.isoformat(), "steps": report.ran},
        )
    return report


def reconciliation_status(ledger: PaperLedger) -> Reconciliation:
    """How the last completed evening reconciled: MATCHED only if both its
    self-reconciliation and its replay check were clean. Before any evening
    there is nothing to disagree about."""
    last = ledger.last_session_with(DONE)
    if last is None:
        return Reconciliation.MATCHED
    steps = ledger.step_details(last)
    clean = all(steps.get(step_name(s), "").startswith(MATCHED) for s in ("reconcile", "replay"))
    return Reconciliation.MATCHED if clean else Reconciliation.MISMATCH


def _row_of(md: MarketData, session: date) -> int:
    try:
        t = md.date_index(str(session))
    except KeyError as exc:
        raise DataMissingError(
            f"no market data for {session} yet: the evening waits for its bhavcopy (D6)"
        ) from exc
    if t != len(md.dates) - 1:
        raise ValueError("the panel must end at the session being run (no later rows)")
    return t


def _held(
    ledger: PaperLedger, run: PaperRun, *, fills_before: date, rescales_to: date
) -> SimPortfolio:
    """The fold of fills before ``fills_before`` and rescales up to ``rescales_to``."""
    return fold(
        run.capital,
        run.costs,
        [(f, r) for f, r in ledger.fills() if f.session < fills_before],
        [x for x in ledger.rescales() if x.session <= rescales_to],
    )


def _factor(md: MarketData, symbol: str, t: int) -> float:
    j = md.symbol_index(symbol)
    raw, adj = float(md.close[t, j]), float(md.adj_close[t, j])
    return adj / raw if raw > 0 else math.nan


def _day(d: object) -> date:
    out: date = d.astype("datetime64[D]").item()  # type: ignore[attr-defined]
    return out


class _Cycle:
    def __init__(  # noqa: PLR0913, PLR0917 - one evening's context
        self,
        run: PaperRun,
        books: PaperBooks,
        md: MarketData,
        strategies: Sequence[Strategy],
        session: date,
        nxt: date,
        t: int,
        now: datetime,
        report: EveningReport,
    ) -> None:
        self.run, self.books, self.ledger = run, books, books.ledger
        self.md, self.session, self.nxt, self.t, self.now = md, session, nxt, t, now
        self.by_id = {s.strategy_id: s for s in strategies}
        self.strategies = strategies
        self.report = report
        self._declined: list[tuple[str, str, str, str]] = []  # by the allocator
        self._pending_exits: frozenset[str] = frozenset()
        for s in strategies:
            if s.md is not md:
                raise ValueError(f"{s.strategy_id} was built on a different panel")
        if set(self.by_id) != set(run.policy.priority):
            raise ValueError("the allocation policy must list exactly the strategies being run")

    # --- 1. corporate actions -------------------------------------------------------

    async def rescales(self) -> str:
        s, t = self.session, self.t
        held = _held(self.ledger, self.run, fills_before=s, rescales_to=s)
        have = {x.symbol for x in self.ledger.rescales() if x.session == s}
        new = []
        for sym in held.positions:
            if sym in have:
                continue  # recorded by a run that stopped before marking the step
            ratio = split_ratio(self.md, sym, t)
            if ratio is not None:
                new.append(RescaleRecord(sym, s, _factor(self.md, sym, t), ratio))
        self.ledger.record_rescales(new, at=self.now)
        self.report.rescales = len(new)
        return ", ".join(f"{x.symbol} x{x.ratio:g}" for x in new) or "none"

    # --- 2. intents never submitted -------------------------------------------------

    async def expire(self) -> str:
        n = 0
        for r in self.ledger.intents(session=self.session):
            if self.ledger.status(r.intent.intent_id) in (
                IntentStatus.PROPOSED,
                IntentStatus.RISK_APPROVED,
            ):
                self.ledger.set_status(
                    r.intent.intent_id,
                    IntentStatus.EXPIRED,
                    at=self.now,
                    detail=f"no order was submitted for {self.session}",
                )
                n += 1
        self.report.expired = n
        return f"{n} expired"

    # --- 3. fills from the session's bar --------------------------------------------

    async def fills(self) -> str:
        s, ledger = self.session, self.ledger
        pf = _held(ledger, self.run, fills_before=s, rescales_to=s)
        before = [x for x in ledger.snapshots() if x.session < s]
        prev_equity = before[-1].equity if before else self.run.capital
        cap = self.run.policy.max_weight * prev_equity  # the engine's weight cap at the open
        submitted = [
            r
            for r in ledger.intents(session=s)
            if ledger.status(r.intent.intent_id) is IntentStatus.SUBMITTED
        ]
        submitted.sort(key=lambda r: r.intent.side is Side.BUY)  # exits first (stable)
        for r in submitted:
            await self._settle(r, pf, cap)
        for r in ledger.intents():
            st = ledger.status(r.intent.intent_id)
            if r.intent.session <= s and st in (
                IntentStatus.SUBMITTING,
                IntentStatus.UNKNOWN_PENDING_RECON,
            ):
                self.report.unresolved.append(f"{r.intent.intent_id} {r.intent.symbol} {st}")
        self.report.fills = len(submitted)
        return f"{len(submitted)} settled; {len(self.report.unresolved)} unresolved"

    async def _settle(self, r: IntentRecord, pf: SimPortfolio, cap: float) -> None:
        i, t = r.intent, self.t
        order = sim_order(r)
        if i.side is Side.SELL:
            # Quantity fixed at the close; a split since then leaves extra shares held.
            held = (
                math.floor(pf.positions[i.symbol].shares + 1e-9) if i.symbol in pf.positions else 0
            )
            order = dataclasses.replace(order, quantity=max(1, min(order.quantity, held)))
            f: SimFill = fill_order(self.md, order, t, self.run.fill_rules)
        else:
            f = fill_order(self.md, order, t, self.run.fill_rules, max_notional=cap)
        costs = pf.costs_for(f) if f.quantity else 0.0
        factor = _factor(self.md, i.symbol, t) if f.quantity else None
        pf.book(f, costs, math.nan if factor is None else factor)
        snap = await self.books.broker.get_order(i.intent_id, Segment.CASH)
        if not snap.state.is_terminal:
            self.books.broker.settle(
                i.intent_id,
                session=self.session,
                filled=f.quantity,
                price=f.price,
                costs=costs,
                remark=f"SIMULATED {f.status.value}",
            )
        self.ledger.record_fill(
            FillRecord(
                i.intent_id,
                self.session,
                f.status.value,
                f.quantity,
                f.price,
                f.raw_open,
                f.slippage_bps,
                costs,
                factor,
            ),
            _FILL_STATUS.get(f.status, IntentStatus.NOT_FILLED),
            at=self.now,
        )

    # --- 4. the close -----------------------------------------------------------------

    def _portfolio(self) -> SimPortfolio:
        return fold(self.run.capital, self.run.costs, self.ledger.fills(), self.ledger.rescales())

    def _snapshot(self) -> Snapshot:
        found = [x for x in self.ledger.snapshots() if x.session == self.session]
        if not found:
            raise RuntimeError(f"no snapshot for {self.session}")
        return found[0]

    async def snapshot(self) -> str:
        if any(x.session == self.session for x in self.ledger.snapshots()):
            return "recorded before"
        pf, md, t = self._portfolio(), self.md, self.t
        equity = pf.equity(md, t)
        snap = Snapshot(
            self.session,
            equity,
            pf.cash,
            equity - pf.cash,
            pf.costs_paid,
            pf.strategy_pnl(md, t),
            {sym: p.shares for sym, p in pf.positions.items()},
        )
        self.ledger.record_snapshot(snap, at=self.now)
        return f"equity {equity:,.2f}, cash {pf.cash:,.2f}, {len(pf.positions)} positions"

    # --- 5. risk at the close ---------------------------------------------------------

    async def risk(self) -> str:
        db, lim = self.books.db, self.run.limits
        events = db.risk_events()
        state = fold_risk(events)
        last = state.last_mark
        if last is not None and last.session is not None and last.session >= self.session:
            return "marked before"
        equity = self._snapshot().equity
        closing = on_close(
            state,
            session=self.session,
            next_session=self.nxt,
            equity=equity,
            at=self.now,
            limits=lim,
        )
        after = fold_risk([*events, *closing])
        starting = on_session_start(after, session=self.nxt, at=self.now, limits=lim)
        db.append_risk_events([*closing, *starting])  # one transaction
        changes = [e for e in (*closing, *starting) if e.kind is not EventKind.MARK]
        return "; ".join(f"{e.kind.value} {e.cause}" for e in changes) or "no lockout change"

    # --- 6. orders for the next session -----------------------------------------------

    async def propose(self) -> str:
        pf = self._portfolio()
        records = self._exits(pf) + self._entries(pf)  # exits first: they free slots
        added = self.ledger.propose(records, at=self.now)
        self.ledger.record_declined(self.session, self.nxt, self._declined, at=self.now)
        self.report.proposed = len(records)
        sells = sum(r.intent.side is Side.SELL for r in records)
        return f"{sells} exits, {len(records) - sells} entries for {self.nxt} ({len(added)} new)"

    def _exits(self, pf: SimPortfolio) -> list[IntentRecord]:
        md, t, s = self.md, self.t, self.session
        sells = [
            r
            for r in self.ledger.intents()
            if r.intent.side is Side.SELL and r.intent.signal_date < s
        ]
        carried: list[tuple[date, int, str, tuple[str, ...]]] = []
        new: list[tuple[str, tuple[str, ...]]] = []
        for k, (sym, pos) in enumerate(pf.positions.items()):
            entry = _day(pos.entry_date)
            prior = [r for r in sells if r.intent.symbol == sym and r.intent.signal_date >= entry]
            if prior:  # decided earlier: stands until the shares are sold
                carried.append((prior[0].intent.signal_date, k, sym, prior[-1].exit_reasons))
                continue
            strategy = self.by_id[pos.identity.strategy_id]
            check = strategy.check_exit(
                OpenPosition(pos.identity.strategy_id, sym, pos.signal_date, pos.entry_date), t
            )
            if check.exit is not None:
                new.append((sym, tuple(x.value for x in check.exit.reasons)))
        ordered = [(sym, why) for _, _, sym, why in sorted(carried)] + new
        out = []
        for sym, why in ordered:
            pos = pf.positions[sym]
            ident = pos.identity
            intent = exit_intent(
                strategy_id=ident.strategy_id,
                version=ident.version,
                config_hash=ident.config_hash,
                symbol=sym,
                shares=pos.shares,
                reference_price=last_close(md, sym, t),
                signal=s,
                session=self.nxt,
            )
            out.append(
                IntentRecord(intent, self.by_id[ident.strategy_id].slippage_bps_per_side, why)
            )
        self._pending_exits = frozenset(sym for sym, _ in ordered)
        return out

    def _entries(self, pf: SimPortfolio) -> list[IntentRecord]:
        md, t = self.md, self.t
        candidates = [c for st in self.strategies for c in st.entries(t)]
        if not candidates:
            return []
        book = Book(
            cash=pf.cash,
            holdings=tuple(
                Holding(sym, p.identity.strategy_id, math.floor(p.shares), last_close(md, sym, t))
                for sym, p in pf.positions.items()
            ),
            pending_exits=self._pending_exits,
        )
        equity = self._snapshot().equity
        state = fold_risk(self.books.db.risk_events())
        context = RiskContext(
            mode=TradingMode.PAPER,
            now=self.now,
            equity=equity,
            cash=pf.cash,
            peak_equity=peak_equity(state, equity),
            lockout=view(state, self.run.limits, equity),
        )
        policy = scaled_policy(self.run.policy, size_factor(context, self.run.limits))
        out = []
        for d in allocate(candidates, book, policy):
            if not d.accepted:
                c = d.candidate
                self._declined.append(
                    (c.identity.strategy_id, c.symbol, d.decision.value, d.detail[:300])
                )
                continue
            c, ident = d.candidate, d.candidate.identity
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
                session=self.nxt,
            )
            out.append(IntentRecord(intent, self.by_id[ident.strategy_id].slippage_bps_per_side))
        return out

    # --- 7. self-reconciliation -------------------------------------------------------

    async def reconcile(self) -> str:
        pf, snap, md, t = self._portfolio(), self._snapshot(), self.md, self.t
        diffs = []
        if abs(pf.cash - snap.cash) > 0.01 or abs(pf.equity(md, t) - snap.equity) > 0.01:
            diffs.append(f"fold cash/equity {pf.cash:,.2f}/{pf.equity(md, t):,.2f}"
                         f" vs snapshot {snap.cash:,.2f}/{snap.equity:,.2f}")  # fmt: skip
        shares = {sym: round(p.shares, 6) for sym, p in pf.positions.items()}
        if shares != {k: round(v, 6) for k, v in snap.positions.items()}:
            diffs.append(f"fold positions {shares} vs snapshot {snap.positions}")
        funds = await self.books.broker.get_funds()
        if abs(float(funds.available_cash) - pf.cash) > 0.01:
            diffs.append(f"broker cash {float(funds.available_cash):,.2f} vs fold {pf.cash:,.2f}")
        held = {h.trading_symbol: h.quantity for h in await self.books.broker.get_holdings()}
        mine = {sym: math.floor(p.shares + 1e-9) for sym, p in pf.positions.items()}
        if held != mine:
            diffs.append(f"broker holdings {held} vs fold {mine}")
        self.report.reconciliation = diffs
        db = self.books.db
        with db.transaction():
            if diffs:
                db.emit(
                    EventType.POSITION_MISMATCH,
                    Outcome.ERROR,
                    f"SIMULATED paper portfolio disagrees on {self.session}: {diffs[0]}"[:300],
                    at=self.now,
                    source=RECONCILER,
                    error=ErrorInfo(category="RECONCILIATION", message="; ".join(diffs)[:1000]),
                )
            else:
                db.emit(
                    EventType.ORDER_RECONCILED,
                    Outcome.OK,
                    f"paper ledger, snapshot and paper broker agree at the close of {self.session}",
                    at=self.now,
                    source=RECONCILER,
                    payload={"simulated": True},
                )
        if diffs:
            self._halt("paper ledger and paper broker disagree: " + diffs[0])
        return MATCHED if not diffs else "; ".join(diffs)[:300]

    # --- 8. the replay check ----------------------------------------------------------

    async def replay(self) -> str:
        rep = replay_check(
            self.run,
            self.ledger,
            self.md,
            self.strategies,
            session=self.session,
            next_session=self.nxt,
        )
        self.report.replay = rep
        db = self.books.db
        with db.transaction():
            db.emit(
                EventType.ORDER_RECONCILED if rep.matched else EventType.POSITION_MISMATCH,
                Outcome.OK if rep.matched else Outcome.ERROR,
                rep.summary()[:300],
                at=self.now,
                source=RECONCILER,
                payload={"simulated": True, "differences": [d.what for d in rep.differences][:50]},
                error=None
                if rep.matched
                else ErrorInfo(
                    category="RECONCILIATION",
                    message="; ".join(f"{d.session}: {d.what}" for d in rep.unexplained)[:1000],
                ),
            )
        if not rep.matched:
            first = rep.unexplained[0]
            self._halt(f"replay differs from paper ({first.session}: {first.what})")
        return f"{MATCHED if rep.matched else 'differences'}: {rep.summary()}"

    def _halt(self, detail: str) -> None:
        """Enter a RECONCILIATION lockout before the next session's decisions."""
        db = self.books.db
        if Cause.RECONCILIATION in fold_risk(db.risk_events()).active:
            return
        db.append_risk_events(
            [
                RiskEvent(
                    EventKind.ENTER,
                    self.now.astimezone(UTC),
                    Cause.RECONCILIATION,
                    session=self.nxt,
                    detail=detail[:280],
                )
            ]
        )
