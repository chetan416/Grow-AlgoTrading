"""``trading.db``: the trading engine's database, risk tables first (M9_PLAN D8).

P2 is its only writer (ADR-0002). The order tables follow in M10.

**One file, one mode.** The mode is written into ``meta`` when the file is
created and checked on every open: a PAPER store refuses to open as LIVE and
the reverse, so paper and live records can never share a file (CLAUDE.md §11).
The caller keeps them in different paths (for example
``data/paper/trading.db`` and ``data/live/trading.db``).

Tables, all append-only (UPDATE and DELETE refused by triggers):

- ``risk_decisions``: every decision, approved or rejected, with its full rule
  evidence and the risk config hash;
- ``risk_approvals``: one per approved decision, **UNIQUE per intent**, so one
  signal can never hold two approvals;
- ``approval_consumptions``: PRIMARY KEY on the approval, so an approval is used
  at most once even if two callers race;
- ``approval_refusals``: every refused consumption and why (audit);
- ``risk_events``: the lockout log (``risk.lockout``);
- ``events``: event envelopes for the Control Center (``RISK_APPROVED``,
  ``RISK_REJECTED``, ``LOCKOUT_ENTERED``, ``LOCKOUT_CLEARED``).

Paper records (M10), written through :class:`growalgo.storage.paper_ledger.PaperLedger`:
``paper_account``, ``order_intents``, ``intent_status``, ``paper_fills``,
``position_rescales``, ``session_snapshots``, ``cycle_steps``,
``applied_commands`` (each operator command from ``control.db`` handled once,
with its outcome; step 5), ``declined_candidates`` (entries the allocator
turned down, with its reason; M11) and ``job_run_events`` (a START and an END
row per paper job run, so a job that died shows a START without an END; M11);
and the paper
broker's own order book (``paper_broker_orders``, ``paper_broker_states``),
kept apart from the engine's records so reconciliation compares two sources.
Also append-only.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from growalgo.domain.modes import TradingMode
from growalgo.observability.events import (
    EntityRefs,
    ErrorInfo,
    EventType,
    Outcome,
    make_event,
)
from growalgo.observability.ids import new_id
from growalgo.risk.approvals import (
    ApprovalRefusedError,
    RiskApproval,
    approval_for,
    problems,
)
from growalgo.risk.lockout import Cause, EventKind, RiskEvent
from growalgo.risk.model import OrderIntent, RiskDecision
from growalgo.storage.eventlog import EVENTS_DDL, insert_event, next_sequence, open_writer

SCHEMA_VERSION = "4"  # 2: paper tables (M10); 3: applied_commands; 4: declined, job runs (M11)
SOURCE = "risk-manager"

_APPEND_ONLY = (
    "risk_decisions",
    "risk_approvals",
    "approval_consumptions",
    "approval_refusals",
    "risk_events",
    "paper_account",
    "order_intents",
    "intent_status",
    "paper_fills",
    "position_rescales",
    "session_snapshots",
    "cycle_steps",
    "paper_broker_orders",
    "paper_broker_states",
    "applied_commands",
    "declined_candidates",
    "job_run_events",
)

DDL = (
    EVENTS_DDL
    + """
