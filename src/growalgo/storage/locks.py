"""Writer locks (ADR-0002, ADR-0010).

``data/p1.lock`` marks the single writer of ``market.db``, ``history/`` and
``backups/``. P1 holds it while running; ``quantpilot-data`` takes it before
any writing command. ``flock`` is released by the OS if the holder crashes,
so a stale lock file never blocks anyone.
"""

from __future__ import annotations

import fcntl
from pathlib import Path
from typing import IO

P1_LOCK = "p1.lock"


class WriterLock:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: IO[str] | None = None

    def acquire(self) -> bool:
        """Non-blocking. False if another process holds it."""
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        f = self._path.open("w")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.close()
            return False
        self._file = f
        return True

    def release(self) -> None:
        if self._file is not None:
            fcntl.flock(self._file, fcntl.LOCK_UN)
            self._file.close()
            self._file = None

    def __enter__(self) -> WriterLock:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


def p1_lock(data_dir: Path) -> WriterLock:
    return WriterLock(data_dir / P1_LOCK)
