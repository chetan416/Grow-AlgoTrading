"""P1 housekeeping (ADR-0010): keep Parquet history in sync and take daily backups.

Runs inside P1 because P1 holds ``p1.lock``, the single-writer lock for
``market.db``, ``history/`` and ``backups/``.

- History sync: at start-up (catch up after a crash) and after any tick that
  accepted a file. A failed sync is retried next tick.
- Backups of ``market.db`` and ``control.db``: after any tick that accepted a
  file, and otherwise once per IST calendar day. Oldest beyond ``keep`` pruned.

Outcomes are events from ``market-scanner`` (``TASK_COMPLETED`` / ``TASK_FAILED``,
``payload.task`` = ``history_sync`` or ``backup``). A repeating failure is
reported once until it changes or clears, so the event log is not flooded.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from growalgo.domain.calendar import IST
from growalgo.observability.events import ErrorInfo, EventType, Outcome
from growalgo.storage.backup import BackupError, backup_database, prune_backups
from growalgo.storage.history import HistoryExporter
from growalgo.storage.market_db import MarketDB

log = logging.getLogger(__name__)

SOURCE = "market-scanner"
META_LAST_BACKUP_DAY = "last_backup_day"


class Housekeeping:
    def __init__(  # noqa: PLR0913 - wiring, keyword-only
        self,
        *,
        db: MarketDB,
        exporter: HistoryExporter,
        backup_dir: Path,
        databases: list[Path],
        keep: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._db = db
        self._exporter = exporter
        self._backup_dir = backup_dir
        self._databases = databases
        self._keep = keep
        self._clock = clock
        self._history_dirty = True  # catch up on start
        self._reported: dict[str, str] = {}  # task -> last failure message reported

    def run(self, *, accepted: bool) -> None:
        if accepted:
            self._history_dirty = True
        if self._history_dirty:
            self._sync_history()
        today = self._clock().astimezone(IST).date()
        if accepted or self._last_backup_day() != today:
            self._backup(today)

    # --- tasks -------------------------------------------------------------------------

    def _sync_history(self) -> None:
        try:
            result = self._exporter.sync(self._clock())
        except Exception as exc:  # noqa: BLE001 - any failure is reported, P1 keeps running
            self._failed("history_sync", "STORAGE", f"history sync failed: {exc}")
            return
        self._history_dirty = False
        self._cleared("history_sync")
        if result.changed:
            parts = [f"{m} ({n:,} bars)" for m, n in result.written]
            if result.corporate_actions is not None:
                parts.append(f"corporate actions ({result.corporate_actions:,} resolved)")
            self._db.emit(
                source=SOURCE,
                type=EventType.TASK_COMPLETED,
                outcome=Outcome.OK,
                summary=f"History updated: {', '.join(parts)}"[:500],
                payload={
                    "task": "history_sync",
                    "written": [{"month": m, "rows": n} for m, n in result.written],
                    "unchanged": result.unchanged,
                    "orphaned": list(result.orphaned),
                    "corporate_actions": result.corporate_actions,
                },
            )
        if result.ca_error:
            self._failed("corporate_actions", "CONFIG", result.ca_error)
        else:
            self._cleared("corporate_actions")
        if result.orphaned:
            self._failed(
                "history_orphans",
                "DATA",
                "Parquet months not in market.db (left in place, check backups): "
                + ", ".join(result.orphaned),
            )
        else:
            self._cleared("history_orphans")

    def _backup(self, today: date) -> None:
        done = []
        try:
            for src in self._databases:
                if not src.exists():
                    continue
                record = backup_database(src, self._backup_dir, self._clock())
                prune_backups(self._backup_dir, src.name, self._keep)
                done.append(record)
        except (BackupError, OSError) as exc:
            self._failed("backup", "STORAGE", f"backup failed: {exc}")
            return
        self._cleared("backup")
        self._db.set_meta(META_LAST_BACKUP_DAY, today.isoformat())
        if done:
            self._db.emit(
                source=SOURCE,
                type=EventType.TASK_COMPLETED,
                outcome=Outcome.OK,
                summary="Backup verified: "
                + ", ".join(f"{r.source} ({r.size / 1e6:.1f} MB)" for r in done),
                payload={
                    "task": "backup",
                    "backups": [
                        {
                            "source": r.source,
                            "file": r.path.name,
                            "size": r.size,
                            "sha256": r.sha256,
                        }
                        for r in done
                    ],
                    "keep": self._keep,
                },
            )

    # --- reporting ---------------------------------------------------------------------

    def _last_backup_day(self) -> date | None:
        value = self._db.meta(META_LAST_BACKUP_DAY)
        return date.fromisoformat(value) if value else None

    def _failed(self, task: str, category: str, message: str) -> None:
        log.error("%s: %s", task, message)
        if self._reported.get(task) == message:
            return
        self._reported[task] = message
        self._db.emit(
            source=SOURCE,
            type=EventType.TASK_FAILED,
            outcome=Outcome.ERROR,
            summary=message[:500],
            error=ErrorInfo(category=category, code=task.upper(), message=message[:1000]),
            payload={"task": task},
        )

    def _cleared(self, task: str) -> None:
        self._reported.pop(task, None)
