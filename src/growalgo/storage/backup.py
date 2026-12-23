"""SQLite backups, verification and offline restore (ADR-0010 sections 5 and 6).

- :func:`backup_database` runs ``VACUUM INTO`` through a **read-only**
  connection (a read, so the single-writer rule holds), checks the copy with
  ``PRAGMA integrity_check``, records a JSON sidecar (SHA-256, size, row counts)
  and only then renames the copy into place.
- :func:`verify_backup` is the restore test: it restores into a scratch folder
  and checks checksum, integrity and row counts there.
- :func:`restore_database` is offline only. It moves the current database and
  its ``-wal``/``-shm`` files aside (never deletes) and installs the backup.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from growalgo.storage.eventlog import open_reader
from growalgo.storage.history import atomic_write_bytes

_STAMP = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"^(?P<stem>[a-z_]+)-(?P<stamp>\d{8}T\d{6}Z)(?:-(?P<n>\d+))?\.db$")
SIDECAR_FORMAT = 1


class BackupError(RuntimeError):
    """A backup or restore step failed; nothing was installed."""


@dataclass(frozen=True, slots=True)
class BackupRecord:
    path: Path
    source: str  # e.g. "market.db"
    created_at: datetime
    size: int
    sha256: str
    tables: dict[str, int]
    schema_version: str | None

    def sidecar(self) -> dict[str, Any]:
        return {
            "format": SIDECAR_FORMAT,
            "source": self.source,
            "created_at": self.created_at.isoformat(),
            "size": self.size,
            "sha256": self.sha256,
            "tables": self.tables,
            "schema_version": self.schema_version,
        }


@dataclass(frozen=True, slots=True)
class Inspection:
    integrity: str
    tables: dict[str, int]
    schema_version: str | None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fsync(path: Path) -> None:
    with path.open("rb+") as f:
        os.fsync(f.fileno())


def inspect_database(path: Path) -> Inspection:
    """Integrity and row counts of a database file that nothing else is writing."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        integrity = "; ".join(r[0] for r in conn.execute("PRAGMA integrity_check").fetchall())
        names = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        tables = {
            n: int(conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0])  # noqa: S608 - names from sqlite_master
            for n in names
        }
        version = None
        if "meta" in tables:
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            version = None if row is None else str(row[0])
        return Inspection(integrity, tables, version)
    finally:
        conn.close()


def sidecar_path(backup: Path) -> Path:
    return backup.with_suffix(".json")


def backup_database(src: Path, dest_dir: Path, now: datetime | None = None) -> BackupRecord:
    """Consistent, verified snapshot of a live WAL database."""
    if not src.exists():
        raise BackupError(f"{src.name} does not exist")
    now = (now or datetime.now(UTC)).astimezone(UTC)
    dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    base = f"{src.stem}-{now.strftime(_STAMP)}"
    final = dest_dir / f"{base}.db"
    n = 1
    while final.exists():
        final = dest_dir / f"{base}-{n}.db"
        n += 1
    tmp = dest_dir / f".{final.name}.tmp"
    tmp.unlink(missing_ok=True)
    conn = open_reader(src)
    try:
        conn.execute("VACUUM INTO ?", (str(tmp),))
    except sqlite3.Error as exc:
        tmp.unlink(missing_ok=True)
        raise BackupError(f"VACUUM INTO failed for {src.name}: {exc}") from exc
    finally:
        conn.close()
    tmp.chmod(0o600)
    found = inspect_database(tmp)
    if found.integrity != "ok":
        tmp.unlink(missing_ok=True)
        raise BackupError(f"backup of {src.name} failed integrity_check: {found.integrity}")
    _fsync(tmp)
    record = BackupRecord(
        path=final,
        source=src.name,
        created_at=now,
        size=tmp.stat().st_size,
        sha256=_sha256(tmp),
        tables=found.tables,
        schema_version=found.schema_version,
    )
    os.replace(tmp, final)
    atomic_write_bytes(sidecar_path(final), json.dumps(record.sidecar(), indent=2).encode())
    sidecar_path(final).chmod(0o600)
    return record


def load_record(backup: Path) -> BackupRecord:
    side = sidecar_path(backup)
    if not side.exists():
        raise BackupError(f"{backup.name}: sidecar {side.name} missing")
    data = json.loads(side.read_text(encoding="utf-8"))
    return BackupRecord(
        path=backup,
        source=data["source"],
        created_at=datetime.fromisoformat(data["created_at"]),
        size=int(data["size"]),
        sha256=data["sha256"],
        tables={k: int(v) for k, v in data["tables"].items()},
        schema_version=data.get("schema_version"),
    )


