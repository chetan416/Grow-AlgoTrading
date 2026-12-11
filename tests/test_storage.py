"""M5: Parquet history, DuckDB reads, backups, restore, single-writer rules (ADR-0010).

Bars come from synthetic UDiFF fixtures ingested through the real M4 inbox,
so these tests exercise the same path as the owner's NSE files.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest

from bhav_fixtures import AFTER_CLOSE, CAL, TRADE_DAY, bhav, good_rows, name_for, row
from growalgo.domain.modes import TradingMode
from growalgo.marketdata.housekeeping import Housekeeping
from growalgo.marketdata.inbox import InboxPaths, InboxProcessor
from growalgo.marketdata.service import P1Service
from growalgo.observability.events import EventType, Outcome
from growalgo.storage import cli
from growalgo.storage.backup import (
    BackupError,
    backup_database,
    inspect_database,
    list_backups,
    prune_backups,
    restore_database,
    sidecar_path,
    verify_backup,
)
from growalgo.storage.eventlog import open_reader
from growalgo.storage.history import SCHEMA, HistoryExporter, HistoryReader
from growalgo.storage.locks import p1_lock
from growalgo.storage.market_db import MarketDB, MarketReader

NOV_DAY = date(2026, 11, 30)  # a Monday, previous month
NEXT_DAY = date(2026, 12, 10)


class Env:
    def __init__(self, tmp: Path) -> None:
        self.data = tmp
        self.paths = InboxPaths.under(tmp)
        self.paths.ensure()
        self.market = tmp / "market.db"
        self.db = MarketDB(self.market, TradingMode.RESEARCH)
        self.now = AFTER_CLOSE
        self.proc = InboxProcessor(
            self.db, self.paths, CAL, clock=lambda: self.now, wall=lambda: 4_000_000_000.0
        )
        self.history = tmp / "history"
        self.exporter = HistoryExporter(self.market, self.history)
        self.backups = tmp / "backups"

    def ingest(self, d: date, extra: list[str] | None = None) -> None:
        p = self.paths.inbox / name_for(d)
        p.write_bytes(bhav([*good_rows(120, d), *(extra or [])]))
        os.utime(p, (1_000_000_000, 1_000_000_000))
        [r] = self.proc.process_all()
        assert r.status == "ACCEPTED", r.detail

    def reader(self) -> HistoryReader:
        return HistoryReader(self.history, memory_limit_gb=0.5, temp_dir=self.data / "tmp")

    def events(self) -> list:  # type: ignore[type-arg]
        return [e for _, e in MarketReader(self.market).events_after(0)]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def _db_rows(market: Path) -> int:
    conn = open_reader(market)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM daily_bars").fetchone()[0])
    finally:
        conn.close()


# --- Parquet history -------------------------------------------------------------------


def test_sync_exports_exactly_what_market_db_holds(env: Env) -> None:
    jump = row("JUMPY", 130, 131, 129, 130, 100, d=TRADE_DAY)  # +30 %: flagged
    env.ingest(TRADE_DAY, [jump])
    result = env.exporter.sync()
    assert result.written == [("2026-12", 121)]
    assert env.exporter.verify() == []
    path = env.history / "daily_bars" / "year=2026" / "month=12" / "bars.parquet"
    assert path.exists()
    assert pq.ParquetFile(path).schema_arrow == SCHEMA
    for p in (path, env.history / "manifest.json"):
        assert (p.stat().st_mode & 0o777) == 0o600
    for d in (env.history, path.parent.parent, path.parent):
        assert (d.stat().st_mode & 0o777) == 0o700

    reader = env.reader()
    try:
        table = reader.bars(TRADE_DAY, TRADE_DAY)
        assert table.num_rows == _db_rows(env.market) == 121
        assert table.schema == SCHEMA
        [bar] = reader.bars(TRADE_DAY, TRADE_DAY, symbols=["JUMPY"]).to_pylist()
        assert bar["close"] == 130 and bar["flags"] == "bar.price_jump"
        assert reader.trading_dates() == [TRADE_DAY]
    finally:
        reader.close()


def test_sync_is_idempotent_and_rewrites_only_changed_months(env: Env) -> None:
    env.ingest(NOV_DAY)
    env.ingest(TRADE_DAY)
    first = env.exporter.sync()
    assert [m for m, _ in first.written] == ["2026-11", "2026-12"]
    assert env.exporter.sync().written == []  # nothing changed

    nov = env.history / "daily_bars" / "year=2026" / "month=11" / "bars.parquet"
    nov_mtime = nov.stat().st_mtime_ns
    env.now = AFTER_CLOSE + timedelta(days=1)
    env.ingest(NEXT_DAY)
    again = env.exporter.sync()
    assert again.written == [("2026-12", 240)] and again.unchanged == 1
    assert nov.stat().st_mtime_ns == nov_mtime
    assert env.exporter.verify() == []


def test_crash_before_manifest_update_is_repaired(env: Env) -> None:
    env.ingest(TRADE_DAY)
    env.exporter.sync()
    (env.history / "manifest.json").unlink()  # as if P1 died after os.replace(parquet)
    assert "2026-12: not exported yet" in env.exporter.verify()
    assert env.exporter.sync().written == [("2026-12", 120)]
    assert env.exporter.verify() == []


def test_tampered_parquet_is_detected_and_rebuilt(env: Env) -> None:
    env.ingest(TRADE_DAY)
    env.exporter.sync()
    path = env.history / "daily_bars" / "year=2026" / "month=12" / "bars.parquet"
    path.write_bytes(path.read_bytes() + b"x")
    assert any("checksum" in p for p in env.exporter.verify())
    assert env.exporter.sync().written == [("2026-12", 120)]
    assert env.exporter.verify() == []


def test_orphaned_partition_is_reported_not_deleted(env: Env) -> None:
    env.ingest(TRADE_DAY)
    env.exporter.sync()
    orphan = env.history / "daily_bars" / "year=2025" / "month=01" / "bars.parquet"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"old data")
    assert env.exporter.sync().orphaned == ["2025-01"]
    assert orphan.exists()
    assert any("orphaned" in p for p in env.exporter.verify())


def test_reader_filters_and_empty_history(env: Env) -> None:
    reader = env.reader()
    try:
        assert reader.bars(TRADE_DAY, TRADE_DAY).num_rows == 0  # no files yet
        assert reader.trading_dates() == []
    finally:
        reader.close()
    env.ingest(NOV_DAY, [row("BEONLY", 10, 11, 9, 10, 10, d=NOV_DAY, series="BE")])
    env.ingest(TRADE_DAY)
    env.exporter.sync()
    reader = env.reader()
    try:
        assert reader.bars(NOV_DAY, NOV_DAY, symbols=["SYM0001"]).num_rows == 1
        assert reader.bars(NOV_DAY, NOV_DAY, series=["BE"]).column("symbol").to_pylist() == [
            "BEONLY"
        ]
        both = reader.bars(NOV_DAY, TRADE_DAY, symbols=["SYM0001"])
        assert both.column("trade_date").to_pylist() == [NOV_DAY, TRADE_DAY]
        with pytest.raises(ValueError, match="start"):
            reader.bars(TRADE_DAY, NOV_DAY)
    finally:
        reader.close()


def test_reader_memory_cap_cannot_be_raised(env: Env) -> None:
    reader = env.reader()
    try:
        assert reader.memory_limit().startswith(("476", "500", "0.5"))  # 0.5 GB, DuckDB units
        with pytest.raises(duckdb.Error):
            reader._conn.execute("SET memory_limit = '8GB'")
    finally:
        reader.close()


def test_reader_symbols_are_parameters_not_sql(env: Env) -> None:
    env.ingest(TRADE_DAY)
    env.exporter.sync()
    reader = env.reader()
    try:
        hostile = ["SYM0001') OR 1=1 --"]
        assert reader.bars(TRADE_DAY, TRADE_DAY, symbols=hostile).num_rows == 0
    finally:
        reader.close()


# --- backups ---------------------------------------------------------------------------


def test_backup_of_live_wal_database_includes_uncheckpointed_writes(env: Env) -> None:
    env.ingest(TRADE_DAY)
    assert Path(f"{env.market}-wal").stat().st_size > 0  # data still in the WAL
    record = backup_database(env.market, env.backups, AFTER_CLOSE)
    assert record.tables["daily_bars"] == 120
    assert record.schema_version == "1"
    assert (record.path.stat().st_mode & 0o777) == 0o600
    assert (env.backups.stat().st_mode & 0o777) == 0o700
    assert json.loads(sidecar_path(record.path).read_text())["sha256"] == record.sha256
    assert verify_backup(record.path) == []


def test_damaged_backup_fails_restore_test(env: Env) -> None:
    env.ingest(TRADE_DAY)
    record = backup_database(env.market, env.backups, AFTER_CLOSE)
    data = bytearray(record.path.read_bytes())
    data[5000] ^= 0xFF
    record.path.write_bytes(bytes(data))
    assert any("checksum" in p for p in verify_backup(record.path))


def test_prune_keeps_newest(env: Env) -> None:
    for i in range(5):
        backup_database(env.market, env.backups, AFTER_CLOSE + timedelta(hours=i))
    removed = prune_backups(env.backups, "market.db", keep=2)
    assert len(removed) == 6  # 3 backups + 3 sidecars
    kept = list_backups(env.backups, "market.db")
    assert [r.created_at.hour for r in kept] == [
        (AFTER_CLOSE + timedelta(hours=h)).astimezone(UTC).hour for h in (3, 4)
    ]


def test_same_second_backups_do_not_collide(env: Env) -> None:
    a = backup_database(env.market, env.backups, AFTER_CLOSE)
    b = backup_database(env.market, env.backups, AFTER_CLOSE)
    assert a.path != b.path
    assert len(list_backups(env.backups, "market.db")) == 2


def test_restore_round_trip_moves_old_files_aside(env: Env) -> None:
    env.ingest(TRADE_DAY)
    record = backup_database(env.market, env.backups, AFTER_CLOSE)
    env.db.close()  # P1 stopped
    # Disaster: the database is replaced by garbage, with a stale WAL beside it.
    env.market.write_bytes(b"not a database")
    Path(f"{env.market}-wal").write_bytes(b"stale wal")
    result = restore_database(record.path, env.market, AFTER_CLOSE)
    assert {p.name for p in result.moved_aside} == {
        "market.db.replaced-20261209T143000Z",
        "market.db-wal.replaced-20261209T143000Z",
    }
    assert not Path(f"{env.market}-wal").exists()
    assert inspect_database(env.market).tables["daily_bars"] == 120
    db = MarketDB(env.market, TradingMode.RESEARCH)  # the owner can reopen it for writing
    try:
        assert db.latest_trade_date() == TRADE_DAY
    finally:
        db.close()


def test_restore_refuses_while_database_is_open(env: Env) -> None:
    record = backup_database(env.market, env.backups, AFTER_CLOSE)
    # env.db (the writer) is still open in this process; lsof must see it.
    with pytest.raises(BackupError, match="open by"):
        restore_database(record.path, env.market)
    assert inspect_database(record.path).integrity == "ok"


def test_restore_refuses_wrong_target_and_bad_backup(env: Env, tmp_path: Path) -> None:
    record = backup_database(env.market, env.backups, AFTER_CLOSE)
    with pytest.raises(BackupError, match=r"not control\.db"):
        restore_database(record.path, tmp_path / "elsewhere" / "control.db")
    record.path.write_bytes(b"x")
    with pytest.raises(BackupError, match="verification"):
        restore_database(record.path, tmp_path / "elsewhere" / "market.db")


# --- single writer ---------------------------------------------------------------------


def test_readers_cannot_write(env: Env) -> None:
    conn = open_reader(env.market)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("INSERT INTO meta (key, value) VALUES ('x', 'y')")
    finally:
        conn.close()


def test_p1_lock_excludes_second_writer(tmp_path: Path) -> None:
    first = p1_lock(tmp_path)
    assert first.acquire()
    try:
        assert not p1_lock(tmp_path).acquire()
    finally:
        first.release()
    second = p1_lock(tmp_path)
    assert second.acquire()  # released locks never go stale
    second.release()


def test_cli_writing_commands_refuse_while_p1_runs(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = p1_lock(env.data)
    assert lock.acquire()
    try:
        assert cli.main(["--data-dir", str(env.data), "backup"]) == 1
        assert cli.main(["--data-dir", str(env.data), "sync-history"]) == 1
        assert "P1 is running" in capsys.readouterr().out
        assert not env.backups.exists()
    finally:
        lock.release()


def test_cli_read_commands_and_dry_run_restore(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.ingest(TRADE_DAY)
    env.db.close()
    d = str(env.data)
    assert cli.main(["--data-dir", d, "sync-history"]) == 0
    assert cli.main(["--data-dir", d, "backup"]) == 0
    assert cli.main(["--data-dir", d, "verify"]) == 0
    assert cli.main(["--data-dir", d, "query", "sym0001"]) == 0
    assert cli.main(["--data-dir", d, "status"]) == 0
    out = capsys.readouterr().out
    assert "1 bar(s) for SYM0001" in out and "all checks passed" in out
    [backup] = list_backups(env.backups, "market.db")
    assert cli.main(["--data-dir", d, "restore", str(backup.path)]) == 2  # dry run
    assert "Dry run" in capsys.readouterr().out


# --- P1 housekeeping -------------------------------------------------------------------


def _service(env: Env, backup_dir: Path | None = None) -> P1Service:
    hk = Housekeeping(
        db=env.db,
        exporter=env.exporter,
        backup_dir=backup_dir or env.backups,
        databases=[env.market, env.data / "control.db"],
        keep=3,
        clock=lambda: env.now,
    )
    return P1Service(
        db=env.db,
        processor=env.proc,
        calendar=CAL,
        control_db=env.data / "control.db",
        clock=lambda: env.now,
        housekeeping=hk,
    )


def _drop(env: Env, d: date) -> None:
    p = env.paths.inbox / name_for(d)
    p.write_bytes(bhav(good_rows(120, d)))
    os.utime(p, (1_000_000_000, 1_000_000_000))


def _tasks(env: Env, task: str) -> list:  # type: ignore[type-arg]
    return [e for e in env.events() if e.payload.get("task") == task]


def test_p1_syncs_history_and_backs_up_after_accepting_a_file(env: Env) -> None:
    svc = _service(env)
    svc.tick()  # nothing to ingest: daily backup only
    assert len(list_backups(env.backups, "market.db")) == 1
    svc.tick()  # same day, nothing new: no second backup
    assert len(list_backups(env.backups, "market.db")) == 1

    _drop(env, TRADE_DAY)
    svc.tick()
    assert env.exporter.verify() == []
    backups = list_backups(env.backups, "market.db")
    assert len(backups) == 2 and backups[-1].tables["daily_bars"] == 120
    [done] = [e for e in _tasks(env, "history_sync") if e.type is EventType.TASK_COMPLETED]
    assert "2026-12 (120 bars)" in done.summary


def test_p1_backup_failure_is_reported_once_and_p1_keeps_running(env: Env) -> None:
    blocker = env.data / "not-a-dir"
    blocker.write_text("x")
    svc = _service(env, backup_dir=blocker / "backups")
    svc.tick()
    svc.tick()
    failed = [e for e in _tasks(env, "backup") if e.type is EventType.TASK_FAILED]
    assert len(failed) == 1 and failed[0].outcome is Outcome.ERROR
    _drop(env, TRADE_DAY)
    [r] = svc.tick()  # ingestion is unaffected by the backup problem
    assert r.status == "ACCEPTED"


def test_ignored_inbox_folder_is_reported_once(env: Env) -> None:
    (env.paths.inbox / "Reports-Daily-Multiple").mkdir()
    svc = _service(env)
    svc.tick()
    svc.tick()
    notes = [e for e in env.events() if e.payload.get("rule_id") == "inbox.folder_ignored"]
    assert len(notes) == 1 and "Reports-Daily-Multiple" in notes[0].summary
    hb = MarketReader(env.market).heartbeats()["market-scanner"]
    assert "1 folder(s) in inbox ignored" in hb.detail


def test_history_sync_runs_while_scanner_paused(env: Env) -> None:
    env.ingest(TRADE_DAY)  # ingested before the pause, never exported
    env.db.set_meta("paused.market-scanner", "1")
    _service(env).tick()
    assert env.exporter.verify() == []


def test_backup_now_is_utc_stamped(env: Env) -> None:
    record = backup_database(env.market, env.backups, datetime(2026, 12, 9, 20, 0, tzinfo=UTC))
    assert record.path.name == "market-20261209T200000Z.db"
