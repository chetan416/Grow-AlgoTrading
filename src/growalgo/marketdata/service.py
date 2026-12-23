"""P1 market-data process loop (ADR-0001): inbox ingestion, staleness, heartbeats.

Each ``tick``:

1. Apply new operator commands addressed to P1's services (pause/resume of the
   market-scanner), read from ``control.db`` read-only. P1 records each applied
   command in its own ``market.db`` and emits an ``OPERATOR_COMMAND`` outcome
   event linked to the operator's request (same trace).
2. Unless paused, ingest everything waiting in the inbox.
3. Report folders in the inbox once each (P1 reads only top-level files).
4. Check freshness: emit ``FEED_STALE`` once when the latest expected trading
   day's file is missing, and ``FEED_RECOVERED`` when it arrives.
5. Housekeeping (ADR-0010): Parquet history sync and daily backups. Runs even
   while the scanner is paused; pausing stops inbox scanning only.
6. Write heartbeats for market-scanner and data-validator.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from growalgo.domain.calendar import NseCalendar
from growalgo.marketdata.housekeeping import Housekeeping
from growalgo.marketdata.inbox import SCANNER, VALIDATOR, InboxProcessor, IngestResult
from growalgo.observability.events import ErrorInfo, EventType, Outcome
from growalgo.storage.eventlog import open_reader
from growalgo.storage.market_db import MarketDB

log = logging.getLogger(__name__)

P1_SERVICES = (SCANNER, VALIDATOR)
PAUSE_COMMANDS = {"PAUSE_SERVICE": True, "RESUME_SERVICE": False}
META_PAUSED = "paused.market-scanner"
META_STALE_FOR = "stale_reported_for"
META_IGNORED_FOLDERS = "ignored_folders_reported"


@dataclass(frozen=True, slots=True)
class PendingCommand:
    command_id: str
    command: str
    target: str
    reason: str
    trace_id: str | None


def read_commands(control_db: Path, applied: Callable[[str], bool]) -> list[PendingCommand]:
    """Commands for P1's services not yet applied, oldest first. Read-only access."""
    if not control_db.exists():
        return []
    try:
        conn = open_reader(control_db)
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            "SELECT c.command_id, c.command, c.target, c.reason, e.envelope FROM commands c"
            " JOIN events e ON e.event_id = c.command_id"
            " WHERE c.target IN (?, ?) ORDER BY c.created_at, c.command_id",
            P1_SERVICES,
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    out = []
    for r in rows:
        if applied(r["command_id"]):
            continue
        trace = json.loads(r["envelope"]).get("trace_id")
        out.append(PendingCommand(r["command_id"], r["command"], r["target"], r["reason"], trace))
    return out


