"""The morning cycle of paper trading (M10_PLAN §3.1 steps 7-10, ADR-0014).

Before the open of session ``S``:

0. checks, once per session and before any decision (step ``morning.checks``):
   the health inputs (P1's latest stored session against the panel's, and how
   the last evening reconciled) go through ``risk.lockout.on_health``, so stale
   data enters a STALE_DATA lockout that clears itself when data is current;
   then the operator commands from ``control.db`` (``paper.commands``). Every
   risk event is stamped with ``S`` so the replay applies it at the same point.
   A command recorded after the checks waits for the next session: applied
   after decisions were made, it would rewrite the order the replay assumes;
1. for every intent the evening proposed for ``S``, risk decides with the
   morning's state (``risk.approvals.authorize``: the decision and any approval
   are persisted before anything is returned);
2. each approved intent goes through ``execution.submit``: approval consumed,
   SUBMITTING persisted, the paper broker called once, an unknown outcome
   looked up and never resent.

Exits are decided first, then entries in the order the allocator ranked them;
each approved entry counts against the next one's budget, as in the backtest.

An order that cannot be submitted by ``submit_by`` (09:15 IST) is recorded
**MISSED** and never filled: a daily bar cannot say what price was available
later in the day (D5). A crashed run is run again: an intent already decided
keeps its persisted decision (deciding it twice would be refused as a
duplicate), and one already sent is not sent again.

Every run leaves a record (D7, "every cycle completed or its miss recorded"):
``morning.done`` with its counts, or ``morning.blocked`` with the reason it
could not run (the previous evening not completed, commands unreadable).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from growalgo.backtest.portfolio import last_close
from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.execution.lifecycle import IntentStatus
from growalgo.execution.submit import submit
from growalgo.observability.events import ErrorInfo, EventType, Outcome
from growalgo.paper.book import fold
from growalgo.paper.commands import (
    CommandOutcome,
    CommandsUnreadableError,
    apply_commands,
    read_commands,
)
from growalgo.paper.evening import DONE as EVENING_DONE
from growalgo.paper.evening import reconciliation_status
from growalgo.paper.run import OutOfOrderError, PaperBooks, PaperRun
from growalgo.risk.approvals import authorize
from growalgo.risk.lockout import fold as fold_risk
from growalgo.risk.lockout import on_health, peak_equity, view
from growalgo.risk.model import (
    DataStatus,
    Health,
    Holding,
    PendingEntry,
    Reconciliation,
    RiskContext,
)
from growalgo.storage.paper_ledger import IntentRecord
from growalgo.strategies.market import MarketData

IST = ZoneInfo("Asia/Kolkata")
SOURCE = "paper-cycle"
CHECKS = "morning.checks"
DONE = "morning.done"
BLOCKED = "morning.blocked"


@dataclass
class MorningReport:
    session: date
    approved: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    outcomes: dict[str, IntentStatus] = field(default_factory=dict)  # intent_id -> after submit
    missed: list[str] = field(default_factory=list)
    commands: list[CommandOutcome] = field(default_factory=list)
    data_status: DataStatus = DataStatus.UNKNOWN
    reconciliation: Reconciliation = Reconciliation.UNKNOWN


def data_status(panel_latest: date, p1_latest: date | None, prev: date) -> DataStatus:
    """CURRENT when both the panel the evening used and P1's ``market.db`` hold
    the session before this one. P1 unreadable (``None``) is UNKNOWN: risk's
    ``data.current`` rule then rejects, as for STALE (fail closed). P1 holding
    a later session is fine: decisions use only data up to ``prev``."""
    if p1_latest is None:
        return DataStatus.UNKNOWN
    return DataStatus.CURRENT if panel_latest == prev and p1_latest >= prev else DataStatus.STALE


async def run_morning(  # noqa: PLR0913 - the cycle's inputs
    run: PaperRun,
    books: PaperBooks,
    md: MarketData,
    session: date,
    *,
    clock: Callable[[], datetime],
    control_db: Path,
    p1_latest: date | None,
    submit_by: time = time(9, 15),
    lookups: int = 3,
    delay_s: float = 2.0,
) -> MorningReport:
    """Decide and submit the intents for ``session``. ``md`` ends at the previous
    session; ``p1_latest`` is the latest session in P1's ``market.db`` (``None``
    if it could not be read)."""
    ledger = books.ledger
    prev = check_ready(run, books, session, now=clock())
    report = MorningReport(session)
    if DONE in ledger.steps_done(session):
        return report  # complete: a command recorded since waits for the next session
    t = len(md.dates) - 1
    panel_latest: date = md.dates[t].astype("datetime64[D]").item()
    report.data_status = data_status(panel_latest, p1_latest, prev)
    report.reconciliation = reconciliation_status(ledger)
    if CHECKS not in ledger.steps_done(session):
        try:
            commands = read_commands(control_db)
        except CommandsUnreadableError as exc:
            _blocked(books, session, clock(), str(exc))
            raise
        _health(books, session, report, clock())
        report.commands = apply_commands(
            run,
            books,
            commands,
            session=session,
            reconciliation=report.reconciliation,
            now=clock(),
        )
        ledger.mark_step(
            session,
            CHECKS,
            at=clock(),
            detail=f"data {report.data_status.value}, reconciliation"
            f" {report.reconciliation.value}, {len(report.commands)} command(s)",
        )
    proposed = ledger.intents(session=session)
    exits = [r for r in proposed if r.intent.side is Side.SELL]
    entries = [r for r in proposed if r.intent.side is Side.BUY]

    def late() -> bool:
        local = clock().astimezone(IST)
        return local.date() != session or local.time() > submit_by

    for r in exits + entries:
        st = ledger.status(r.intent.intent_id)
        if st is IntentStatus.PROPOSED and not late():
            _decide(run, books, md, r, session, clock(), report)
        elif st is IntentStatus.PROPOSED:
            _miss(books, r, clock(), submit_by, report)
    for r in exits + entries:
        iid = r.intent.intent_id
        if ledger.status(iid) is not IntentStatus.RISK_APPROVED:
            continue
        if late():
            _miss(books, r, clock(), submit_by, report)
            continue
        approval_id = _approval_id(books, iid)
        if approval_id is None:  # unreachable: RISK_APPROVED is set only with an approval
            raise RuntimeError(f"{iid} is approved but has no approval")
        report.outcomes[iid] = await submit(
            ledger,
            books.broker,
            r.intent,
            approval_id=approval_id,
            now=clock(),
            lookups=lookups,
            delay_s=delay_s,
        )
    _done(books, report, clock())
    return report


def check_ready(run: PaperRun, books: PaperBooks, session: date, *, now: datetime) -> date:
    """Refuse (and record) a morning whose previous evening has not completed.
    Returns the previous session. The jobs call it before loading a panel."""
    books.require_verified(session)
    prev = books.calendar.previous_trading_day(session)
    if prev >= run.start and EVENING_DONE not in books.ledger.steps_done(prev):
        _blocked(books, session, now, f"the evening of {prev} has not completed")
        raise OutOfOrderError(f"the evening of {prev} has not completed: nothing to decide")
    return prev


def _health(books: PaperBooks, session: date, report: MorningReport, now: datetime) -> None:
    """Health lockouts from the morning's inputs, stamped for the replay. The
    paper broker is local, so it is always healthy; M12 measures the real one."""
    db = books.db
    events = on_health(
        fold_risk(db.risk_events()),
        data=report.data_status,
        broker=Health.HEALTHY,
        reconciliation=report.reconciliation,
        at=now.astimezone(UTC),
    )
    db.append_risk_events([replace(e, session=session) for e in events])


def _done(books: PaperBooks, rep: MorningReport, now: datetime) -> None:
    sent = sum(1 for s in rep.outcomes.values() if s is IntentStatus.SUBMITTED)
    detail = (
        f"{len(rep.approved)} approved, {len(rep.rejected)} rejected, {sent} sent,"
        f" {len(rep.missed)} missed; data {rep.data_status.value}"
    )
    books.ledger.mark_step(rep.session, DONE, at=now, detail=detail)
    with books.db.transaction():
        books.db.emit(
            EventType.TASK_COMPLETED,
            Outcome.OK,
            f"paper morning of {rep.session} completed: {detail}",
            at=now,
            source=SOURCE,
            payload={"simulated": True, "session": rep.session.isoformat()},
        )


def _blocked(books: PaperBooks, session: date, now: datetime, why: str) -> None:
    """Record a morning that could not run. Its intents are later MISSED or EXPIRED."""
    books.ledger.mark_step(session, BLOCKED, at=now, detail=why[:300])
    with books.db.transaction():
        books.db.emit(
            EventType.TASK_FAILED,
            Outcome.ERROR,
            f"paper morning of {session} did not run: {why}"[:300],
            at=now,
            source=SOURCE,
            error=ErrorInfo(category="PAPER_CYCLE", code="MORNING_BLOCKED", message=why[:1000]),
            payload={"simulated": True, "session": session.isoformat()},
        )


def _miss(books: PaperBooks, r: IntentRecord, now: datetime, by: time, rep: MorningReport) -> None:
    books.ledger.set_status(
        r.intent.intent_id,
        IntentStatus.MISSED,
        at=now,
        detail=f"not submitted by {by:%H:%M} IST on {r.intent.session}; no fill is assumed (D5)",
    )
    rep.missed.append(r.intent.intent_id)


def _approval_id(books: PaperBooks, intent_id: str) -> str | None:
    rows = books.db.read("SELECT approval_id FROM risk_approvals WHERE intent_id = ?", (intent_id,))
    return None if not rows else str(rows[0][0])


def _existing_verdict(books: PaperBooks, intent_id: str) -> bool | None:
    rows = books.db.read(
        "SELECT verdict FROM risk_decisions WHERE intent_id = ? ORDER BY decided_at DESC LIMIT 1",
        (intent_id,),
    )
    return None if not rows else rows[0][0] == "APPROVED"


def _decide(  # noqa: PLR0913, PLR0917 - one decision's context
    run: PaperRun,
    books: PaperBooks,
    md: MarketData,
    r: IntentRecord,
    session: date,
    now: datetime,
    rep: MorningReport,
) -> None:
    ledger, i = books.ledger, r.intent
    approved = _existing_verdict(books, i.intent_id)  # decided by a run that then stopped
    if approved is None:
        auth = authorize(
            books.db,
            i,
            context=_context(run, books, md, i.side is Side.BUY, session, now, rep),
            limits=run.limits,
            config_hash=run.risk_hash,
            calendar=books.calendar,
        )
        approved = auth.decision.approved
        detail = "" if approved else ", ".join(e.rule_id for e in auth.decision.failed)
    else:
        detail = "decision recorded by an earlier run"
    status = IntentStatus.RISK_APPROVED if approved else IntentStatus.RISK_REJECTED
    ledger.set_status(i.intent_id, status, at=now, detail=detail)
    (rep.approved if approved else rep.rejected).append(i.intent_id)


def _context(  # noqa: PLR0913, PLR0917
    run: PaperRun,
    books: PaperBooks,
    md: MarketData,
    entry: bool,
    session: date,
    now: datetime,
    rep: MorningReport,
) -> RiskContext:
    """The morning's state, built the way the backtest's risk bridge builds it."""
    ledger, db = books.ledger, books.db
    pf = fold(run.capital, run.costs, ledger.fills(), ledger.rescales())
    snaps = ledger.snapshots()
    equity = snaps[-1].equity if snaps else run.capital
    state = fold_risk(db.risk_events())
    t = len(md.dates) - 1
    latest: date = md.dates[t].astype("datetime64[D]").item()
    flags = md.ca_review[t]
    if md.surveillance is not None:
        flags = flags | md.surveillance[t]
    pending: list[PendingEntry] = []
    if entry:  # entries approved earlier this morning use budget (the engine's batch)
        for x in ledger.intents(session=session):
            seen = {s for s, _ in ledger.history(x.intent.intent_id)}
            if x.intent.side is Side.BUY and IntentStatus.RISK_APPROVED in seen:
                pending.append(
                    PendingEntry(
                        x.intent.intent_id, x.intent.symbol, x.intent.strategy_id, x.intent.notional
                    )
                )
    return RiskContext(
        mode=TradingMode.PAPER,
        now=now.astimezone(UTC),
        equity=equity,
        cash=pf.cash,
        peak_equity=peak_equity(state, equity),
        lockout=view(state, run.limits, equity),
        holdings=tuple(
            Holding(
                sym, p.identity.strategy_id, math.floor(p.shares + 1e-9), last_close(md, sym, t)
            )
            for sym, p in pf.positions.items()
        ),
        pending_entries=tuple(pending),
        entries_today=db.entries_approved(session) if entry else {},
        intents_approved=db.approved_intent_ids(),
        latest_session=latest,
        data_status=rep.data_status,
        restricted=frozenset(str(s) for s in md.symbols[np.flatnonzero(flags)]),
        broker=Health.HEALTHY,
        reconciliation=rep.reconciliation,
    )
