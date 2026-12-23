"""Read-only views of ``trading.db`` and ``experiments.db`` for P3 (ADR-0001).

P3 shows what P2 and the backtest jobs recorded; it never writes to these files
and never creates them. Each reader opens its file with ``mode=ro`` on first
use, so a file that does not exist yet means "that job has not run", not an
error. A schema that is not there yet (the job is creating it) reads as empty.

``TradingReader`` refuses a file whose ``meta.mode`` is not the one asked for,
so a LIVE store can never be shown as paper, or the reverse (CLAUDE.md §11).

Rows come back as plain ``sqlite3.Row``; the Control Center's view code turns
them into its contract models. Nothing here imports execution or paper code:
P3 may not (``tests/test_architecture.py``).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any

from growalgo.domain.modes import TradingMode
from growalgo.observability.events import EventEnvelope
from growalgo.risk.lockout import Cause, EventKind, RiskEvent
from growalgo.storage.eventlog import open_reader


class _Reader:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    @property
    def exists(self) -> bool:
        return self.path.exists()

    def rows(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            if self._conn is None:
                if not self.path.exists():
                    return []
                self._conn = open_reader(self.path)
            try:
                return list(self._conn.execute(sql, params).fetchall())
            except sqlite3.OperationalError:
                # Schema not created yet, or the file was replaced: reopen next time.
                self._conn.close()
                self._conn = None
                return []

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


class TradingReader(_Reader):
    """``trading.db`` of one mode. ``available`` is False until P2 has written it."""

    def __init__(self, path: Path, mode: TradingMode) -> None:
        super().__init__(path)
        self.mode = mode

    def stored_mode(self) -> str | None:
        rows = self.rows("SELECT value FROM meta WHERE key = 'mode'")
        return str(rows[0][0]) if rows else None

    @property
    def available(self) -> bool:
        return self.stored_mode() == self.mode.value

    def _ok(self) -> bool:
        return self.available

    # --- paper account and portfolio ---------------------------------------------------

    def account(self) -> tuple[float, date] | None:
        if not self._ok():
            return None
        kv = {r["key"]: r["value"] for r in self.rows("SELECT key, value FROM paper_account")}
        if "capital_inr" not in kv or "start" not in kv:
            return None
        return float(kv["capital_inr"]), date.fromisoformat(kv["start"])

    def snapshots(self, limit: int = 400) -> list[sqlite3.Row]:
        """The last ``limit`` session closes, oldest first."""
        if not self._ok():
            return []
        rows = self.rows("SELECT * FROM session_snapshots ORDER BY session DESC LIMIT ?", (limit,))
        return rows[::-1]

    def intents(self, limit: int = 200) -> list[sqlite3.Row]:
        """The newest ``limit`` intents, newest first."""
        if not self._ok():
            return []
        return self.rows("SELECT * FROM order_intents ORDER BY rowid DESC LIMIT ?", (limit,))

    def status_history(self, intent_ids: list[str]) -> dict[str, list[sqlite3.Row]]:
        out: dict[str, list[sqlite3.Row]] = {i: [] for i in intent_ids}
        if not intent_ids or not self._ok():
            return out
        marks = ",".join("?" * len(intent_ids))
        for r in self.rows(
            f"SELECT * FROM intent_status WHERE intent_id IN ({marks}) ORDER BY seq",  # noqa: S608 - placeholders only
            tuple(intent_ids),
        ):
            out[r["intent_id"]].append(r)
        return out

    def status_counts(self) -> dict[str, int]:
        """Intents by their latest status."""
        if not self._ok():
            return {}
        rows = self.rows(
            "SELECT s.status, count(*) AS n FROM intent_status s"
            " JOIN (SELECT intent_id, max(seq) AS seq FROM intent_status GROUP BY intent_id) l"
            " ON s.seq = l.seq GROUP BY s.status"
        )
        return {r["status"]: int(r["n"]) for r in rows}

    def fills(self, intent_ids: list[str] | None = None) -> list[sqlite3.Row]:
        if not self._ok():
            return []
        if intent_ids is None:
            return self.rows("SELECT * FROM paper_fills ORDER BY fill_id")
        if not intent_ids:
            return []
        marks = ",".join("?" * len(intent_ids))
        return self.rows(
            f"SELECT * FROM paper_fills WHERE intent_id IN ({marks}) ORDER BY fill_id",  # noqa: S608 - placeholders only
            tuple(intent_ids),
        )

    def buys_by_symbol(self) -> dict[str, sqlite3.Row]:
        """The latest filled BUY per symbol, with its intent's strategy."""
        if not self._ok():
            return {}
        rows = self.rows(
            "SELECT i.symbol, i.strategy_id, f.session, f.price, f.quantity FROM paper_fills f"
            " JOIN order_intents i ON i.intent_id = f.intent_id"
            " WHERE i.side = 'BUY' AND f.quantity > 0 ORDER BY f.fill_id"
        )
        return {r["symbol"]: r for r in rows}

    def cycle_steps(self, limit: int = 50) -> list[sqlite3.Row]:
        if not self._ok():
            return []
        return self.rows("SELECT * FROM cycle_steps ORDER BY completed_at DESC LIMIT ?", (limit,))

    def last_session_with(self, step: str) -> tuple[date, datetime] | None:
        if not self._ok():
            return None
        rows = self.rows(
            "SELECT session, completed_at FROM cycle_steps WHERE step = ?"
            " ORDER BY session DESC LIMIT 1",
            (step,),
        )
        if not rows:
            return None
        return date.fromisoformat(rows[0][0]), datetime.fromisoformat(rows[0][1])

    def step_details(self, session: date) -> dict[str, str]:
        if not self._ok():
            return {}
        rows = self.rows(
            "SELECT step, detail FROM cycle_steps WHERE session = ?", (session.isoformat(),)
        )
        return {r["step"]: r["detail"] for r in rows}

    def job_runs(self, limit: int = 50) -> list[sqlite3.Row]:
        """Paper job runs, newest first: each START with its END (if any)."""
        if not self._ok():
            return []
        return self.rows(
            "SELECT s.run_id, s.job, s.at AS started_at, e.at AS ended_at, e.exit_status,"
            " e.peak_rss_mb FROM job_run_events s LEFT JOIN job_run_events e"
            " ON e.run_id = s.run_id AND e.kind = 'END' WHERE s.kind = 'START'"
            " ORDER BY s.seq DESC LIMIT ?",
            (limit,),
        )

    def declined(self, signal_sessions: list[date]) -> list[sqlite3.Row]:
        if not signal_sessions or not self._ok():
            return []
        marks = ",".join("?" * len(signal_sessions))
        return self.rows(
            f"SELECT * FROM declined_candidates WHERE signal_session IN ({marks})"  # noqa: S608 - placeholders only
            " ORDER BY signal_session DESC, strategy_id, symbol",
            tuple(d.isoformat() for d in signal_sessions),
        )

    def signal_sessions(self, limit: int = 30) -> list[date]:
        """Sessions whose evening proposed or declined anything, newest first."""
        if not self._ok():
            return []
        rows = self.rows(
            "SELECT signal_date AS d FROM order_intents UNION"
            " SELECT signal_session AS d FROM declined_candidates ORDER BY d DESC LIMIT ?",
            (limit,),
        )
        if not rows:  # an older file without declined_candidates
            rows = self.rows(
                "SELECT DISTINCT signal_date AS d FROM order_intents ORDER BY d DESC LIMIT ?",
                (limit,),
            )
        return [date.fromisoformat(r["d"]) for r in rows]

    def intents_signalled(self, sessions: list[date]) -> list[sqlite3.Row]:
        if not sessions or not self._ok():
            return []
        marks = ",".join("?" * len(sessions))
        return self.rows(
            f"SELECT * FROM order_intents WHERE signal_date IN ({marks}) ORDER BY rowid",  # noqa: S608 - placeholders only
            tuple(d.isoformat() for d in sessions),
        )

    def fills_with_intents(self) -> list[sqlite3.Row]:
        """Every fill that moved shares, oldest first, with its intent's facts."""
        if not self._ok():
            return []
        return self.rows(
            "SELECT f.session, f.quantity, f.price, f.costs, i.side, i.symbol, i.strategy_id,"
            " i.strategy_version FROM paper_fills f JOIN order_intents i USING (intent_id)"
            " WHERE f.quantity > 0 ORDER BY f.session, f.fill_id"
        )

    def rescales(self) -> list[sqlite3.Row]:
        if not self._ok():
            return []
        return self.rows("SELECT symbol, session, ratio FROM position_rescales ORDER BY seq")

    # --- risk ------------------------------------------------------------------------

    def risk_events(self) -> list[RiskEvent]:
        if not self._ok():
            return []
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
            for r in self.rows("SELECT * FROM risk_events ORDER BY seq")
        ]

    def decisions(self, limit: int = 100) -> list[sqlite3.Row]:
        """The newest ``limit`` risk decisions, newest first."""
        if not self._ok():
            return []
        return self.rows(
            "SELECT decision_id, decided_at, intent_id, verdict, strategy_id, symbol, side,"
            " session, config_hash, evaluations FROM risk_decisions"
            " ORDER BY decided_at DESC, rowid DESC LIMIT ?",
            (limit,),
        )

    def decisions_for(self, intent_ids: list[str]) -> dict[str, sqlite3.Row]:
        """The latest decision per intent."""
        if not intent_ids or not self._ok():
            return {}
        marks = ",".join("?" * len(intent_ids))
        sql = (
            "SELECT decision_id, intent_id, verdict, evaluations FROM risk_decisions"  # noqa: S608 - placeholders only
            f" WHERE intent_id IN ({marks}) ORDER BY decided_at, rowid"
        )
        rows = self.rows(sql, tuple(intent_ids))
        return {r["intent_id"]: r for r in rows}

    def verdict_counts(self) -> dict[str, int]:
        if not self._ok():
            return {}
        rows = self.rows("SELECT verdict, count(*) AS n FROM risk_decisions GROUP BY verdict")
        return {r["verdict"]: int(r["n"]) for r in rows}

    def rejected_rules(self) -> dict[str, int]:
        """How often each rule failed, over every rejected decision."""
        counts: dict[str, int] = {}
        if not self._ok():
            return counts
        for r in self.rows("SELECT evaluations FROM risk_decisions WHERE verdict = 'REJECTED'"):
            for rule in failed_rules(r["evaluations"]):
                counts[rule] = counts.get(rule, 0) + 1
        return counts

    # --- events, for the Control Center's stream -------------------------------------------

    def events_after(self, rowid: int, limit: int = 500) -> list[tuple[int, EventEnvelope]]:
        if not self._ok():
            return []
        rows = self.rows(
            "SELECT rowid, envelope FROM events WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (rowid, limit),
        )
        return [
            (int(r["rowid"]), EventEnvelope.model_validate(json.loads(r["envelope"]))) for r in rows
        ]

    def max_event_rowid(self) -> int:
        if not self._ok():
            return 0
        rows = self.rows("SELECT COALESCE(MAX(rowid), 0) AS r FROM events")
        return int(rows[0]["r"]) if rows else 0


def failed_rules(evaluations: str) -> list[str]:
    """Rule ids that did not pass, from a stored ``evaluations`` JSON list."""
    return [e["rule_id"] for e in json.loads(evaluations) if not e["passed"]]


class TrialReader(_Reader):
    """``experiments.db``, the backtest trial registry (M8). Missing = no runs recorded."""

    def trials(self, limit: int = 200) -> list[sqlite3.Row]:
        """The newest ``limit`` trials, newest first."""
        return self.rows("SELECT * FROM trials ORDER BY trial_id DESC LIMIT ?", (limit,))

    def count(self) -> int:
        rows = self.rows("SELECT count(*) FROM trials")
        return int(rows[0][0]) if rows else 0

    def holdout_claims(self) -> list[sqlite3.Row]:
        return self.rows("SELECT * FROM holdout_claims ORDER BY claimed_at")