def list_backups(dest_dir: Path, source: str | None = None) -> list[BackupRecord]:
    """Backups with a sidecar, oldest first. ``source`` like ``market.db`` filters."""
    if not dest_dir.is_dir():
        return []
    out: list[tuple[datetime, int, BackupRecord]] = []
    for p in dest_dir.iterdir():
        m = _NAME.match(p.name)
        if not m or not sidecar_path(p).exists():
            continue
        if source is not None and m.group("stem") != Path(source).stem:
            continue
        try:
            record = load_record(p)
        except (OSError, ValueError, KeyError, BackupError):
            continue
        out.append((record.created_at, int(m.group("n") or 0), record))
    # Same-second backups get -1, -2 ... suffixes; order by that, not by file name.
    return [r for *_, r in sorted(out, key=lambda t: (t[0], t[1]))]


def verify_backup(backup: Path) -> list[str]:
    """Restore test: checksum, then restore into a scratch folder and check it there."""
    try:
        record = load_record(backup)
    except (OSError, ValueError, KeyError, BackupError) as exc:
        return [f"{backup.name}: unreadable sidecar ({exc})"]
    if not backup.exists():
        return [f"{backup.name}: file missing"]
    problems = []
    if _sha256(backup) != record.sha256:
        problems.append(f"{backup.name}: checksum mismatch (file changed or damaged)")
        return problems
    with tempfile.TemporaryDirectory(prefix="growalgo-restore-test-") as tmp:
        restored = Path(tmp) / record.source
        shutil.copyfile(backup, restored)
        try:
            found = inspect_database(restored)
            # Open it the way the owning process would: read-write, WAL on.
            conn = sqlite3.connect(restored)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("ROLLBACK")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return [f"{backup.name}: restored copy unusable ({exc})"]
    if found.integrity != "ok":
        problems.append(f"{backup.name}: integrity_check: {found.integrity}")
    if found.tables != record.tables:
        problems.append(f"{backup.name}: row counts differ from sidecar")
    if found.schema_version != record.schema_version:
        problems.append(f"{backup.name}: schema_version differs from sidecar")
    return problems


def prune_backups(dest_dir: Path, source: str, keep: int) -> list[Path]:
    """Delete the oldest backups of ``source`` beyond ``keep``. Returns removed files."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    removed = []
    for record in list_backups(dest_dir, source)[:-keep]:
        for p in (record.path, sidecar_path(record.path)):
            p.unlink(missing_ok=True)
            removed.append(p)
    return removed


def open_by_any_process(paths: list[Path]) -> list[str] | None:
    """Processes holding any of ``paths`` open (via lsof), or None if lsof cannot tell."""
    existing = [str(p) for p in paths if p.exists()]
    if not existing:
        return []
    lsof = shutil.which("lsof") or "/usr/sbin/lsof"
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv
            [lsof, "-F", "pc", "--", *existing],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # lsof exits 1 when some listed file is not open; the output still lists holders.
    if proc.returncode not in (0, 1):
        return None
    pids = [line[1:] for line in proc.stdout.splitlines() if line.startswith("p")]
    names = [line[1:] for line in proc.stdout.splitlines() if line.startswith("c")]
    return [f"{n} (pid {p})" for p, n in zip(pids, names, strict=False)]


@dataclass(frozen=True, slots=True)
class RestoreResult:
    target: Path
    moved_aside: list[Path]


def restore_database(backup: Path, target: Path, now: datetime | None = None) -> RestoreResult:
    """Install ``backup`` as ``target``. Caller must hold the owning process's lock.

    Refuses unless the backup verifies and no process has the target open.
    """
    problems = verify_backup(backup)
    if problems:
        raise BackupError("backup failed verification: " + "; ".join(problems))
    record = load_record(backup)
    if record.source != target.name:
        raise BackupError(f"backup is of {record.source}, not {target.name}")
    family = [target, *(target.with_name(f"{target.name}{s}") for s in ("-wal", "-shm"))]
    holders = open_by_any_process(family)
    if holders is None:
        raise BackupError("cannot confirm the database is closed (lsof unavailable); refusing")
    if holders:
        raise BackupError(f"{target.name} is open by: {', '.join(holders)}; stop it first")
    stamp = (now or datetime.now(UTC)).astimezone(UTC).strftime(_STAMP)
    moved = []
    # The WAL belongs to the old file: leaving it next to a restored file corrupts it.
    for p in family:
        if p.exists():
            aside = p.with_name(f"{p.name}.replaced-{stamp}")
            os.replace(p, aside)
            moved.append(aside)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = target.with_name(f".{target.name}.restore.tmp")
    shutil.copyfile(backup, tmp)
    tmp.chmod(0o600)
    _fsync(tmp)
    os.replace(tmp, target)
    found = inspect_database(target)
    if found.integrity != "ok" or found.tables != record.tables:
        raise BackupError(f"restored {target.name} did not verify; previous files are at {moved}")
    return RestoreResult(target, moved)
