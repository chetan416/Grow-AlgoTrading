"""Parquet history of daily bars (ADR-0010): a derived, rebuildable copy of ``market.db``.

``market.db`` is the source of truth. :class:`HistoryExporter` (run by P1, the
single writer) projects ``daily_bars`` into one Parquet file per month::

    data/history/daily_bars/year=2026/month=12/bars.parquet
    data/history/manifest.json

A month is rewritten only when its *fingerprint* (export format + each source
file's SHA-256 and bar count) changes. Files are replaced atomically, so a
reader sees the old file or the new one, never a partial one.

:class:`HistoryReader` queries the files with DuckDB under a hard memory cap.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from growalgo.storage.eventlog import open_reader

EXPORT_FORMAT = 1
DATASET = "daily_bars"
FILE_NAME = "bars.parquet"
MANIFEST = "manifest.json"
DUCKDB_THREADS = 4  # M4 performance cores; more threads mostly add heat on a fanless Air

SCHEMA = pa.schema(
    [
        ("trade_date", pa.date32()),
        ("symbol", pa.string()),
        ("series", pa.string()),
        ("isin", pa.string()),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("prev_close", pa.float64()),
        ("volume", pa.int64()),
        ("turnover_inr", pa.float64()),
        ("trades", pa.int64()),
        ("flags", pa.string()),
        ("file_sha256", pa.string()),
    ]
)
_COLUMNS = ", ".join(SCHEMA.names)
_PARTITION = re.compile(r"year=(\d{4})/month=(\d{2})/" + re.escape(FILE_NAME) + "$")

_MONTH_SQL = """
SELECT b.trade_date, b.symbol, b.series, b.isin, b.open, b.high, b.low, b.close,
       b.prev_close, b.volume, b.turnover_inr, b.trades,
       (SELECT group_concat(rule_id, ',') FROM (
            SELECT DISTINCT f.rule_id FROM bar_findings f
            WHERE f.file_sha256 = b.file_sha256 AND f.symbol = b.symbol
              AND f.series = b.series AND f.kind = 'FLAGGED' ORDER BY f.rule_id)) AS flags,
       b.file_sha256
