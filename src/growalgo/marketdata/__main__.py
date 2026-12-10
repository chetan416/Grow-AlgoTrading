"""Run P1: ``uv run quantpilot-p1`` (or ``python -m growalgo.marketdata``).

One instance only: an exclusive lock on ``data/p1.lock`` guarantees a single
writer for ``market.db`` (ADR-0002). Stops cleanly on Ctrl+C or SIGTERM.
"""

from __future__ import annotations

import argparse
import fcntl
import logging
import signal
import sys
import threading
from pathlib import Path
from types import FrameType

from growalgo.config.settings import Settings
from growalgo.domain.calendar import NseCalendar
from growalgo.marketdata.inbox import InboxPaths, InboxProcessor
from growalgo.marketdata.service import P1Service
from growalgo.security.redaction import RedactingFilter
from growalgo.storage.market_db import MarketDB


def main() -> int:
    settings = Settings()
    parser = argparse.ArgumentParser(description="QuantPilot market data process (P1)")
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between ticks")
    parser.add_argument("--once", action="store_true", help="run one tick and exit")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())
    log = logging.getLogger("growalgo.p1")

    data_dir: Path = args.data_dir
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_file = (data_dir / "p1.lock").open("w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.error("another P1 is already running (data/p1.lock is held)")
        return 1

    paths = InboxPaths.under(data_dir)
    paths.ensure()
    calendar = NseCalendar.bundled()
    db = MarketDB(data_dir / "market.db", settings.mode)
    service = P1Service(
        db=db,
        processor=InboxProcessor(db, paths, calendar),
        calendar=calendar,
        control_db=data_dir / "control.db",
    )
    stop = threading.Event()

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    service.start()
    print(f"P1 market data: drop NSE bhavcopy files into {paths.inbox.resolve()}")  # noqa: T201
    try:
        while True:
            for r in service.tick():
                log.info("%s: %s (%s)", r.file_name, r.status, r.detail)
            if args.once or stop.wait(args.interval):
                break
    finally:
        service.stop()
        db.close()
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
