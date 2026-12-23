"""Parquet history of daily bars (ADR-0010): a derived, rebuildable copy of ``market.db``.

``market.db`` is the source of truth. :class:`HistoryExporter` (run by P1, the
single writer) projects ``daily_bars`` into one Parquet file per month::

    data/history/daily_bars/year=2026/month=12/bars.parquet
    data/history/corporate_actions.parquet   (resolved actions, ADR-0011)
    data/history/surveillance.parquet        (surveillance stages by date, ADR-0013)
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

from growalgo.domain.corporate_actions import RULES_VERSION, OverrideFile, resolve
from growalgo.storage.eventlog import open_reader
from growalgo.storage.market_db import has_table, load_corporate_actions, load_surveillance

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
SURV_FILE = "surveillance.parquet"
SURV_SCHEMA = pa.schema(
    [
        ("as_of", pa.date32()),
        ("symbol", pa.string()),
        ("series", pa.string()),
        ("flagged", pa.bool_()),
        ("gsm", pa.int32()),
        ("lt_asm", pa.int32()),
        ("st_asm", pa.int32()),
        ("esm", pa.int32()),
        ("irp", pa.int32()),
    ]
)
CA_FILE = "corporate_actions.parquet"
CA_SCHEMA = pa.schema(
    [
        ("symbol", pa.string()),
        ("ex_date", pa.date32()),
        ("kind", pa.string()),
        ("status", pa.string()),
        ("price_factor", pa.float64()),
        ("dividend_inr", pa.float64()),
        ("purpose", pa.string()),
        ("source", pa.string()),
        ("note", pa.string()),
    ]
)
_ADJ = ("open", "high", "low", "close", "prev_close")
ADJUSTED_SCHEMA = pa.schema(
    [
        *SCHEMA,
        *((f"adj_{c}", pa.float64()) for c in _ADJ),
        ("adj_volume", pa.float64()),
        ("adj_factor", pa.float64()),
        ("ca_review", pa.bool_()),
    ]
)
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
    corporate_actions: int | None = None  # resolved actions written; None = unchanged
    ca_error: str | None = None  # overrides file invalid: previous export kept
    surveillance: int | None = None  # surveillance rows written; None = unchanged

    @property
    def changed(self) -> bool:
        return (
            bool(self.written)
            or self.corporate_actions is not None
            or self.surveillance is not None
        )


class HistoryExporter:
    """Projects ``market.db`` into monthly Parquet. Only P1 (holder of p1.lock) runs ``sync``."""

    def __init__(self, market_db: Path, history_dir: Path, overrides: Path | None = None) -> None:
        self._market_db = market_db
        self._root = history_dir
        self._dataset = history_dir / DATASET
        self._overrides = overrides

    # --- corporate actions -------------------------------------------------------------

    def _override_bytes(self) -> bytes:
        if self._overrides is None or not self._overrides.exists():
            return b""
        return self._overrides.read_bytes()

    def _ca_fingerprint(self, conn: sqlite3.Connection) -> str:
        h = hashlib.sha256(f"{EXPORT_FORMAT}|rules{RULES_VERSION}|".encode())
        rows = (
            conn.execute(
                "SELECT symbol, series, ex_date, purpose FROM corporate_actions"
                " ORDER BY symbol, series, ex_date, purpose"
            )
            if has_table(conn, "corporate_actions")
            else []
        )
        for r in rows:
            h.update("\x1f".join(r).encode() + b"\x1e")
        h.update(b"|overrides|" + self._override_bytes())
        return h.hexdigest()

    def _ca_table(self, conn: sqlite3.Connection) -> pa.Table:
        raw = self._override_bytes()
        overrides = OverrideFile.model_validate_json(raw).overrides if raw.strip() else []
        actions = resolve(load_corporate_actions(conn), overrides)
        return pa.Table.from_pylist(
            [
                {
                    "symbol": a.symbol,
                    "ex_date": a.ex_date,
                    "kind": a.kind.value,
                    "status": a.status.value,
                    "price_factor": a.price_factor,
                    "dividend_inr": a.dividend_inr,
                    "purpose": a.purpose,
                    "source": a.source,
                    "note": a.note,
                }
                for a in actions
            ],
            schema=CA_SCHEMA,
        )

    # --- surveillance ----------------------------------------------------------------

    @staticmethod
    def _surv_fingerprint(conn: sqlite3.Connection) -> str:
        h = hashlib.sha256(f"{EXPORT_FORMAT}|surveillance|".encode())
        if has_table(conn, "surveillance_flags"):
            for sha, n in conn.execute(
                "SELECT file_sha256, COUNT(*) FROM surveillance_flags"
                " GROUP BY file_sha256 ORDER BY file_sha256"
            ):
                h.update(f"{sha}:{n};".encode())
        return h.hexdigest()

    @staticmethod
    def _surv_table(conn: sqlite3.Connection) -> pa.Table:
        return pa.Table.from_pylist(
            [
                {
                    "as_of": r.as_of,
                    "symbol": r.symbol,
                    "series": r.series,
                    "flagged": r.flagged,
                    **{m: getattr(r, m) for m in ("gsm", "lt_asm", "st_asm", "esm", "irp")},
                }
                for r in load_surveillance(conn)
            ],
            schema=SURV_SCHEMA,
        )

    def _sync_surveillance(
        self, conn: sqlite3.Connection, entry: dict[str, Any] | None, now: datetime | None
    ) -> tuple[int | None, dict[str, Any] | None]:
        fingerprint = self._surv_fingerprint(conn)
        path = self._root / SURV_FILE
        if (
            entry is not None
            and entry.get("fingerprint") == fingerprint
            and path.exists()
            and entry.get("file_sha256") == _sha256_file(path)
        ):
            return None, entry
        table = self._surv_table(conn)
        self._root.mkdir(parents=True, exist_ok=True, mode=0o700)
        file_sha = self._write_parquet(table, path)
        return table.num_rows, {
            "fingerprint": fingerprint,
            "rows": table.num_rows,
            "file_sha256": file_sha,
            "written_at": (now or datetime.now(UTC)).isoformat(),
        }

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
        return self._write_parquet(table, path)

    @staticmethod
    def _write_parquet(table: pa.Table, path: Path) -> str:
        tmp = path.with_name(f".{path.name}.tmp")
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
            ca_entry: dict[str, Any] | None = manifest.get("corporate_actions")
            surv_entry: dict[str, Any] | None = manifest.get("surveillance")
            if manifest.get("format") != EXPORT_FORMAT:
                parts, ca_entry, surv_entry = {}, None, None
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
            ca_written, ca_error, ca_entry = self._sync_corporate_actions(conn, ca_entry, now)
            surv_written, surv_entry = self._sync_surveillance(conn, surv_entry, now)
        finally:
            conn.close()
        if (
            written
            or ca_written is not None
            or surv_written is not None
            or manifest.get("format") != EXPORT_FORMAT
        ):
            self._root.mkdir(parents=True, exist_ok=True, mode=0o700)
            body: dict[str, Any] = {
                "format": EXPORT_FORMAT,
                "partitions": dict(sorted(parts.items())),
            }
            if ca_entry is not None:
                body["corporate_actions"] = ca_entry
            if surv_entry is not None:
                body["surveillance"] = surv_entry
            atomic_write_bytes(self._root / MANIFEST, json.dumps(body, indent=2).encode())
            (self._root / MANIFEST).chmod(0o600)
        orphaned = sorted(_month_key(m) for m in self._disk_months() - set(source))
        return SyncResult(written, unchanged, orphaned, ca_written, ca_error, surv_written)

    def _sync_corporate_actions(
        self, conn: sqlite3.Connection, entry: dict[str, Any] | None, now: datetime | None
    ) -> tuple[int | None, str | None, dict[str, Any] | None]:
        fingerprint = self._ca_fingerprint(conn)
        path = self._root / CA_FILE
        if (
            entry is not None
            and entry.get("fingerprint") == fingerprint
            and path.exists()
            and entry.get("file_sha256") == _sha256_file(path)
        ):
            return None, None, entry
        try:
            table = self._ca_table(conn)
        except ValueError as exc:  # invalid overrides file: keep the previous export
            return None, f"corporate_action_overrides.json is invalid: {exc}"[:900], entry
        self._root.mkdir(parents=True, exist_ok=True, mode=0o700)
        file_sha = self._write_parquet(table, path)
        new_entry = {
            "fingerprint": fingerprint,
            "rows": table.num_rows,
            "file_sha256": file_sha,
            "written_at": (now or datetime.now(UTC)).isoformat(),
        }
        return table.num_rows, None, new_entry

    def _side_file_problem(
        self, entry: dict[str, Any] | None, name: str, fingerprint: str
    ) -> str | None:
        """A derived single-file export (corporate actions, surveillance) vs its source."""
        path = self._root / name
        if entry is None or not path.exists():
            return "not exported yet"
        if entry["fingerprint"] != fingerprint:
            return "stale"
        if entry["file_sha256"] != _sha256_file(path):
            return "file does not match manifest checksum"
        return None

    def verify(self) -> list[str]:
        """Every problem found; empty means Parquet matches ``market.db`` exactly."""
        problems: list[str] = []
        if not self._market_db.exists():
            return ["market.db not found"]
        conn = open_reader(self._market_db)
        try:
            source = self._source_fingerprints(conn)
            ca_fingerprint = self._ca_fingerprint(conn)
            surv_fingerprint = self._surv_fingerprint(conn)
        finally:
            conn.close()
        manifest = self.manifest()
        for label, key, name, fingerprint, stale in (
            (
                "corporate actions",
                "corporate_actions",
                CA_FILE,
                ca_fingerprint,
                "new rows or overrides changed",
            ),
            ("surveillance", "surveillance", SURV_FILE, surv_fingerprint, "new files ingested"),
        ):
            problem = self._side_file_problem(manifest.get(key), name, fingerprint)
            if problem is not None:
                problems.append(f"{label}: {f'stale ({stale})' if problem == 'stale' else problem}")
        parts = manifest.get("partitions", {})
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


@dataclass(frozen=True, slots=True)
class CorporateActionChecks:
    review: list[dict[str, Any]]  # actions held for the owner
    mismatches: list[dict[str, Any]]  # factor does not explain the ex-date gap
    unexplained: list[dict[str, Any]]  # price jumps with no corporate action that day

    @property
    def clean(self) -> bool:
        return not (self.review or self.mismatches)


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
        self._ca_path = history_dir / CA_FILE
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

    def _ca(self, params: dict[str, Any]) -> str:
        """SQL source for resolved corporate actions (empty if never exported)."""
        if self._ca_path.exists():
            params["ca"] = str(self._ca_path)
            return "read_parquet($ca)"
        return (
            "(SELECT NULL::VARCHAR AS symbol, NULL::DATE AS ex_date, NULL::VARCHAR AS kind,"
            " NULL::VARCHAR AS status, NULL::DOUBLE AS price_factor,"
            " NULL::DOUBLE AS dividend_inr, NULL::VARCHAR AS purpose,"
            " NULL::VARCHAR AS source, NULL::VARCHAR AS note WHERE false)"
        )

    def adjusted_bars(  # noqa: PLR0913 - keyword-only query options
        self,
        start: date,
        end: date,
        *,
        symbols: Sequence[str] | None = None,
        series: Sequence[str] = ("EQ", "BE"),
        as_of: date | None = None,
        columns: Sequence[str] | None = None,
        ordered: bool = True,
    ) -> pa.Table:
        """Bars back-adjusted for splits, bonuses and consolidations (ADR-0011).

        ``columns`` limits the result to those columns of ``ADJUSTED_SCHEMA`` (same
        rows, same values); the panel loader uses it to stay inside P2's memory
        budget, since Parquet columns not asked for are never read. ``ordered=False``
        skips sorting by (date, symbol, series), for callers that index the rows
        themselves (the sort costs about a third of the query's memory).

        ``adj_*`` prices = raw x product of APPLIED factors with
        ``trade_date < ex_date <= as_of`` (default ``end``); ``adj_volume`` = raw / that
        product. Returns are correct at every date; *price levels* before an ex-date
        are not what traders saw, so price-level rules must use the raw columns.
        ``ca_review`` marks every bar of a symbol whose range spans an action held
        for owner review: exclude those bars.
        """
        if start > end:
            raise ValueError("start must not be after end")
        schema = ADJUSTED_SCHEMA
        if columns is not None:
            unknown = set(columns) - set(ADJUSTED_SCHEMA.names)
            if unknown or not columns:
                raise ValueError(f"unknown adjusted_bars columns: {sorted(unknown)}")
            schema = pa.schema([ADJUSTED_SCHEMA.field(c) for c in columns])
        if not self._has_files():
            return schema.empty_table()
        params: dict[str, Any] = {
            "glob": self._glob,
            "y0": start.year,
            "y1": end.year,
            "start": start,
            "end": end,
            "as_of": as_of or end,
            "series": list(series),
            "symbols": list(symbols) if symbols is not None else None,
        }
        ca = self._ca(params)
        adj = ", ".join(f"b.{c} * COALESCE(f.factor, 1.0) AS adj_{c}" for c in _ADJ)
        sql = f"""
            WITH ca AS (SELECT symbol, ex_date, status, price_factor FROM {ca}
                        WHERE ex_date <= $as_of),
            b AS (SELECT {_COLUMNS} FROM read_parquet($glob, hive_partitioning = true)
                  WHERE year BETWEEN $y0 AND $y1 AND trade_date BETWEEN $start AND $end
                    AND list_contains($series, series)
                    AND ($symbols IS NULL OR list_contains($symbols, symbol))),
            f AS (SELECT b.symbol, b.trade_date, exp(sum(ln(ca.price_factor))) AS factor
                  FROM (SELECT DISTINCT symbol, trade_date FROM b) b
                  JOIN ca ON ca.symbol = b.symbol AND ca.status = 'APPLIED'
                         AND ca.ex_date > b.trade_date
                  GROUP BY b.symbol, b.trade_date),
            r AS (SELECT DISTINCT symbol FROM ca
                  WHERE status = 'REVIEW' AND ex_date > $start AND ex_date <= $end)
            SELECT b.*, {adj},
                   b.volume / COALESCE(f.factor, 1.0) AS adj_volume,
                   COALESCE(f.factor, 1.0) AS adj_factor,
                   r.symbol IS NOT NULL AS ca_review
            FROM b
            LEFT JOIN f ON f.symbol = b.symbol AND f.trade_date = b.trade_date
            LEFT JOIN r ON r.symbol = b.symbol
            {"ORDER BY b.trade_date, b.symbol, b.series" if ordered else ""}
        """  # noqa: S608 - only constants are interpolated; values are bound parameters
        if columns is not None:  # names checked against the schema above
            sql = f"SELECT {', '.join(schema.names)} FROM ({sql})"  # noqa: S608
        return self._conn.sql(sql, params=params).to_arrow_table().cast(schema)

    def surveillance(self, start: date, end: date) -> pa.Table:
        """Surveillance rows with ``start <= as_of <= end`` (empty if none exported)."""
        path = self._ca_path.parent / SURV_FILE
        if not path.exists():
            return SURV_SCHEMA.empty_table()
        return (
            self._conn.sql(
                "SELECT * FROM read_parquet($p) WHERE as_of BETWEEN $s AND $e"
                " ORDER BY as_of, symbol, series",
                params={"p": str(path), "s": start, "e": end},
            )
            .to_arrow_table()
            .cast(SURV_SCHEMA)
        )

    def corporate_action_checks(self, tolerance: float = 0.25) -> CorporateActionChecks:
        """Review queue, factor mismatches and unexplained price jumps (ADR-0011 §4)."""
        params: dict[str, Any] = {}
        ca = self._ca(params)
        review = self._dicts(
            f"SELECT symbol, ex_date, purpose, note FROM {ca}"  # noqa: S608
            " WHERE status = 'REVIEW' ORDER BY ex_date, symbol",
            params,
        )
        if not self._has_files():
            return CorporateActionChecks(review, [], [])
        params = {"glob": self._glob, "tol": tolerance}
        ca = self._ca(params)
        mismatches = self._dicts(
            f"""
            WITH f AS (SELECT symbol, ex_date, exp(sum(ln(price_factor))) AS factor FROM {ca}
                       WHERE status = 'APPLIED' GROUP BY symbol, ex_date)
            SELECT b.symbol, b.trade_date AS ex_date, f.factor, b.prev_close, b.open,
                   b.open / (b.prev_close * f.factor) - 1 AS gap
            FROM read_parquet($glob, hive_partitioning = true) b
            JOIN f ON f.symbol = b.symbol AND f.ex_date = b.trade_date
            WHERE b.prev_close > 0 AND abs(b.open / (b.prev_close * f.factor) - 1) > $tol
            ORDER BY b.trade_date, b.symbol
            """,  # noqa: S608
            params,
        )
        params = {"glob": self._glob}
        ca = self._ca(params)
        unexplained = self._dicts(
            f"""
            SELECT b.symbol, b.series, b.trade_date, b.prev_close, b.close,
                   b.close / b.prev_close - 1 AS move
            FROM read_parquet($glob, hive_partitioning = true) b
            WHERE list_contains(string_split(COALESCE(b.flags, ''), ','), 'bar.price_jump')
              AND NOT EXISTS (SELECT 1 FROM {ca} ca WHERE ca.symbol = b.symbol
                              AND ca.ex_date = b.trade_date
                              AND ca.status IN ('APPLIED', 'REVIEW'))
            ORDER BY b.trade_date, b.symbol
            """,  # noqa: S608
            params,
        )
        return CorporateActionChecks(review, mismatches, unexplained)

    def _dicts(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self._conn.sql(sql, params=params).to_arrow_table().to_pylist()
        return rows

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
