"""Shared append-only event-log schema used by every process database (ADR-0002).

Each process writes its own ``events`` table (``market.db`` <- P1,
``trading.db`` <- P2, ``control.db`` <- P3). UPDATE and DELETE are blocked by
triggers. ``source_sequence`` allocates the per-source monotonic ``sequence``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from growalgo.observability.events import EventEnvelope

EVENTS_DDL = """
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
CREATE TABLE IF NOT EXISTS source_sequence (
    source   TEXT PRIMARY KEY,
    next_seq INTEGER NOT NULL
);
"""


def open_writer(path: Path, schema: str) -> sqlite3.Connection:
    """Open (creating if needed) a single-writer WAL database with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    if new:
        path.chmod(0o600)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(schema)
    return conn


def open_reader(path: Path) -> sqlite3.Connection:
    """Read-only connection to another process's database (``mode=ro``)."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def next_sequence(conn: sqlite3.Connection, source: str) -> int:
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


def insert_event(
    conn: sqlite3.Connection, event: EventEnvelope, *, ignore_duplicate: bool = False
) -> bool:
    """Insert one envelope. Returns False if ``ignore_duplicate`` and it already existed."""
    verb = "INSERT OR IGNORE" if ignore_duplicate else "INSERT"
    cur = conn.execute(
        f"{verb} INTO events (event_id, occurred_at, source, sequence, category, type, mode,"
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
    return cur.rowcount > 0
