"""``market.db``: P1's database (ADR-0002). P1 is its only writer.

- ``events`` — P1's append-only event log (shared schema, ``eventlog.py``).
- ``ingested_files`` — one row per inbox file, keyed by SHA-256, so the same
  file is never ingested twice and every bar is traceable to its source file.
- ``daily_bars`` — accepted end-of-day bars. Append-only: a revised file for a
  date already ingested is rejected for manual review, never silently merged.
- ``bar_findings`` — rejected and flagged rows with the rule that decided.
- ``corporate_actions`` — NSE corporate-action rows as published (ADR-0011).
  Append-only; overlapping downloads de-duplicate on the natural key.
- ``surveillance_flags`` — NSE's daily per-stock surveillance stages (ADR-0013).
  Append-only; the same flags for the same date de-duplicate, conflicting ones
  are refused for manual review.
- ``heartbeats`` — latest liveness per service (mutable, one row per service;
  heartbeats are not events, so the event log does not grow every few seconds).
- ``applied_commands`` — operator commands from ``control.db`` that P1 handled.

P3 and tools read through :class:`MarketReader` (``mode=ro``).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from growalgo.domain.corporate_actions import CorporateActionRow
from growalgo.domain.marketdata import DailyBar
from growalgo.domain.modes import TradingMode
from growalgo.domain.surveillance import SurveillanceRow
from growalgo.observability.events import EventEnvelope, make_event
from growalgo.storage.eventlog import (
    EVENTS_DDL,
    insert_event,
    next_sequence,
    open_reader,
    open_writer,
)

SCHEMA_VERSION = 3  # 2: corporate_actions; 3: surveillance_flags (additive; created on open)

_SCHEMA = (
    EVENTS_DDL
    + """
CREATE TABLE IF NOT EXISTS ingested_files (
    sha256      TEXT PRIMARY KEY,
    file_name   TEXT NOT NULL,
    trade_date  TEXT,
    received_at TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('ACCEPTED', 'REJECTED')),
    total_rows  INTEGER NOT NULL,
    accepted    INTEGER NOT NULL,
    rejected    INTEGER NOT NULL,
    flagged     INTEGER NOT NULL,
    detail      TEXT NOT NULL,
    trace_id    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ingested_files_date ON ingested_files (trade_date);
CREATE TABLE IF NOT EXISTS daily_bars (
    trade_date   TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    series       TEXT NOT NULL,
    isin         TEXT NOT NULL,
    open         REAL NOT NULL,
    high         REAL NOT NULL,
    low          REAL NOT NULL,
    close        REAL NOT NULL,
    prev_close   REAL NOT NULL,
    volume       INTEGER NOT NULL,
    turnover_inr REAL NOT NULL,
    trades       INTEGER,
    file_sha256  TEXT NOT NULL REFERENCES ingested_files (sha256),
    PRIMARY KEY (trade_date, symbol, series)
);
CREATE INDEX IF NOT EXISTS daily_bars_symbol ON daily_bars (symbol, trade_date);
CREATE TABLE IF NOT EXISTS bar_findings (
    file_sha256 TEXT NOT NULL REFERENCES ingested_files (sha256),
    symbol      TEXT NOT NULL,
    series      TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('REJECTED', 'FLAGGED')),
    rule_id     TEXT NOT NULL,
    message     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bar_findings_file ON bar_findings (file_sha256);