class P1Service:
    def __init__(  # noqa: PLR0913 - wiring, keyword-only
        self,
        *,
        db: MarketDB,
        processor: InboxProcessor,
        calendar: NseCalendar,
        control_db: Path,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        pid: int | None = None,
        housekeeping: Housekeeping | None = None,
    ) -> None:
        self._db = db
        self._processor = processor
        self._cal = calendar
        self._control_db = control_db
        self._clock = clock
        self._pid = pid if pid is not None else os.getpid()
        self._last_result: IngestResult | None = None
        self._housekeeping = housekeeping
        self._ignored: list[str] = []

    @property
    def paused(self) -> bool:
        return self._db.meta(META_PAUSED) == "1"

    def start(self) -> None:
        self._db.emit(
            source=SCANNER,
            type=EventType.SERVICE_STARTED,
            outcome=Outcome.OK,
            summary=f"Market data process (P1) started, pid {self._pid}",
            payload={"process": "P1_MARKET_DATA", "pid": self._pid, "paused": self.paused},
        )
        self._heartbeats()

    def stop(self) -> None:
        self._db.emit(
            source=SCANNER,
            type=EventType.SERVICE_STOPPED,
            summary="Market data process (P1) stopped",
            payload={"process": "P1_MARKET_DATA", "pid": self._pid},
        )
        now = self._clock()
        for s in P1_SERVICES:
            self._db.heartbeat(s, "STOPPED", "P1 stopped", self._pid, now)

    def tick(self) -> list[IngestResult]:
        self._apply_commands()
        results: list[IngestResult] = []
        if not self.paused:
            results = self._processor.process_all()
            if results:
                self._last_result = results[-1]
            self._report_ignored_folders()
        self._check_freshness()
        if self._housekeeping is not None:
            self._housekeeping.run(accepted=any(r.status == "ACCEPTED" for r in results))
        self._heartbeats()
        return results

    # --- steps -----------------------------------------------------------------------

    def _apply_commands(self) -> None:
        for c in read_commands(self._control_db, self._db.command_applied):
            now = self._clock()
            pause = PAUSE_COMMANDS.get(c.command)
            ok = c.target == SCANNER and pause is not None
            with self._db.transaction() as tx:
                if ok:
                    # meta is not append-only; it holds current state.
                    tx._conn.execute(
                        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key)"
                        " DO UPDATE SET value = excluded.value",
                        (META_PAUSED, "1" if pause else "0"),
                    )
                tx.mark_command(c.command_id, "APPLIED" if ok else "REFUSED", now)
                tx.emit(
                    source=c.target,
                    type=EventType.OPERATOR_COMMAND,
                    outcome=Outcome.OK if ok else Outcome.REJECTED,
                    summary=(
                        f"{c.command} applied to {c.target}"
                        if ok
                        else f"{c.command} refused: {c.target} cannot be paused"
                    ),
                    trace_id=c.trace_id,
                    parent_event_id=c.command_id,
                    payload={"command": c.command, "target": c.target, "reason": c.reason},
                )
            log.info("command %s %s", c.command, "applied" if ok else "refused")

    def _report_ignored_folders(self) -> None:
        self._ignored = self._processor.ignored_folders()
        reported = set(json.loads(self._db.meta(META_IGNORED_FOLDERS) or "[]"))
        new = [f for f in self._ignored if f not in reported]
        for name in new:
            self._db.emit(
                source=SCANNER,
                type=EventType.DATA_REJECTED,
                outcome=Outcome.INFO,
                summary=(
                    f"Ignored folder '{name}' in the inbox: P1 reads only bhavcopy files"
                    " placed directly in data/inbox"
                )[:500],
                payload={"folder": name, "rule_id": "inbox.folder_ignored"},
            )
        if new or reported - set(self._ignored):
            # Remember only folders still present, so a re-added folder is reported again.
            self._db.set_meta(META_IGNORED_FOLDERS, json.dumps(sorted(self._ignored)))

    def _check_freshness(self) -> None:
        now = self._clock()
        expected = self._cal.expected_latest(now)
        latest = self._db.latest_trade_date()
        reported = self._db.meta(META_STALE_FOR)
        if latest is not None and latest >= expected:
            if reported:
                self._db.emit(
                    source=SCANNER,
                    type=EventType.FEED_RECOVERED,
                    outcome=Outcome.OK,
                    summary=f"Daily data is current again (latest {latest.isoformat()})",
                    payload={"latest": latest.isoformat(), "expected": expected.isoformat()},
                )
                self._db.set_meta(META_STALE_FOR, "")
            return
        if reported == expected.isoformat():
            return
        note = (
            ""
            if self._cal.is_verified(expected.year)
            else " (or a holiday missing from the calendar)"
        )
        summary = (
            f"No bhavcopy for {expected.isoformat()} yet{note}: download it from NSE"
            " and drop it into data/inbox"
        )
        self._db.emit(
            source=SCANNER,
            type=EventType.FEED_STALE,
            # Before any data exists this is a setup reminder; afterwards, a real gap.
            outcome=Outcome.ERROR if latest else Outcome.INFO,
            error=(
                ErrorInfo(category="DATA", code="FEED_STALE", message=summary[:1000])
                if latest
                else None
            ),
            summary=summary,
            payload={
                "expected": expected.isoformat(),
                "latest": latest.isoformat() if latest else None,
                "calendar_verified": self._cal.is_verified(expected.year),
            },
        )
        self._db.set_meta(META_STALE_FOR, expected.isoformat())

    def _heartbeats(self) -> None:
        now = self._clock()
        latest: date | None = self._db.latest_trade_date()
        scan_detail = (
            "Paused by operator; inbox not scanned"
            if self.paused
            else f"Watching inbox; latest data {latest.isoformat() if latest else 'none yet'}"
        )
        if self._ignored and not self.paused:
            scan_detail += f"; {len(self._ignored)} folder(s) in inbox ignored"
        self._db.heartbeat(
            SCANNER, "PAUSED" if self.paused else "RUNNING", scan_detail, self._pid, now
        )
        r = self._last_result
        val_detail = f"Last file {r.file_name}: {r.status}" if r else "Waiting for files"
        self._db.heartbeat(VALIDATOR, "RUNNING", val_detail, self._pid, now)