CREATE TABLE IF NOT EXISTS risk_decisions (
    decision_id  TEXT PRIMARY KEY,
    decided_at   TEXT NOT NULL,
    intent_id    TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    mode         TEXT NOT NULL,
    verdict      TEXT NOT NULL CHECK (verdict IN ('APPROVED', 'REJECTED')),
    strategy_id  TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL,
    session      TEXT NOT NULL,
    config_hash  TEXT NOT NULL,
    intent       TEXT NOT NULL,
    evaluations  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS risk_decisions_session ON risk_decisions (session, verdict);
CREATE TABLE IF NOT EXISTS risk_approvals (
    approval_id  TEXT PRIMARY KEY,
    decision_id  TEXT NOT NULL UNIQUE REFERENCES risk_decisions (decision_id),
    intent_id    TEXT NOT NULL UNIQUE,
    content_hash TEXT NOT NULL,
    mode         TEXT NOT NULL,
    config_hash  TEXT NOT NULL,
    issued_at    TEXT NOT NULL,
    expires_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approval_consumptions (
    approval_id TEXT PRIMARY KEY REFERENCES risk_approvals (approval_id),
    consumed_at TEXT NOT NULL,
    consumer    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approval_refusals (
    refusal_id  INTEGER PRIMARY KEY,
    approval_id TEXT NOT NULL,
    refused_at  TEXT NOT NULL,
    consumer    TEXT NOT NULL,
    reasons     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_events (
    seq     INTEGER PRIMARY KEY,
    at      TEXT NOT NULL,
    kind    TEXT NOT NULL,
    cause   TEXT,
    session TEXT,
    value   REAL,
    actor   TEXT NOT NULL,
    detail  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_account (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_intents (
    intent_id        TEXT PRIMARY KEY,
    session          TEXT NOT NULL,
    signal_date      TEXT NOT NULL,
    strategy_id      TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    config_hash      TEXT NOT NULL,
    symbol           TEXT NOT NULL,
    side             TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    reference_price  REAL NOT NULL,
    limit_price      REAL,
    stop_pct         REAL,
    exit_rule        TEXT,
    slippage_bps     REAL NOT NULL,
    exit_reasons     TEXT NOT NULL,
    proposed_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS order_intents_session ON order_intents (session);
CREATE TABLE IF NOT EXISTS intent_status (
    seq       INTEGER PRIMARY KEY,
    intent_id TEXT NOT NULL REFERENCES order_intents (intent_id),
    status    TEXT NOT NULL,
    at        TEXT NOT NULL,
    detail    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS intent_status_intent ON intent_status (intent_id, seq);
CREATE TABLE IF NOT EXISTS paper_fills (
    fill_id      INTEGER PRIMARY KEY,
    intent_id    TEXT NOT NULL REFERENCES order_intents (intent_id),
    session      TEXT NOT NULL,
    status       TEXT NOT NULL,
    quantity     INTEGER NOT NULL CHECK (quantity >= 0),
    price        REAL NOT NULL,
    raw_open     REAL NOT NULL,
    slippage_bps REAL NOT NULL,
    costs        REAL NOT NULL CHECK (costs >= 0),
    factor       REAL,
    simulated    INTEGER NOT NULL CHECK (simulated = 1),
    recorded_at  TEXT NOT NULL,
    UNIQUE (intent_id, session)
);
CREATE TABLE IF NOT EXISTS position_rescales (
    seq     INTEGER PRIMARY KEY,
    symbol  TEXT NOT NULL,
    session TEXT NOT NULL,
    factor  REAL NOT NULL,
    ratio   REAL NOT NULL,
    at      TEXT NOT NULL,
    UNIQUE (symbol, session)
);
CREATE TABLE IF NOT EXISTS session_snapshots (
    session      TEXT PRIMARY KEY,
    equity       REAL NOT NULL,
    cash         REAL NOT NULL,
    exposure     REAL NOT NULL,
    costs_cum    REAL NOT NULL,
    strategy_pnl TEXT NOT NULL,
    positions    TEXT NOT NULL,
    simulated    INTEGER NOT NULL CHECK (simulated = 1),
    recorded_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_broker_orders (
    order_ref       TEXT PRIMARY KEY,
    broker_order_id TEXT NOT NULL UNIQUE,
    request         TEXT NOT NULL,
    placed_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_broker_states (
    seq             INTEGER PRIMARY KEY,
    order_ref       TEXT NOT NULL REFERENCES paper_broker_orders (order_ref),
    state           TEXT NOT NULL,
    filled_quantity INTEGER NOT NULL CHECK (filled_quantity >= 0),
    average_price   TEXT,
    costs           TEXT NOT NULL,
    session         TEXT,
    remark          TEXT,
    at              TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS applied_commands (
    command_id TEXT PRIMARY KEY,
    session    TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    command    TEXT NOT NULL,
    outcome    TEXT NOT NULL CHECK (outcome IN ('APPLIED', 'REFUSED')),
    detail     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS declined_candidates (
    signal_session TEXT NOT NULL,
    for_session    TEXT NOT NULL,
    strategy_id    TEXT NOT NULL,
    symbol         TEXT NOT NULL,
    decision       TEXT NOT NULL,
    detail         TEXT NOT NULL,
    recorded_at    TEXT NOT NULL,
    PRIMARY KEY (signal_session, strategy_id, symbol)
);
CREATE TABLE IF NOT EXISTS job_run_events (
    seq          INTEGER PRIMARY KEY,
    run_id       TEXT NOT NULL,
    job          TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('START', 'END')),
    at           TEXT NOT NULL,
    exit_status  TEXT,
    peak_rss_mb  REAL,
    detail       TEXT NOT NULL DEFAULT '',
    UNIQUE (run_id, kind)
);
CREATE TABLE IF NOT EXISTS cycle_steps (
    session      TEXT NOT NULL,
    step         TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    detail       TEXT NOT NULL,
    PRIMARY KEY (session, step)
);
"""
    + "".join(
        f"""CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t}
    BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;
CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t}
    BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;
"""
        for t in _APPEND_ONLY
    )
)


class ModeMismatchError(RuntimeError):
    """A store was opened in a mode other than the one it was created for."""


class TradingDB:
    def __init__(self, path: Path, mode: TradingMode) -> None:
        if mode is TradingMode.RESEARCH:
            raise ValueError("trading.db is for PAPER or LIVE; backtests keep no trading records")
        self.path = path
        self._mode = mode
        self._lock = threading.Lock()
        self._conn = open_writer(path, DDL)
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('mode', ?)", (mode.value,)
            )
        stored = self._conn.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()[0]
        if stored != mode.value:
            self._conn.close()
            raise ModeMismatchError(
                f"{path} holds {stored} records; refusing to open as {mode.value}"
            )

    @property
    def mode(self) -> TradingMode:
        return self._mode

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One write transaction (BEGIN IMMEDIATE ... COMMIT, rolled back on error),
        for sibling stores that share this file (``paper_ledger``)."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def read(self, sql: str, params: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        return list(self._conn.execute(sql, params))

    def emit(  # noqa: PLR0913 - mirrors make_event's keyword-only contract
        self,
        type_: EventType,
        outcome: Outcome,
        summary: str,
        *,
        at: datetime,
        source: str,
        refs: EntityRefs | None = None,
        payload: dict[str, object] | None = None,
        error: ErrorInfo | None = None,
    ) -> None:
        """Append an envelope inside the caller's ``transaction``."""
        self._event(
            type_, outcome, summary, at=at, refs=refs, payload=payload, source=source, error=error
        )

    def close(self) -> None:
        self._conn.close()

    # --- decisions and approvals -----------------------------------------------------

    def record_decision(
        self, decision: RiskDecision, *, ttl_seconds: int
    ) -> tuple[str, RiskApproval | None]:
        if decision.mode is not self._mode:
            raise ModeMismatchError(f"{decision.mode.value} decision in a {self._mode.value} store")
        i = decision.intent
        decision_id = new_id()
        approval = (
            approval_for(
                decision, decision_id=decision_id, approval_id=new_id(), ttl_seconds=ttl_seconds
            )
            if decision.approved
            else None
        )
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute(
                "INSERT INTO risk_decisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    decision_id,
                    _ts(decision.decided_at),
                    i.intent_id,
                    i.content_hash(decision.mode),
                    decision.mode.value,
                    decision.verdict.value,
                    i.strategy_id,
                    i.symbol,
                    i.side.value,
                    i.session.isoformat(),
                    decision.config_hash,
                    json.dumps(_plain(asdict(i)), sort_keys=True),
                    json.dumps([e.model_dump() for e in decision.evaluations]),
                ),
            )
            if approval is not None:
                self._conn.execute(
                    "INSERT INTO risk_approvals VALUES (?,?,?,?,?,?,?,?)",
                    (
                        approval.approval_id,
                        decision_id,
                        approval.intent_id,
                        approval.content_hash,
                        approval.mode.value,
                        approval.config_hash,
                        _ts(approval.issued_at),
                        _ts(approval.expires_at),
                    ),
                )
            failed = [e.rule_id for e in decision.evaluations if not e.passed]
            self._event(
                EventType.RISK_APPROVED if approval else EventType.RISK_REJECTED,
                Outcome.OK if approval else Outcome.REJECTED,
                f"{i.side.value} {i.quantity} {i.symbol} for {i.strategy_id}: "
                + ("approved" if approval else "rejected: " + ", ".join(failed)),
                at=decision.decided_at,
                refs=EntityRefs(
                    instrument=i.symbol,
                    strategy_id=i.strategy_id,
                    strategy_version=i.strategy_version,
                    risk_decision_id=decision_id,
                    order_ref=i.intent_id,
                ),
                payload={
                    "rule_evaluations": [e.model_dump() for e in decision.evaluations],
                    "config_hash": decision.config_hash,
                },
            )
            self._conn.execute("COMMIT")
        return decision_id, approval

    def approval(self, approval_id: str) -> RiskApproval | None:
        row = self._conn.execute(
            "SELECT * FROM risk_approvals WHERE approval_id = ?", (approval_id,)
        ).fetchone()
        if row is None:
            return None
        return RiskApproval(
            approval_id=row["approval_id"],
            decision_id=row["decision_id"],
            intent_id=row["intent_id"],
            content_hash=row["content_hash"],
            mode=TradingMode(row["mode"]),
            config_hash=row["config_hash"],
            issued_at=datetime.fromisoformat(row["issued_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
        )

    def consume(
        self, approval_id: str, intent: OrderIntent, *, now: datetime, consumer: str
    ) -> RiskApproval:
        """Check and consume in one transaction; refusals are recorded and raised."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            approval = self.approval(approval_id)
            used = (
                self._conn.execute(
                    "SELECT 1 FROM approval_consumptions WHERE approval_id = ?", (approval_id,)
                ).fetchone()
                is not None
            )
            reasons = problems(approval, intent, self._mode, now, consumed=used)
            if reasons:
                self._conn.execute(
                    "INSERT INTO approval_refusals (approval_id, refused_at, consumer, reasons)"
                    " VALUES (?,?,?,?)",
                    (approval_id, _ts(now), consumer, json.dumps([r.value for r in reasons])),
                )
                self._conn.execute("COMMIT")
                raise ApprovalRefusedError(approval_id, reasons)
            self._conn.execute(
                "INSERT INTO approval_consumptions VALUES (?,?,?)",
                (approval_id, _ts(now), consumer),
            )
            self._conn.execute("COMMIT")
        if approval is None:  # unreachable: problems() reports MISSING
            raise ApprovalRefusedError(approval_id, [])
        return approval

    def approved_intent_ids(self) -> frozenset[str]:
        rows = self._conn.execute("SELECT intent_id FROM risk_approvals").fetchall()
        return frozenset(r[0] for r in rows)

    def entries_approved(self, session: date) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT strategy_id, count(*) FROM risk_decisions"
            " WHERE session = ? AND verdict = 'APPROVED' AND side = 'BUY' GROUP BY strategy_id",
            (session.isoformat(),),
        ).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def refusals(self) -> list[dict[str, object]]:
        return [dict(r) for r in self._conn.execute("SELECT * FROM approval_refusals")]

    # --- lockout log -----------------------------------------------------------------

    def append_risk_events(self, events: Sequence[RiskEvent]) -> None:
        if not events:
            return
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            self._insert_risk_events(events)
            self._conn.execute("COMMIT")

    def _insert_risk_events(self, events: Sequence[RiskEvent]) -> None:
        for e in events:
            self._conn.execute(
                "INSERT INTO risk_events (at, kind, cause, session, value, actor, detail)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    _ts(e.at),
                    e.kind.value,
                    None if e.cause is None else e.cause.value,
                    None if e.session is None else e.session.isoformat(),
                    e.value,
                    e.actor,
                    e.detail,
                ),
            )
            if e.kind in (EventKind.ENTER, EventKind.CLEAR) and e.cause is not None:
                entered = e.kind is EventKind.ENTER
                self._event(
                    EventType.LOCKOUT_ENTERED if entered else EventType.LOCKOUT_CLEARED,
                    Outcome.INFO,
                    f"{e.cause.value} {'entered' if entered else 'cleared'}: {e.detail}"[:300],
                    at=e.at,
                    payload={"cause": e.cause.value, "actor": e.actor},
                )

    # --- operator commands -----------------------------------------------------------

    def command_applied(self, command_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM applied_commands WHERE command_id = ?", (command_id,)
        ).fetchone()
        return row is not None

    def record_command(  # noqa: PLR0913 - one command's outcome, keyword-only
        self,
        *,
        command_id: str,
        command: str,
        session: date,
        applied: bool,
        detail: str,
        events: Sequence[RiskEvent],
        at: datetime,
        trace_id: str | None,
        source: str,
    ) -> None:
        """Record a command's outcome with the risk events it caused, in one
        transaction, so a crash cannot leave a lockout without its record (or
        the reverse) and a rerun never applies a command twice."""
        outcome = "APPLIED" if applied else "REFUSED"
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute(
                "INSERT INTO applied_commands VALUES (?,?,?,?,?,?)",
                (command_id, session.isoformat(), _ts(at), command, outcome, detail),
            )
            self._insert_risk_events(events)
            self._event(
                EventType.OPERATOR_COMMAND,
                Outcome.OK if applied else Outcome.REJECTED,
                f"{command} {'applied' if applied else 'refused'} before the paper session"
                f" {session}: {detail}"[:300],
                at=at,
                source=source,
                trace_id=trace_id,
                parent_event_id=command_id,
                payload={
                    "command": command,
                    "status": outcome,
                    "session": session.isoformat(),
                    "detail": detail[:1000],
                    "simulated": True,
                },
            )
            self._conn.execute("COMMIT")

    def applied_commands(self) -> list[dict[str, object]]:
        return [dict(r) for r in self._conn.execute("SELECT * FROM applied_commands")]

    def risk_events(self) -> list[RiskEvent]:
        rows = self._conn.execute("SELECT * FROM risk_events ORDER BY seq").fetchall()
        return [
            RiskEvent(
                kind=EventKind(r["kind"]),
                at=datetime.fromisoformat(r["at"]),
                cause=None if r["cause"] is None else Cause(r["cause"]),
                session=None if r["session"] is None else date.fromisoformat(r["session"]),
                value=r["value"],
                actor=r["actor"],
                detail=r["detail"],
            )
            for r in rows
        ]

    # --- helpers ---------------------------------------------------------------------

    def _event(  # noqa: PLR0913
        self,
        type_: EventType,
        outcome: Outcome,
        summary: str,
        *,
        at: datetime,
        refs: EntityRefs | None = None,
        payload: dict[str, object] | None = None,
        error: ErrorInfo | None = None,
        source: str = SOURCE,
        trace_id: str | None = None,
        parent_event_id: str | None = None,
    ) -> None:
        event = make_event(
            source=source,
            sequence=next_sequence(self._conn, source),
            type=type_,
            mode=self._mode,
            summary=summary[:300],
            trace_id=trace_id,
            parent_event_id=parent_event_id,
            outcome=outcome,
            refs=refs,
            payload=payload,  # type: ignore[arg-type]
            error=error,
            occurred_at=at.astimezone(UTC),
        )
        insert_event(self._conn, event)


def _ts(d: datetime) -> str:
    if d.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return d.astimezone(UTC).isoformat()


def _plain(v: object) -> object:
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, date):
        return v.isoformat()
    return getattr(v, "value", v)
