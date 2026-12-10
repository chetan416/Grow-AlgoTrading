"""``control.db``: the Control Center's own SQLite database (ADR-0002, ADR-0009).

P3 is its **only writer**. It holds:

- ``events`` — append-only event envelopes emitted by P3 (start-up, operator
  commands). UPDATE and DELETE are blocked by triggers, so the audit trail
  cannot be edited through this connection.
- ``stream_log`` — assigns the WebSocket ``stream_seq`` (persisted, so it keeps
  increasing across P3 restarts).
- ``commands`` — operator requests for the trading engine (P2), which reads
  them and decides independently. P2 never writes here; it reports outcomes in
  its own database.

WAL mode lets readers (P2, tools) read while P3 writes. All access goes
through one connection guarded by a lock; every write is one transaction.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from growalgo.domain.modes import TradingMode
from growalgo.observability.events import (
    EntityRefs,
    EventEnvelope,
    EventType,
    Outcome,
    make_event,
)

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_id    TEXT PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    source      TEXT NOT NULL,
    sequence    INTEGER NOT NULL,
    category    TEXT NOT NULL,
    type        TEXT NOT NULL,
    mode        TEXT NOT NULL,
    outcome     TEXT NOT NULL,
    trace_id    TEXT,
    task_id     TEXT,
    envelope    TEXT NOT NULL,
    UNIQUE (source, sequence)
);
CREATE INDEX IF NOT EXISTS events_trace ON events (trace_id);
CREATE INDEX IF NOT EXISTS events_time ON events (occurred_at);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TABLE IF NOT EXISTS stream_log (
    stream_seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   TEXT NOT NULL UNIQUE REFERENCES events (event_id)
);
CREATE TABLE IF NOT EXISTS source_sequence (
    source   TEXT PRIMARY KEY,
    next_seq INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
    command_id TEXT PRIMARY KEY REFERENCES events (event_id),
    created_at TEXT NOT NULL,
    command    TEXT NOT NULL,
    target     TEXT,
    reason     TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS commands_no_update BEFORE UPDATE ON commands
    BEGIN SELECT RAISE(ABORT, 'commands are append-only'); END;
CREATE TRIGGER IF NOT EXISTS commands_no_delete BEFORE DELETE ON commands
    BEGIN SELECT RAISE(ABORT, 'commands are append-only'); END;
"""

MAX_PAGE = 500


@dataclass(frozen=True, slots=True)
class StoredEvent:
    stream_seq: int
    event: EventEnvelope


@dataclass(frozen=True, slots=True)
class EventFilter:
    source: str | None = None
    type: str | None = None
    category: str | None = None
    outcome: str | None = None
    trace_id: str | None = None


@dataclass(frozen=True, slots=True)
class StoredCommand:
    command_id: str
    created_at: str
    command: str
    target: str | None
    reason: str


