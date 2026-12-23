"""Operator commands for the paper engine (M10_PLAN §3.1 step 7, §6).

The Control Center (P3) records commands in ``control.db`` and never acts on
them itself. The morning run reads the ones addressed to the trading engine
(those with no ``target``; P1's service commands carry one) and applies each
**once**, before any risk decision of the session:

- ``LOCKOUT_NEW_ENTRIES``: an OPERATOR lockout (REDUCE_ONLY: exits still allowed);
- ``RESUME``: clears what the operator may clear (``risk.lockout.on_operator_resume``);
  a RECONCILIATION halt only once the last evening reconciled clean, a hard
  drawdown halt with its peak reset; automatic causes are refused with the reason;
- ``CANCEL_PENDING_ENTRIES``: this session's entries not yet sent become
  CANCELLED. Exits are kept (they reduce risk), and orders already sent are
  not touched: a paper order sent before an open is treated as filled at that
  open, and cancelling it afterwards would invent a different past;
- ``SET_MODE_PAPER``: nothing to change; this file holds PAPER records only.

Every risk event a command causes is stamped with the session it precedes, so
the replay check applies it at the same point (``backtest.risk_bridge``).
The outcome, APPLIED or REFUSED, is written in ``trading.db`` together with
those events, in one transaction, with an OPERATOR_COMMAND event on the
operator's trace.

Commands are applied in the morning only. Applied in the evening, a lockout
would change that evening's sizing, which the replay applies after sizing:
paper and the engine would then disagree about what was proposed.

Reading is fail closed: if ``control.db`` exists but cannot be read, the
morning does not run (``CommandsUnreadableError``), because a kill switch that
might have been pressed cannot be ignored. A missing file means the Control
Center never ran, so no command can exist.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from growalgo.domain.trading import Side
from growalgo.execution.lifecycle import IntentStatus
from growalgo.paper.run import PaperBooks, PaperRun
from growalgo.risk.lockout import RiskEvent, fold, on_operator_lockout, on_operator_resume
from growalgo.risk.model import Reconciliation
from growalgo.storage.eventlog import open_reader

SOURCE = "paper-cycle"
LOCKOUT = "LOCKOUT_NEW_ENTRIES"
RESUME = "RESUME"
CANCEL = "CANCEL_PENDING_ENTRIES"
MODE_PAPER = "SET_MODE_PAPER"
P2_COMMANDS = frozenset({LOCKOUT, RESUME, CANCEL, MODE_PAPER})


class CommandsUnreadableError(RuntimeError):
    """``control.db`` exists but its commands cannot be read: the morning stops."""


@dataclass(frozen=True, slots=True)
class OperatorCommand:
    command_id: str
    command: str
    reason: str
    created_at: datetime
    trace_id: str | None


@dataclass(frozen=True, slots=True)
class CommandOutcome:
    command_id: str
    command: str
    applied: bool
    detail: str


def read_commands(control_db: Path) -> list[OperatorCommand]:
    """Every command addressed to the trading engine, oldest first. Read-only."""
    if not control_db.exists():
        return []
    try:
        conn = open_reader(control_db)
        try:
            rows = conn.execute(
                "SELECT c.command_id, c.created_at, c.command, c.reason, e.envelope"
                " FROM commands c JOIN events e ON e.event_id = c.command_id"
                " WHERE c.target IS NULL ORDER BY c.created_at, c.command_id"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise CommandsUnreadableError(
            f"cannot read operator commands from {control_db}: {exc}; the morning does not run"
        ) from exc
    return [
        OperatorCommand(
            r["command_id"],
            r["command"],
            r["reason"],
            datetime.fromisoformat(r["created_at"]),
            json.loads(r["envelope"]).get("trace_id"),
        )
        for r in rows
    ]


def apply_commands(  # noqa: PLR0913 - the morning's context
    run: PaperRun,
    books: PaperBooks,
    commands: Sequence[OperatorCommand],
    *,
    session: date,
    reconciliation: Reconciliation,
    now: datetime,
) -> list[CommandOutcome]:
    """Apply every command not yet applied, oldest first."""
    out = []
    for c in commands:
        if books.db.command_applied(c.command_id):
            continue
        applied, detail, events = _apply(run, books, c, session, reconciliation, now)
        stamped = [dataclasses.replace(e, session=session) for e in events]
        books.db.record_command(
            command_id=c.command_id,
            command=c.command,
            session=session,
            applied=applied,
            detail=detail,
            events=stamped,
            at=now,
            trace_id=c.trace_id,
            source=SOURCE,
        )
        out.append(CommandOutcome(c.command_id, c.command, applied, detail))
    return out


def _apply(  # noqa: PLR0913, PLR0917 - one command's context
    run: PaperRun,
    books: PaperBooks,
    c: OperatorCommand,
    session: date,
    reconciliation: Reconciliation,
    now: datetime,
) -> tuple[bool, str, list[RiskEvent]]:
    state = fold(books.db.risk_events())
    reason = f"{c.reason} (operator command {c.command_id})"
    if c.command == LOCKOUT:
        events = on_operator_lockout(state, at=now, reason=reason)
        return True, ("entries locked out" if events else "already locked out"), events
    if c.command == RESUME:
        snaps = books.ledger.snapshots()
        res = on_operator_resume(
            state,
            at=now,
            reason=reason,
            equity=snaps[-1].equity if snaps else run.capital,
            reconciliation=reconciliation,
            limits=run.limits,
        )
        cleared = sorted(str(e.cause) for e in res.events if e.cause is not None)
        parts = [f"cleared {', '.join(cleared)}"] if cleared else []
        parts += [f"not cleared: {r}" for r in res.refused]
        if not state.active:
            parts.append("no lockout was active")
        return bool(cleared), "; ".join(parts), res.events
    if c.command == CANCEL:
        n = _cancel_entries(books, session, c.command_id, reason, now)
        return True, f"{n} entr{'y' if n == 1 else 'ies'} for {session} cancelled", []
    if c.command == MODE_PAPER:
        return True, "already PAPER: this trading.db holds paper records only", []
    return False, f"{c.command} is not a trading engine command", []


def _cancel_entries(
    books: PaperBooks, session: date, command_id: str, reason: str, now: datetime
) -> int:
    """Cancel the session's unsent entries. Counts those this command cancelled
    in a run that stopped before recording it, so a rerun reports the truth."""
    ledger, n = books.ledger, 0
    for r in ledger.intents(session=session):
        iid = r.intent.intent_id
        if r.intent.side is not Side.BUY:
            continue
        st = ledger.status(iid)
        if st in (IntentStatus.PROPOSED, IntentStatus.RISK_APPROVED):
            ledger.set_status(iid, IntentStatus.CANCELLED, at=now, detail=reason[:300])
            n += 1
        elif st is IntentStatus.CANCELLED and command_id in ledger.history(iid)[-1][1]:
            n += 1
    return n