CREATE TABLE IF NOT EXISTS corporate_actions (
    symbol      TEXT NOT NULL,
    series      TEXT NOT NULL,
    company     TEXT NOT NULL,
    purpose     TEXT NOT NULL,
    face_value  REAL,
    ex_date     TEXT NOT NULL,
    record_date TEXT,
    file_sha256 TEXT NOT NULL REFERENCES ingested_files (sha256),
    PRIMARY KEY (symbol, series, ex_date, purpose)
);
CREATE INDEX IF NOT EXISTS corporate_actions_ex ON corporate_actions (ex_date);
CREATE TABLE IF NOT EXISTS surveillance_flags (
    as_of       TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    series      TEXT NOT NULL,
    status      TEXT NOT NULL,
    gsm         INTEGER,
    lt_asm      INTEGER,
    st_asm      INTEGER,
    esm         INTEGER,
    irp         INTEGER,
    file_sha256 TEXT NOT NULL REFERENCES ingested_files (sha256),
    PRIMARY KEY (as_of, symbol, series)
);
CREATE TABLE IF NOT EXISTS heartbeats (
    service_id TEXT PRIMARY KEY,
    at         TEXT NOT NULL,
    status     TEXT NOT NULL,
    detail     TEXT NOT NULL,
    pid        INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS applied_commands (
    command_id TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL,
    outcome    TEXT NOT NULL
);
"""
)
_APPEND_ONLY = (
    "ingested_files",
    "daily_bars",
    "bar_findings",
    "applied_commands",
    "corporate_actions",
    "surveillance_flags",
)
_TRIGGERS = "".join(
    f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t}"
    f" BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;"
    f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t}"
    f" BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;"
    for t in _APPEND_ONLY
)


@dataclass(frozen=True, slots=True)
class FileRecord:
    sha256: str
    file_name: str
    trade_date: date | None
    received_at: datetime
    status: str
    total_rows: int
    accepted: int
    rejected: int
    flagged: int
    detail: str
    trace_id: str


@dataclass(frozen=True, slots=True)
class Finding:
    symbol: str
    series: str
    kind: str
    rule_id: str
    message: str


@dataclass(frozen=True, slots=True)
class Heartbeat:
    service_id: str
    at: datetime
    status: str
    detail: str
    pid: int


class Tx:
    """One write transaction on ``market.db``."""

    def __init__(self, conn: sqlite3.Connection, mode: TradingMode) -> None:
        self._conn = conn
        self._mode = mode

    def emit(self, **kwargs: Any) -> EventEnvelope:
        source = kwargs.pop("source")
        event = make_event(
            source=source, sequence=next_sequence(self._conn, source), mode=self._mode, **kwargs
        )
        insert_event(self._conn, event)
        return event

    def add_file(self, f: FileRecord) -> None:
        self._conn.execute(
            "INSERT INTO ingested_files VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                f.sha256,
                f.file_name,
                f.trade_date.isoformat() if f.trade_date else None,
                f.received_at.isoformat(),
                f.status,
                f.total_rows,
                f.accepted,
                f.rejected,
                f.flagged,
                f.detail,
                f.trace_id,
            ),
        )

    def add_bars(self, bars: list[DailyBar], file_sha256: str) -> None:
        self._conn.executemany(
            "INSERT INTO daily_bars VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    b.trade_date.isoformat(),
                    b.symbol,
                    b.series,
                    b.isin,
                    b.open,
                    b.high,
                    b.low,
                    b.close,
                    b.prev_close,
                    b.volume,
                    b.turnover_inr,
                    b.trades,
                    file_sha256,
                )
                for b in bars
            ],
        )

    def add_corporate_actions(self, rows: list[CorporateActionRow], file_sha256: str) -> int:
        """Insert rows not seen before (downloads overlap). Returns how many were new."""
        before = self._conn.total_changes
        self._conn.executemany(
            "INSERT OR IGNORE INTO corporate_actions VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    r.symbol,
                    r.series,
                    r.company,
                    r.purpose,
                    r.face_value,
                    r.ex_date.isoformat(),
                    r.record_date.isoformat() if r.record_date else None,
                    file_sha256,
                )
                for r in rows
            ],
        )
        return self._conn.total_changes - before

    def add_surveillance(self, rows: list[SurveillanceRow], file_sha256: str) -> int:
        """Insert flags not stored before for their date. Returns how many were new."""
        before = self._conn.total_changes
        self._conn.executemany(
            "INSERT OR IGNORE INTO surveillance_flags VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    r.as_of.isoformat(),
                    r.symbol,
                    r.series,
                    r.status,
                    r.gsm,
                    r.lt_asm,
                    r.st_asm,
                    r.esm,
                    r.irp,
                    file_sha256,
                )
                for r in rows
            ],
        )
        return self._conn.total_changes - before

    def add_findings(self, findings: list[Finding], file_sha256: str) -> None:
        self._conn.executemany(
            "INSERT INTO bar_findings VALUES (?,?,?,?,?,?)",
            [(file_sha256, f.symbol, f.series, f.kind, f.rule_id, f.message) for f in findings],
        )

    def set_meta(self, key: str, value: str) -> None:
        """``meta`` holds current state (not append-only), e.g. the pause flag."""
        self._conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def mark_command(self, command_id: str, outcome: str, at: datetime) -> None:
        self._conn.execute(
            "INSERT INTO applied_commands VALUES (?,?,?)", (command_id, at.isoformat(), outcome)
        )


class MarketDB:
    """Writer. Only P1 constructs this."""

    def __init__(self, path: Path, mode: TradingMode) -> None:
        self._conn = open_writer(path, _SCHEMA + _TRIGGERS)
        self._mode = mode
        self._lock = threading.Lock()
        with self._lock:
            # Migrations so far are additive (CREATE ... IF NOT EXISTS above).
            self._conn.execute(
                "INSERT INTO meta (key, value) VALUES ('schema_version', ?)"
                " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (str(SCHEMA_VERSION),),
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[Tx]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield Tx(self._conn, self._mode)
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def emit(self, **kwargs: Any) -> EventEnvelope:
        with self.transaction() as tx:
            return tx.emit(**kwargs)

    def heartbeat(self, service_id: str, status: str, detail: str, pid: int, at: datetime) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO heartbeats VALUES (?,?,?,?,?) ON CONFLICT (service_id) DO UPDATE SET"
                " at = excluded.at, status = excluded.status, detail = excluded.detail,"
                " pid = excluded.pid",
                (service_id, at.isoformat(), status, detail[:300], pid),
            )

    def _one(self, sql: str, params: tuple[Any, ...]) -> sqlite3.Row | None:
        with self._lock:
            row: sqlite3.Row | None = self._conn.execute(sql, params).fetchone()
            return row

    def file_known(self, sha256: str) -> bool:
        return self._one("SELECT 1 FROM ingested_files WHERE sha256 = ?", (sha256,)) is not None

    def surveillance_for(self, as_of: date) -> list[SurveillanceRow]:
        with self._lock:
            return load_surveillance(self._conn, as_of)

    def accepted_file_for(self, trade_date: date) -> str | None:
        row = self._one(
            "SELECT sha256 FROM ingested_files WHERE trade_date = ? AND status = 'ACCEPTED'",
            (trade_date.isoformat(),),
        )
        return None if row is None else str(row["sha256"])

    def latest_trade_date(self) -> date | None:
        row = self._one(
            "SELECT MAX(trade_date) AS d FROM ingested_files WHERE status = 'ACCEPTED'", ()
        )
        return date.fromisoformat(row["d"]) if row and row["d"] else None

    def command_applied(self, command_id: str) -> bool:
        return (
            self._one("SELECT 1 FROM applied_commands WHERE command_id = ?", (command_id,))
            is not None
        )

    def meta(self, key: str) -> str | None:
        row = self._one("SELECT value FROM meta WHERE key = ?", (key,))
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


def has_table(conn: sqlite3.Connection, name: str) -> bool:
    """A database written by an older P1 may not have a newer table until P1 reopens it."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def load_corporate_actions(conn: sqlite3.Connection) -> list[CorporateActionRow]:
    """All stored corporate-action rows (``conn`` may be read-only)."""
    if not has_table(conn, "corporate_actions"):
        return []
    return [
        CorporateActionRow(
            symbol=r["symbol"],
            series=r["series"],
            company=r["company"],
            purpose=r["purpose"],
            face_value=r["face_value"],
            ex_date=date.fromisoformat(r["ex_date"]),
            record_date=date.fromisoformat(r["record_date"]) if r["record_date"] else None,
        )
        for r in conn.execute(
            "SELECT * FROM corporate_actions ORDER BY symbol, ex_date, series, purpose"
        )
    ]


def load_surveillance(conn: sqlite3.Connection, as_of: date | None = None) -> list[SurveillanceRow]:
    """Stored surveillance rows, all dates or one (``conn`` may be read-only)."""
    if not has_table(conn, "surveillance_flags"):
        return []
    where, params = ("WHERE as_of = ?", (as_of.isoformat(),)) if as_of else ("", ())
    return [
        SurveillanceRow(
            as_of=date.fromisoformat(r["as_of"]),
            symbol=r["symbol"],
            series=r["series"],
            status=r["status"],
            gsm=r["gsm"],
            lt_asm=r["lt_asm"],
            st_asm=r["st_asm"],
            esm=r["esm"],
            irp=r["irp"],
        )
        for r in conn.execute(
            f"SELECT * FROM surveillance_flags {where} ORDER BY as_of, symbol, series",  # noqa: S608
            params,
        )
    ]


def _file(row: sqlite3.Row) -> FileRecord:
    return FileRecord(
        sha256=row["sha256"],
        file_name=row["file_name"],
        trade_date=date.fromisoformat(row["trade_date"]) if row["trade_date"] else None,
        received_at=datetime.fromisoformat(row["received_at"]),
        status=row["status"],
        total_rows=row["total_rows"],
        accepted=row["accepted"],
        rejected=row["rejected"],
        flagged=row["flagged"],
        detail=row["detail"],
        trace_id=row["trace_id"],
    )


class MarketReader:
    """Read-only view for P3 and tools. Missing database = P1 never ran."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    def _rows(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            if self._conn is None:
                if not self._path.exists():
                    return []
                self._conn = open_reader(self._path)
            try:
                return list(self._conn.execute(sql, params).fetchall())
            except sqlite3.OperationalError:
                # Schema not created yet (P1 starting) or file replaced: reopen next time.
                self._conn.close()
                self._conn = None
                return []

    @property
    def available(self) -> bool:
        return self._path.exists()

    def events_after(self, rowid: int, limit: int = 500) -> list[tuple[int, EventEnvelope]]:
        rows = self._rows(
            "SELECT rowid, envelope FROM events WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (rowid, limit),
        )
        return [
            (int(r["rowid"]), EventEnvelope.model_validate(json.loads(r["envelope"]))) for r in rows
        ]

    def max_event_rowid(self) -> int:
        rows = self._rows("SELECT COALESCE(MAX(rowid), 0) AS r FROM events")
        return int(rows[0]["r"]) if rows else 0

    def heartbeats(self) -> dict[str, Heartbeat]:
        return {
            r["service_id"]: Heartbeat(
                r["service_id"],
                datetime.fromisoformat(r["at"]).astimezone(UTC),
                r["status"],
                r["detail"],
                int(r["pid"]),
            )
            for r in self._rows("SELECT * FROM heartbeats")
        }

    def files(self, limit: int = 30) -> list[FileRecord]:
        return [
            _file(r)
            for r in self._rows(
                "SELECT * FROM ingested_files ORDER BY received_at DESC LIMIT ?", (limit,)
            )
        ]

    def accepted_dates(self) -> list[date]:
        return [
            date.fromisoformat(r["trade_date"])
            for r in self._rows(
                "SELECT DISTINCT trade_date FROM ingested_files"
                " WHERE status = 'ACCEPTED' AND trade_date IS NOT NULL ORDER BY trade_date"
            )
        ]

    def bar_count(self) -> int:
        rows = self._rows("SELECT COUNT(*) AS n FROM daily_bars")
        return int(rows[0]["n"]) if rows else 0

    def findings(self, file_sha256: str, limit: int = 200) -> list[Finding]:
        return [
            Finding(r["symbol"], r["series"], r["kind"], r["rule_id"], r["message"])
            for r in self._rows(
                "SELECT * FROM bar_findings WHERE file_sha256 = ? LIMIT ?", (file_sha256, limit)
            )
        ]

    def applied_command_ids(self) -> set[str]:
        return {r["command_id"] for r in self._rows("SELECT command_id FROM applied_commands")}

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