FROM daily_bars b
WHERE b.trade_date >= ? AND b.trade_date < ?
ORDER BY b.trade_date, b.symbol, b.series
"""

Month = tuple[int, int]


def _month_key(m: Month) -> str:
    return f"{m[0]:04d}-{m[1]:02d}"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write via temp file + fsync + rename, so readers never see a partial file."""
    tmp = path.with_name(f".{path.name}.tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)


@dataclass(frozen=True, slots=True)
class SyncResult:
    written: list[tuple[str, int]] = field(default_factory=list)  # (YYYY-MM, rows)
    unchanged: int = 0
    orphaned: list[str] = field(default_factory=list)  # YYYY-MM on disk, not in market.db

    @property
    def changed(self) -> bool:
        return bool(self.written)


class HistoryExporter:
    """Projects ``market.db`` into monthly Parquet. Only P1 (holder of p1.lock) runs ``sync``."""

    def __init__(self, market_db: Path, history_dir: Path) -> None:
        self._market_db = market_db
        self._root = history_dir
        self._dataset = history_dir / DATASET

    # --- source side --------------------------------------------------------------

    def _source_fingerprints(self, conn: sqlite3.Connection) -> dict[Month, tuple[str, int]]:
        parts: dict[Month, list[str]] = defaultdict(list)
        counts: dict[Month, int] = defaultdict(int)
        rows = conn.execute(
            "SELECT substr(trade_date, 1, 4) AS y, substr(trade_date, 6, 2) AS m,"
            " file_sha256, COUNT(*) AS n FROM daily_bars"
            " GROUP BY y, m, file_sha256 ORDER BY y, m, file_sha256"
        ).fetchall()
        for r in rows:
            month = (int(r["y"]), int(r["m"]))
            parts[month].append(f"{r['file_sha256']}:{r['n']}")
            counts[month] += int(r["n"])
        return {
            m: (
                hashlib.sha256(f"{EXPORT_FORMAT}|{';'.join(p)}".encode()).hexdigest(),
                counts[m],
            )
            for m, p in parts.items()
        }

    def _month_table(self, conn: sqlite3.Connection, month: Month) -> pa.Table:
        y, m = month
        start = date(y, m, 1)
        end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        rows = conn.execute(_MONTH_SQL, (start.isoformat(), end.isoformat())).fetchall()
        cols: dict[str, list[Any]] = {name: [] for name in SCHEMA.names}
        for r in rows:
            for name in SCHEMA.names:
                cols[name].append(r[name])
        arrays = [
            pa.array(cols["trade_date"], pa.string()).cast(pa.date32()),
            *(pa.array(cols[n], SCHEMA.field(n).type) for n in SCHEMA.names[1:]),
        ]
        return pa.Table.from_arrays(arrays, schema=SCHEMA)

    # --- target side ---------------------------------------------------------------

    def _path(self, month: Month) -> Path:
        return self._dataset / f"year={month[0]:04d}" / f"month={month[1]:02d}" / FILE_NAME

    def manifest(self) -> dict[str, Any]:
        path = self._root / MANIFEST
        if not path.exists():
            return {"format": EXPORT_FORMAT, "partitions": {}}
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def _disk_months(self) -> set[Month]:
        out: set[Month] = set()
        if self._dataset.is_dir():
            for p in self._dataset.rglob(FILE_NAME):
                match = _PARTITION.search(p.relative_to(self._dataset).as_posix())
                if match:
                    out.add((int(match.group(1)), int(match.group(2))))
        return out

    def _write_month(self, table: pa.Table, month: Month) -> str:
        path = self._path(month)
        for d in (self._root, self._dataset, path.parent.parent, path.parent):
            d.mkdir(exist_ok=True, mode=0o700)  # owner-only, like the rest of data/
        tmp = path.with_name(f".{FILE_NAME}.tmp")
        pq.write_table(table, tmp, compression="zstd")
        tmp.chmod(0o600)
        with tmp.open("rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _fsync_dir(path.parent)
        return _sha256_file(path)

    def sync(self, now: datetime | None = None) -> SyncResult:
        """Bring Parquet in line with ``market.db``. Idempotent and crash-safe."""
        if not self._market_db.exists():
            return SyncResult()
        conn = open_reader(self._market_db)
        try:
            source = self._source_fingerprints(conn)
            manifest = self.manifest()
            parts: dict[str, Any] = manifest.get("partitions", {})
            if manifest.get("format") != EXPORT_FORMAT:
                parts = {}
            written: list[tuple[str, int]] = []
            unchanged = 0
            for month, (fingerprint, rows) in sorted(source.items()):
                key = _month_key(month)
                entry = parts.get(key)
                path = self._path(month)
                if (
                    entry is not None
                    and entry.get("fingerprint") == fingerprint
                    and path.exists()
                    and entry.get("file_sha256") == _sha256_file(path)
                ):
                    unchanged += 1
                    continue
                table = self._month_table(conn, month)
                if table.num_rows != rows:  # market.db changed between our two reads
                    raise RuntimeError(f"{key}: row count moved during export; retry")
                file_sha = self._write_month(table, month)
                parts[key] = {
                    "fingerprint": fingerprint,
                    "rows": rows,
                    "file_sha256": file_sha,
                    "written_at": (now or datetime.now(UTC)).isoformat(),
                }
                written.append((key, rows))
        finally:
            conn.close()
        if written or manifest.get("format") != EXPORT_FORMAT:
            self._root.mkdir(parents=True, exist_ok=True, mode=0o700)
            body = {"format": EXPORT_FORMAT, "partitions": dict(sorted(parts.items()))}
            atomic_write_bytes(self._root / MANIFEST, json.dumps(body, indent=2).encode())
            (self._root / MANIFEST).chmod(0o600)
        orphaned = sorted(_month_key(m) for m in self._disk_months() - set(source))
        return SyncResult(written, unchanged, orphaned)

    def verify(self) -> list[str]:
        """Every problem found; empty means Parquet matches ``market.db`` exactly."""
        problems: list[str] = []
        if not self._market_db.exists():
            return ["market.db not found"]
        conn = open_reader(self._market_db)
        try:
            source = self._source_fingerprints(conn)
        finally:
            conn.close()
        parts = self.manifest().get("partitions", {})
        for month, (fingerprint, rows) in sorted(source.items()):
            key = _month_key(month)
            entry = parts.get(key)
            path = self._path(month)
            if entry is None or not path.exists():
                problems.append(f"{key}: not exported yet")
                continue
            if entry["fingerprint"] != fingerprint:
                problems.append(f"{key}: stale (market.db has newer data)")
            if entry["file_sha256"] != _sha256_file(path):
                problems.append(f"{key}: file does not match manifest checksum")
            try:
                meta_rows = pq.ParquetFile(path).metadata.num_rows
            except (OSError, pa.ArrowException) as exc:
                problems.append(f"{key}: unreadable Parquet file ({type(exc).__name__})")
                continue
            if meta_rows != rows:
                problems.append(f"{key}: {meta_rows} rows in Parquet, {rows} in market.db")
        problems.extend(
            f"{_month_key(m)}: orphaned partition (not in market.db; left in place)"
            for m in sorted(self._disk_months() - set(source))
        )
        return problems


class HistoryReader:
    """Read-only DuckDB view of the Parquet history, under a fixed memory cap."""

    def __init__(
        self,
        history_dir: Path,
        *,
        memory_limit_gb: float,
        threads: int = DUCKDB_THREADS,
        temp_dir: Path | None = None,
    ) -> None:
        self._glob = str(history_dir / DATASET / "**" / "*.parquet")
        self._dataset = history_dir / DATASET
        config: dict[str, Any] = {"memory_limit": f"{memory_limit_gb}GB", "threads": threads}
        if temp_dir is not None:
            temp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            config["temp_directory"] = str(temp_dir)
        self._conn = duckdb.connect(":memory:", config=config)
        self._conn.execute("SET lock_configuration = true")

    def _has_files(self) -> bool:
        return self._dataset.is_dir() and any(self._dataset.rglob(FILE_NAME))

    def bars(
        self,
        start: date,
        end: date,
        *,
        symbols: Sequence[str] | None = None,
        series: Sequence[str] = ("EQ", "BE"),
    ) -> pa.Table:
        """Bars with ``start <= trade_date <= end``, sorted by date, symbol, series."""
        if start > end:
            raise ValueError("start must not be after end")
        if not self._has_files():
            return SCHEMA.empty_table()
        rel = self._conn.sql(  # values are bound parameters; _COLUMNS is a constant
            f"SELECT {_COLUMNS} FROM read_parquet($glob, hive_partitioning = true)"  # noqa: S608
            " WHERE year BETWEEN $y0 AND $y1 AND trade_date BETWEEN $start AND $end"
            " AND list_contains($series, series)"
            " AND ($symbols IS NULL OR list_contains($symbols, symbol))"
            " ORDER BY trade_date, symbol, series",
            params={
                "glob": self._glob,
                "y0": start.year,
                "y1": end.year,
                "start": start,
                "end": end,
                "series": list(series),
                "symbols": list(symbols) if symbols is not None else None,
            },
        )
        return rel.to_arrow_table().cast(SCHEMA)

    def trading_dates(self) -> list[date]:
        if not self._has_files():
            return []
        rows = self._conn.sql(
            "SELECT DISTINCT trade_date FROM read_parquet($glob, hive_partitioning = true)"
            " ORDER BY trade_date",
            params={"glob": self._glob},
        ).fetchall()
        return [r[0] for r in rows]

    def memory_limit(self) -> str:
        row = self._conn.execute("SELECT current_setting('memory_limit')").fetchone()
        return str(row[0]) if row else ""

    def close(self) -> None:
        self._conn.close()