class ControlDB:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        if new:
            path.chmod(0o600)
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(_SCHEMA)
            self._conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    @staticmethod
    def _next_sequence(conn: sqlite3.Connection, source: str) -> int:
        row = conn.execute(
            "SELECT next_seq FROM source_sequence WHERE source = ?", (source,)
        ).fetchone()
        seq = 0 if row is None else int(row["next_seq"])
        conn.execute(
            "INSERT INTO source_sequence (source, next_seq) VALUES (?, ?) "
            "ON CONFLICT (source) DO UPDATE SET next_seq = excluded.next_seq",
            (source, seq + 1),
        )
        return seq

    @staticmethod
    def _insert(conn: sqlite3.Connection, event: EventEnvelope) -> int:
        conn.execute(
            "INSERT INTO events (event_id, occurred_at, source, sequence, category, type, mode,"
            " outcome, trace_id, task_id, envelope) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                event.event_id,
                event.occurred_at.isoformat(),
                event.source,
                event.sequence,
                event.category.value,
                event.type.value,
                event.mode.value,
                event.outcome.value,
                event.trace_id,
                event.task_id,
                event.model_dump_json(),
            ),
        )
        cur = conn.execute("INSERT INTO stream_log (event_id) VALUES (?)", (event.event_id,))
        return int(cur.lastrowid or 0)

    def record(  # noqa: PLR0913 - mirrors make_event's keyword-only contract
        self,
        *,
        source: str,
        type: EventType,  # noqa: A002 - contract field name
        mode: TradingMode,
        summary: str,
        trace_id: str | None = None,
        parent_event_id: str | None = None,
        outcome: Outcome = Outcome.INFO,
        refs: EntityRefs | None = None,
        payload: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
    ) -> StoredEvent:
        """Append one event, allocating the per-source sequence atomically."""
        with self._write() as conn:
            event = make_event(
                source=source,
                sequence=self._next_sequence(conn, source),
                type=type,
                mode=mode,
                summary=summary,
                trace_id=trace_id,
                parent_event_id=parent_event_id,
                outcome=outcome,
                refs=refs,
                payload=payload,
                occurred_at=occurred_at,
            )
            return StoredEvent(self._insert(conn, event), event)

    def record_command(  # noqa: PLR0913 - keyword-only, one transaction
        self,
        *,
        source: str,
        mode: TradingMode,
        command: str,
        target: str | None,
        reason: str,
        summary: str,
        trace_id: str,
    ) -> StoredEvent:
        """Append the OPERATOR_COMMAND audit event and the command row together."""
        with self._write() as conn:
            event = make_event(
                source=source,
                sequence=self._next_sequence(conn, source),
                type=EventType.OPERATOR_COMMAND,
                mode=mode,
                summary=summary,
                trace_id=trace_id,
                payload={
                    "command": command,
                    "target": target,
                    "reason": reason,
                    "status": "RECORDED",
                },
            )
            stream_seq = self._insert(conn, event)
            conn.execute(
                "INSERT INTO commands (command_id, created_at, command, target, reason)"
                " VALUES (?,?,?,?,?)",
                (event.event_id, event.occurred_at.isoformat(), command, target, reason),
            )
            return StoredEvent(stream_seq, event)

    # --- reads ---------------------------------------------------------------

    def _rows(self, sql: str, params: tuple[Any, ...]) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params).fetchall())

    @staticmethod
    def _stored(row: sqlite3.Row) -> StoredEvent:
        return StoredEvent(
            int(row["stream_seq"]), EventEnvelope.model_validate(json.loads(row["envelope"]))
        )

    def stream_seq_of(self, event_id: str) -> int | None:
        rows = self._rows("SELECT stream_seq FROM stream_log WHERE event_id = ?", (event_id,))
        return int(rows[0]["stream_seq"]) if rows else None

    def latest_stream_seq(self) -> int:
        rows = self._rows("SELECT COALESCE(MAX(stream_seq), 0) AS s FROM stream_log", ())
        return int(rows[0]["s"])

    def events(
        self,
        *,
        after_stream_seq: int = 0,
        limit: int = 100,
        where: EventFilter | None = None,
    ) -> list[StoredEvent]:
        """Events in stream order (insertion order) after ``after_stream_seq``."""
        f = where or EventFilter()
        clauses = ["l.stream_seq > ?"]
        params: list[Any] = [after_stream_seq]
        for column, value in (
            ("source", f.source),
            ("type", f.type),
            ("category", f.category),
            ("outcome", f.outcome),
            ("trace_id", f.trace_id),
        ):
            if value is not None:
                clauses.append(f"e.{column} = ?")
                params.append(value)
        params.append(max(1, min(limit, MAX_PAGE)))
        # Column names come from the fixed tuple above; values are bound parameters.
        sql = (
            "SELECT l.stream_seq, e.envelope FROM stream_log l JOIN events e USING (event_id)"  # noqa: S608
            f" WHERE {' AND '.join(clauses)} ORDER BY l.stream_seq LIMIT ?"
        )
        return [self._stored(r) for r in self._rows(sql, tuple(params))]

    def commands(self, limit: int = 100) -> list[StoredCommand]:
        rows = self._rows(
            "SELECT command_id, created_at, command, target, reason FROM commands"
            " ORDER BY created_at DESC LIMIT ?",
            (max(1, min(limit, MAX_PAGE)),),
        )
        return [
            StoredCommand(r["command_id"], r["created_at"], r["command"], r["target"], r["reason"])
            for r in rows
        ]
