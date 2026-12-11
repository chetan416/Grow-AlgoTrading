"""``uv run quantpilot-data``: inspect, verify, back up and restore stored data (ADR-0010).

Read-only (safe while P1 runs):
    status          history coverage and latest backups
    verify          history matches market.db; latest backup of each database restores
    query           print bars for a symbol and date range (DuckDB, memory-capped)

Writing (need data/p1.lock, so P1 must be stopped; P1 does the first two itself):
    sync-history    rebuild changed Parquet months from market.db
    backup          back up market.db and control.db now
    restore FILE    install a verified backup (offline; current files moved aside)
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from growalgo.config.settings import Settings
from growalgo.storage.backup import (
    BackupError,
    backup_database,
    list_backups,
    load_record,
    prune_backups,
    restore_database,
    verify_backup,
)
from growalgo.storage.history import HistoryExporter, HistoryReader
from growalgo.storage.locks import p1_lock

DATABASES = ("market.db", "control.db")


def _say(text: str = "") -> None:
    sys.stdout.write(text + "\n")


class _Ctx:
    def __init__(self, data_dir: Path, settings: Settings) -> None:
        self.data_dir = data_dir
        self.settings = settings
        self.history_dir = data_dir / "history"
        self.backup_dir = settings.backup_dir or data_dir / "backups"  # data_dir may be overridden
        self.exporter = HistoryExporter(data_dir / "market.db", self.history_dir)

    def reader(self) -> HistoryReader:
        return HistoryReader(
            self.history_dir,
            memory_limit_gb=self.settings.duckdb_memory_limit_gb,
            temp_dir=self.data_dir / "tmp" / "duckdb",
        )


def _status(ctx: _Ctx) -> int:
    parts = ctx.exporter.manifest().get("partitions", {})
    rows = sum(int(p["rows"]) for p in parts.values())
    _say(f"History: {len(parts)} month(s), {rows:,} bars in {ctx.history_dir}")
    reader = ctx.reader()
    try:
        dates = reader.trading_dates()
    finally:
        reader.close()
    if dates:
        _say(f"  trading days: {len(dates)} ({dates[0]} to {dates[-1]})")
    problems = ctx.exporter.verify()
    _say(f"  in sync with market.db: {'yes' if not problems else f'NO ({len(problems)} issue(s))'}")
    _say(f"Backups in {ctx.backup_dir}:")
    for name in DATABASES:
        found = list_backups(ctx.backup_dir, name)
        if found:
            last = found[-1]
            _say(f"  {name}: {len(found)} kept, latest {last.path.name} ({last.size / 1e6:.1f} MB)")
        else:
            _say(f"  {name}: none yet")
    return 0


def _verify(ctx: _Ctx, all_backups: bool) -> int:
    problems = [f"history: {p}" for p in ctx.exporter.verify()]
    for name in DATABASES:
        found = list_backups(ctx.backup_dir, name)
        for record in found if all_backups else found[-1:]:
            issues = verify_backup(record.path)
            problems.extend(issues)
            _say(f"{'FAIL' if issues else 'ok  '} restore test {record.path.name}")
    for p in problems:
        _say(f"PROBLEM {p}")
    _say("all checks passed" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


def _query(ctx: _Ctx, symbol: str, start: date, end: date, limit: int) -> int:
    reader = ctx.reader()
    try:
        table = reader.bars(start, end, symbols=[symbol.upper()])
    finally:
        reader.close()
    _say(f"{table.num_rows} bar(s) for {symbol.upper()} {start}..{end}")
    for row in table.slice(0, limit).to_pylist():
        flags = f"  flags={row['flags']}" if row["flags"] else ""
        _say(
            f"{row['trade_date']} {row['series']} O {row['open']} H {row['high']}"
            f" L {row['low']} C {row['close']} V {row['volume']}{flags}"
        )
    return 0


def _locked(ctx: _Ctx, action: str) -> int:
    lock = p1_lock(ctx.data_dir)
    if not lock.acquire():
        _say("P1 is running (data/p1.lock is held). Stop it first: P1 already syncs history")
        _say("and takes backups automatically; restore must never run while it is up.")
        return 1
    with lock:
        if action == "sync-history":
            result = ctx.exporter.sync()
            for month, n in result.written:
                _say(f"wrote {month}: {n:,} bars")
            _say(f"{result.unchanged} month(s) unchanged")
            for month in result.orphaned:
                _say(f"WARNING orphaned partition {month} (not in market.db; left in place)")
            return 0
        for name in DATABASES:
            src = ctx.data_dir / name
            if not src.exists():
                _say(f"skip {name}: not found")
                continue
            record = backup_database(src, ctx.backup_dir)
            prune_backups(ctx.backup_dir, name, ctx.settings.backup_keep)
            _say(f"backed up {name} -> {record.path} ({record.size / 1e6:.1f} MB, integrity ok)")
        return 0


def _restore(ctx: _Ctx, backup: Path, yes: bool) -> int:
    record = load_record(backup)
    target = ctx.data_dir / record.source
    _say(f"Restore {backup.name} (taken {record.created_at:%Y-%m-%d %H:%M} UTC) -> {target}")
    _say("The current file and its -wal/-shm are moved aside as *.replaced-<time>, not deleted.")
    if not yes:
        _say("Dry run. Re-run with --yes to restore.")
        return 2
    lock = p1_lock(ctx.data_dir)
    if not lock.acquire():
        _say("refused: P1 is running (data/p1.lock is held). Stop P1 and P3 first.")
        return 1
    with lock:
        result = restore_database(backup, target)
    for p in result.moved_aside:
        _say(f"moved aside: {p}")
    _say(f"restored {target}. Start P1, then run: uv run quantpilot-data verify")
    return 0


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0911 - one return per command
    settings = Settings()
    parser = argparse.ArgumentParser(prog="quantpilot-data", description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    v = sub.add_parser("verify")
    v.add_argument("--all-backups", action="store_true", help="restore-test every backup")
    q = sub.add_parser("query")
    q.add_argument("symbol")
    q.add_argument("--start", type=date.fromisoformat, default=date(2000, 1, 1))
    q.add_argument("--end", type=date.fromisoformat, default=date(2100, 1, 1))
    q.add_argument("--limit", type=int, default=30)
    sub.add_parser("sync-history")
    sub.add_parser("backup")
    r = sub.add_parser("restore")
    r.add_argument("backup", type=Path)
    r.add_argument("--yes", action="store_true", help="actually restore (default: dry run)")
    args = parser.parse_args(argv)

    ctx = _Ctx(args.data_dir, settings)
    try:
        match args.cmd:
            case "status":
                return _status(ctx)
            case "verify":
                return _verify(ctx, args.all_backups)
            case "query":
                return _query(ctx, args.symbol, args.start, args.end, args.limit)
            case "sync-history" | "backup":
                return _locked(ctx, args.cmd)
            case "restore":
                return _restore(ctx, args.backup, args.yes)
    except BackupError as exc:
        _say(f"error: {exc}")
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
