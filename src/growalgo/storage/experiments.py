"""Trial registry: every backtest run, recorded and never edited (M8_PLAN §3.5, D2).

Implements ``backtest.trials.TrialSink``.

``data/experiments.db`` is an append-only SQLite file, written only by the
batch process that runs backtests. Triggers refuse UPDATE and DELETE, the same
pattern as the event logs (ADR-0002).

Why it exists: the Deflated Sharpe Ratio needs the true number of trials. A
failed run that is forgotten makes the survivor look better than it is, so every
run is written before its result is looked at, and ``trial_count`` counts every
version of a strategy (bumping the version does not reset it).

Holdout lock: the holdout segment may be run once per *evaluation set* (for
example ``tf1@1.0.0``, ``vb1@1.0.0`` or ``tf1@1.0.0+vb1@1.0.0``). The claim is
written **before** the run, so a crash or an unwelcome result does not give a
second look. A new version is a new set and may claim again; its trial count
still includes every earlier version.

Everything recorded is simulated (``run_kind = 'BACKTEST'``, ``simulated = 1``),
enforced by CHECK constraints.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import sqlite3
import subprocess
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from growalgo.backtest.trials import (
    SEGMENTS,
    HoldoutAlreadyUsedError,
    RunContext,
    evaluation_set,
)
from growalgo.storage.eventlog import open_writer
from growalgo.strategies.base import StrategyIdentity

SCHEMA_VERSION = "1"

DDL = f"""
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trials (
    trial_id            INTEGER PRIMARY KEY,
    recorded_at         TEXT NOT NULL,
    evaluation_set      TEXT NOT NULL,
    identities          TEXT NOT NULL,
    params              TEXT NOT NULL,
    segment             TEXT NOT NULL CHECK (segment IN ({", ".join(f"'{s}'" for s in SEGMENTS)})),
    first_date          TEXT NOT NULL,
    last_date           TEXT NOT NULL,
    dataset_fingerprint TEXT NOT NULL,
    cost_version        TEXT NOT NULL,
    code_version        TEXT NOT NULL,
    seed                INTEGER,
    metrics             TEXT NOT NULL,
    note                TEXT NOT NULL DEFAULT '',
    run_kind            TEXT NOT NULL CHECK (run_kind = 'BACKTEST'),
    simulated           INTEGER NOT NULL CHECK (simulated = 1)
);
CREATE TABLE IF NOT EXISTS trial_strategies (
    trial_id    INTEGER NOT NULL REFERENCES trials (trial_id),
    strategy_id TEXT NOT NULL,
    PRIMARY KEY (trial_id, strategy_id)
);
CREATE TABLE IF NOT EXISTS holdout_claims (
    evaluation_set      TEXT PRIMARY KEY,
    claimed_at          TEXT NOT NULL,
    dataset_fingerprint TEXT NOT NULL,
    code_version        TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trials_no_update BEFORE UPDATE ON trials
    BEGIN SELECT RAISE(ABORT, 'trials are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trials_no_delete BEFORE DELETE ON trials
    BEGIN SELECT RAISE(ABORT, 'trials are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trial_strategies_no_update BEFORE UPDATE ON trial_strategies
    BEGIN SELECT RAISE(ABORT, 'trials are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trial_strategies_no_delete BEFORE DELETE ON trial_strategies
    BEGIN SELECT RAISE(ABORT, 'trials are append-only'); END;
CREATE TRIGGER IF NOT EXISTS holdout_no_update BEFORE UPDATE ON holdout_claims
    BEGIN SELECT RAISE(ABORT, 'holdout claims are permanent'); END;
CREATE TRIGGER IF NOT EXISTS holdout_no_delete BEFORE DELETE ON holdout_claims
    BEGIN SELECT RAISE(ABORT, 'holdout claims are permanent'); END;
"""


def code_version(repo: Path) -> str:
    """Git commit of the code, with ``-dirty`` when there are uncommitted changes."""
    git = shutil.which("git")
    if git is None:
        return "unknown"
    try:
        head = subprocess.run(  # noqa: S603 - fixed arguments, resolved git
            [git, "rev-parse", "--short=12", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(  # noqa: S603 - fixed arguments, resolved git
            [git, "status", "--porcelain", "--untracked-files=no"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head}-dirty" if dirty else head


def _json(value: object) -> str:
    def default(o: object) -> Any:
        if dataclasses.is_dataclass(o) and not isinstance(o, type):
            return dataclasses.asdict(o)
        if isinstance(o, np.ndarray):
            return None  # series are not stored; metrics only
        if isinstance(o, np.generic):
            return o.item()
        raise TypeError(f"cannot record {type(o).__name__}")

    return json.dumps(value, default=default, sort_keys=True, separators=(",", ":"))


class TrialRegistry:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn = open_writer(path, DDL)
        self._conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
            (SCHEMA_VERSION,),
        )

    def close(self) -> None:
        self._conn.close()

    def record(  # noqa: PLR0913 - one row of the registry
        self,
        *,
        identities: Sequence[StrategyIdentity],
        params: Mapping[str, object],
        segment: str,
        dates: tuple[str, str],
        context: RunContext,
        metrics: object,
        seed: int | None = None,
        note: str = "",
    ) -> int:
        if segment not in SEGMENTS:
            raise ValueError(f"unknown segment {segment!r}")
        with self._conn:
            self._conn.execute("BEGIN")
            cur = self._conn.execute(
                "INSERT INTO trials (recorded_at, evaluation_set, identities, params, segment,"
                " first_date, last_date, dataset_fingerprint, cost_version, code_version, seed,"
                " metrics, note, run_kind, simulated)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'BACKTEST', 1)",
                (
                    _now(),
                    evaluation_set(identities),
                    _json([dataclasses.asdict(i) for i in identities]),
                    _json(dict(params)),
                    segment,
                    dates[0],
                    dates[1],
                    context.dataset_fingerprint,
                    context.cost_version,
                    context.code_version,
                    seed,
                    _json(metrics),
                    note,
                ),
            )
            trial_id = int(cur.lastrowid or 0)
            self._conn.executemany(
                "INSERT OR IGNORE INTO trial_strategies (trial_id, strategy_id) VALUES (?, ?)",
                [(trial_id, i.strategy_id) for i in identities],
            )
            self._conn.execute("COMMIT")
        return trial_id

    def trial_count(self, strategy_id: str, segments: Sequence[str] = ("discovery",)) -> int:
        """Trials that included ``strategy_id``, every version, in the given segments.
        The DSR's N. Holdout and benchmark runs are not selection trials."""
        total = 0
        for segment in segments:
            row = self._conn.execute(
                "SELECT count(*) FROM trials t JOIN trial_strategies s USING (trial_id)"
                " WHERE s.strategy_id = ? AND t.segment = ?",
                (strategy_id, segment),
            ).fetchone()
            total += int(row[0])
        return total

    def trials(self, evaluation: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM trials"
        args: tuple[str, ...] = ()
        if evaluation is not None:
            sql, args = sql + " WHERE evaluation_set = ?", (evaluation,)
        rows = self._conn.execute(sql + " ORDER BY trial_id", args).fetchall()
        return [dict(r) for r in rows]

    def claim_holdout(self, identities: Sequence[StrategyIdentity], context: RunContext) -> str:
        """Record the one permitted holdout access. Call it before running the holdout."""
        key = evaluation_set(identities)
        try:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO holdout_claims VALUES (?, ?, ?, ?)",
                    (key, _now(), context.dataset_fingerprint, context.code_version),
                )
        except sqlite3.IntegrityError:
            row = self._conn.execute(
                "SELECT claimed_at FROM holdout_claims WHERE evaluation_set = ?", (key,)
            ).fetchone()
            raise HoldoutAlreadyUsedError(
                f"the holdout of {key} was already run at {row[0]}; a new strategy version"
                " is needed for another look"
            ) from None
        return key

    def holdout_claimed(self, identities: Sequence[StrategyIdentity]) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM holdout_claims WHERE evaluation_set = ?",
            (evaluation_set(identities),),
        ).fetchone()
        return row is not None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
