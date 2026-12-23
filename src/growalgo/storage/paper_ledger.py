"""Paper trading records in ``trading.db`` (M10_PLAN §3.3, D4).

Facts only, never edited:

- the account: paper capital and start, written once (a different capital is a
  different paper account, so a new file);
- order intents and their status log (``execution.lifecycle`` says which moves
  are legal; an illegal one is refused before anything is written);
- fills, each labelled simulated, with the explicit costs and the adj/raw factor
  of the day, so the portfolio can be rebuilt without recomputing anything;
- share rescales from corporate actions;
- one snapshot per session close, and the cycle steps completed per session
  (what makes a crashed job safe to run again).

The portfolio itself is not stored as mutable rows: it is the fold of fills and
rescales (``growalgo.paper.book``). Snapshots are what the fold gave at each
close, kept so reconciliation can compare a fresh fold against them.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime

from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.execution.lifecycle import IntentStatus, check_transition
from growalgo.observability.events import EntityRefs, ErrorInfo, EventType, Outcome
from growalgo.risk.model import OrderIntent
from growalgo.storage.trading_db import TradingDB

SOURCE = "execution-manager"
RECONCILER = "portfolio-reconciler"


class AccountMismatchError(RuntimeError):
    """The paper account in this file was opened with a different capital."""


@dataclass(frozen=True, slots=True)
class IntentRecord:
    """An intent as the paper cycle needs it: the risk intent plus fill assumptions."""

    intent: OrderIntent
    slippage_bps: float
    exit_reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FillRecord:
    intent_id: str
    session: date
    status: str  # backtest FillStatus value
    quantity: int
    price: float
    raw_open: float
    slippage_bps: float
    costs: float
    factor: float | None  # adj/raw that day; None when not filled


@dataclass(frozen=True, slots=True)
class RescaleRecord:
    symbol: str
    session: date
    factor: float
    ratio: float


@dataclass(frozen=True, slots=True)
class Snapshot:
    session: date
    equity: float
    cash: float
    exposure: float
    costs_cum: float
    strategy_pnl: dict[str, tuple[float, float]]  # sid -> (net P&L to date, costs to date)
    positions: dict[str, float]  # symbol -> shares


class PaperLedger:
    def __init__(self, db: TradingDB) -> None:
        if db.mode is not TradingMode.PAPER:
            raise ValueError("the paper ledger lives only in a PAPER trading.db")
        self.db = db

    # --- account -------------------------------------------------------------------

    def open_account(self, *, capital_inr: float, start: date, at: datetime) -> None:
        """Record capital and start on first use; afterwards they must match."""
        existing = self.account()
        if existing is not None:
            if existing != (capital_inr, start):
                raise AccountMismatchError(
                    f"this paper account started {existing[1]} with Rs {existing[0]:,.0f};"
                    f" config asks Rs {capital_inr:,.0f}. A new capital needs a new file"
                )
            return
        with self.db.transaction() as c:
            for key, value in (("capital_inr", repr(capital_inr)), ("start", start.isoformat())):
                c.execute("INSERT INTO paper_account VALUES (?,?,?)", (key, value, _ts(at)))

    def account(self) -> tuple[float, date] | None:
        rows = {r["key"]: r["value"] for r in self.db.read("SELECT * FROM paper_account")}
        if not rows:
            return None
        return float(rows["capital_inr"]), date.fromisoformat(rows["start"])

    # --- intents -------------------------------------------------------------------

    def propose(self, records: list[IntentRecord], *, at: datetime) -> list[str]:
        """Persist PROPOSED intents; ones already stored are skipped (idempotent)."""
        known = self._intent_ids()
        added = []
        with self.db.transaction() as c:
            for r in records:
                i = r.intent
                if i.intent_id in known:
                    continue
                c.execute(
                    "INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        i.intent_id,
                        i.session.isoformat(),
                        i.signal_date.isoformat(),
                        i.strategy_id,
                        i.strategy_version,
                        i.strategy_config_hash,
                        i.symbol,
                        i.side.value,
                        i.quantity,
                        i.reference_price,
                        i.limit_price,
                        i.stop_pct,
                        i.exit_rule,
                        r.slippage_bps,
                        json.dumps(list(r.exit_reasons)),
                        _ts(at),
                    ),
                )
                self._status(c, i.intent_id, None, IntentStatus.PROPOSED, at, "sized at the close")
                self.db.emit(
                    EventType.ORDER_INTENT_PERSISTED,
                    Outcome.OK,
                    f"{i.side.value} {i.quantity} {i.symbol} for {i.strategy_id} on {i.session}"
                    " (paper, proposed)",
                    at=at,
                    source=SOURCE,
                    refs=_refs(i),
                )
                known.add(i.intent_id)
                added.append(i.intent_id)
        return added

    def set_status(
        self, intent_id: str, status: IntentStatus, *, at: datetime, detail: str = ""
    ) -> None:
        with self.db.transaction() as c:
            self._status(c, intent_id, self.status(intent_id), status, at, detail)

    def status(self, intent_id: str) -> IntentStatus | None:
        rows = self.db.read(
            "SELECT status FROM intent_status WHERE intent_id = ? ORDER BY seq DESC LIMIT 1",
            (intent_id,),
        )
        return IntentStatus(rows[0][0]) if rows else None

    def history(self, intent_id: str) -> list[tuple[IntentStatus, str]]:
        rows = self.db.read(
            "SELECT status, detail FROM intent_status WHERE intent_id = ? ORDER BY seq",
            (intent_id,),
        )
        return [(IntentStatus(r[0]), r[1]) for r in rows]

    def intents(self, *, session: date | None = None) -> list[IntentRecord]:
        sql, params = "SELECT * FROM order_intents", tuple[str, ...]()
        if session is not None:
            sql, params = sql + " WHERE session = ?", (session.isoformat(),)
        return [_intent(r) for r in self.db.read(sql + " ORDER BY rowid", params)]

    def intents_in(
        self, status: IntentStatus, *, session: date | None = None
    ) -> list[IntentRecord]:
        return [
            r for r in self.intents(session=session) if self.status(r.intent.intent_id) is status
        ]

    # --- fills, rescales, snapshots -----------------------------------------------------

    def record_fill(self, fill: FillRecord, new_status: IntentStatus, *, at: datetime) -> None:
        """A fill (or a recorded non-fill) and the intent's resulting status, together."""
        intent = next(
            (r.intent for r in self.intents() if r.intent.intent_id == fill.intent_id), None
        )
        if intent is None:
            raise KeyError(fill.intent_id)
        with self.db.transaction() as c:
            self._status(
                c, fill.intent_id, self.status(fill.intent_id), new_status, at, fill.status
            )
            c.execute(
                "INSERT INTO paper_fills (intent_id, session, status, quantity, price, raw_open,"
                " slippage_bps, costs, factor, simulated, recorded_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,1,?)",
                (
                    fill.intent_id,
                    fill.session.isoformat(),
                    fill.status,
                    fill.quantity,
                    fill.price,
                    fill.raw_open,
                    fill.slippage_bps,
                    fill.costs,
                    fill.factor,
                    _ts(at),
                ),
            )
            if fill.quantity > 0:
                self.db.emit(
                    EventType.TRADE_RECORDED,
                    Outcome.OK,
                    f"SIMULATED fill: {intent.side.value} {fill.quantity} {intent.symbol}"
                    f" at {fill.price:.2f} on {fill.session} (costs Rs {fill.costs:.2f})",
                    at=at,
                    source=SOURCE,
                    refs=_refs(intent),
                    payload={"simulated": True, "status": fill.status},
                )

    def fills(self) -> list[tuple[FillRecord, IntentRecord]]:
        by_id = {r.intent.intent_id: r for r in self.intents()}
        rows = self.db.read("SELECT * FROM paper_fills ORDER BY fill_id")
        return [
            (
                FillRecord(
                    r["intent_id"],
                    date.fromisoformat(r["session"]),
                    r["status"],
                    r["quantity"],
                    r["price"],
                    r["raw_open"],
                    r["slippage_bps"],
                    r["costs"],
                    r["factor"],
                ),
                by_id[r["intent_id"]],
            )
            for r in rows
        ]

    def record_rescales(self, rescales: list[RescaleRecord], *, at: datetime) -> None:
        if not rescales:
            return
        with self.db.transaction() as c:
            for x in rescales:
                c.execute(
                    "INSERT INTO position_rescales (symbol, session, factor, ratio, at)"
                    " VALUES (?,?,?,?,?)",
                    (x.symbol, x.session.isoformat(), x.factor, x.ratio, _ts(at)),
                )

    def rescales(self) -> list[RescaleRecord]:
        rows = self.db.read("SELECT * FROM position_rescales ORDER BY seq")
        return [
            RescaleRecord(r["symbol"], date.fromisoformat(r["session"]), r["factor"], r["ratio"])
            for r in rows
        ]

    def record_snapshot(self, s: Snapshot, *, at: datetime) -> None:
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO session_snapshots VALUES (?,?,?,?,?,?,?,1,?)",
                (
                    s.session.isoformat(),
                    s.equity,
                    s.cash,
                    s.exposure,
                    s.costs_cum,
                    json.dumps({k: list(v) for k, v in sorted(s.strategy_pnl.items())}),
                    json.dumps(dict(sorted(s.positions.items()))),
                    _ts(at),
                ),
            )
            self.db.emit(
                EventType.PORTFOLIO_UPDATED,
                Outcome.OK,
                f"SIMULATED paper portfolio at the close of {s.session}: equity"
                f" Rs {s.equity:,.0f}, cash Rs {s.cash:,.0f}, {len(s.positions)} positions",
                at=at,
                source=RECONCILER,
                payload={"simulated": True, "equity": s.equity, "cash": s.cash},
            )

    def snapshots(self) -> list[Snapshot]:
        return [
            Snapshot(
                date.fromisoformat(r["session"]),
                r["equity"],
                r["cash"],
                r["exposure"],
                r["costs_cum"],
                {k: (v[0], v[1]) for k, v in json.loads(r["strategy_pnl"]).items()},
                json.loads(r["positions"]),
            )
            for r in self.db.read("SELECT * FROM session_snapshots ORDER BY session")
        ]

    def note(  # noqa: PLR0913 - an envelope's facts
        self,
        intent: OrderIntent,
        type_: EventType,
        outcome: Outcome,
        summary: str,
        *,
        at: datetime,
        broker_order_id: str | None = None,
        error: ErrorInfo | None = None,
    ) -> None:
        """An execution event about one intent (submitted, unknown, broker reply)."""
        refs = _refs(intent)
        if broker_order_id is not None:
            refs = refs.model_copy(update={"broker_order_id": broker_order_id})
        with self.db.transaction():
            self.db.emit(type_, outcome, summary, at=at, source=SOURCE, refs=refs, error=error)

    # --- cycle steps -----------------------------------------------------------------

    def mark_step(self, session: date, step: str, *, at: datetime, detail: str = "") -> None:
        with self.db.transaction() as c:
            c.execute(
                "INSERT OR IGNORE INTO cycle_steps VALUES (?,?,?,?)",
                (session.isoformat(), step, _ts(at), detail),
            )

    def steps_done(self, session: date) -> set[str]:
        rows = self.db.read(
            "SELECT step FROM cycle_steps WHERE session = ?", (session.isoformat(),)
        )
        return {r[0] for r in rows}

    def record_declined(
        self,
        signal: date,
        for_session: date,
        rows: list[tuple[str, str, str, str]],
        *,
        at: datetime,
    ) -> None:
        """Entries the allocator turned down: (strategy_id, symbol, decision, detail).
        A rerun of the step records nothing twice."""
        if not rows:
            return
        with self.db.transaction() as c:
            c.executemany(
                "INSERT OR IGNORE INTO declined_candidates VALUES (?,?,?,?,?,?,?)",
                [
                    (signal.isoformat(), for_session.isoformat(), sid, sym, dec, det, _ts(at))
                    for sid, sym, dec, det in rows
                ],
            )

    def record_job(  # noqa: PLR0913 - one row's facts
        self,
        run_id: str,
        job: str,
        kind: str,
        *,
        at: datetime,
        exit_status: str | None = None,
        peak_rss_mb: float | None = None,
        detail: str = "",
    ) -> None:
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO job_run_events (run_id, job, kind, at, exit_status, peak_rss_mb,"
                " detail) VALUES (?,?,?,?,?,?,?)",
                (run_id, job, kind, _ts(at), exit_status, peak_rss_mb, detail[:500]),
            )

    def step_details(self, session: date) -> dict[str, str]:
        rows = self.db.read(
            "SELECT step, detail FROM cycle_steps WHERE session = ?", (session.isoformat(),)
        )
        return {r[0]: r[1] for r in rows}

    def last_session_with(self, step: str) -> date | None:
        rows = self.db.read("SELECT max(session) FROM cycle_steps WHERE step = ?", (step,))
        return None if rows[0][0] is None else date.fromisoformat(rows[0][0])

    # --- helpers ---------------------------------------------------------------------

    def _intent_ids(self) -> set[str]:
        return {r[0] for r in self.db.read("SELECT intent_id FROM order_intents")}

    @staticmethod
    def _status(  # noqa: PLR0913, PLR0917 - one status row's facts
        c: sqlite3.Connection,
        intent_id: str,
        current: IntentStatus | None,
        new: IntentStatus,
        at: datetime,
        detail: str,
    ) -> None:
        check_transition(intent_id, current, new)
        c.execute(
            "INSERT INTO intent_status (intent_id, status, at, detail) VALUES (?,?,?,?)",
            (intent_id, new.value, _ts(at), detail[:300]),
        )


def _intent(row: sqlite3.Row) -> IntentRecord:
    i = OrderIntent(
        strategy_id=row["strategy_id"],
        strategy_version=row["strategy_version"],
        strategy_config_hash=row["config_hash"],
        symbol=row["symbol"],
        side=Side(row["side"]),
        quantity=row["quantity"],
        reference_price=row["reference_price"],
        signal_date=date.fromisoformat(row["signal_date"]),
        session=date.fromisoformat(row["session"]),
        limit_price=row["limit_price"],
        stop_pct=row["stop_pct"],
        exit_rule=row["exit_rule"],
    )
    return IntentRecord(i, row["slippage_bps"], tuple(json.loads(row["exit_reasons"])))


def _refs(i: OrderIntent) -> EntityRefs:
    return EntityRefs(
        instrument=i.symbol,
        strategy_id=i.strategy_id,
        strategy_version=i.strategy_version,
        order_ref=i.intent_id,
    )


def _ts(d: datetime) -> str:
    if d.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return d.astimezone(UTC).isoformat()
