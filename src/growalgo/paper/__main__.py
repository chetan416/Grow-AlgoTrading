"""``quantpilot-paper``: the paper jobs (ADR-0014, M10 step 6).

Commands::

    quantpilot-paper start --session YYYY-MM-DD   open the paper account (owner, once)
    quantpilot-paper run evening                  catch up every stored session
    quantpilot-paper run morning                  today's decisions and submissions
    quantpilot-paper status                       read-only summary
    quantpilot-paper replay                       re-run the replay check; writes nothing
    quantpilot-paper launchd --out DIR            write the job files (not installed)

Exit codes: 0 done or nothing to do (including waiting for data), 1 refused or
failed (the reason is logged; a blocked morning is also recorded in trading.db).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from growalgo.config.settings import Settings
from growalgo.domain.calendar import NseCalendar
from growalgo.domain.modes import TradingMode
from growalgo.paper.config import PaperNotConfiguredError, load_paper_setup
from growalgo.paper.jobs import JobBusyError, Jobs, PaperNotStartedError, PaperPaths
from growalgo.paper.launchd import TimeZoneError, write_jobs
from growalgo.paper.run import CalendarNotVerifiedError, OutOfOrderError
from growalgo.paper.status import status_lines
from growalgo.security.redaction import RedactingFilter
from growalgo.storage.history import HistoryReader
from growalgo.storage.market_db import MarketReader
from growalgo.storage.panels import load_market_data
from growalgo.storage.paper_ledger import AccountMismatchError
from growalgo.storage.trading_db import ModeMismatchError
from growalgo.storage.trading_reader import TradingReader
from growalgo.strategies.base import Strategy
from growalgo.strategies.market import MarketData
from growalgo.strategies.registry import build

PANEL_DUCKDB_GB = 1.0  # DuckDB's own cap while loading the panel (P2 budget, ADR-0014)
log = logging.getLogger("growalgo.paper")

REFUSALS = (
    PaperNotConfiguredError,
    PaperNotStartedError,
    JobBusyError,
    CalendarNotVerifiedError,
    OutOfOrderError,
    AccountMismatchError,
    ModeMismatchError,
    TimeZoneError,
    ValueError,
)


class HistoryPanels:
    """The production ``PanelSource``: Parquet history and P1's ``market.db``, read-only."""

    def __init__(self, data_dir: Path) -> None:
        self._history = data_dir / "history"
        self._market = data_dir / "market.db"
        self._tmp = data_dir / "tmp"

    def load(self, start: date, end: date) -> MarketData:
        reader = HistoryReader(self._history, memory_limit_gb=PANEL_DUCKDB_GB, temp_dir=self._tmp)
        try:
            return load_market_data(reader, start, end, as_of=end, surveillance=True)
        finally:
            reader.close()

    def p1_latest(self) -> date | None:
        if not self._market.exists():
            return None
        reader = MarketReader(self._market)
        try:
            days = reader.accepted_dates()
        except Exception:  # noqa: BLE001 - unreadable is reported as unknown (fail closed)
            return None
        finally:
            reader.close()
        return days[-1] if days else None


def main(argv: Sequence[str] | None = None) -> int:
    settings = Settings()
    parser = argparse.ArgumentParser(prog="quantpilot-paper", description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (config/)")
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    sub = parser.add_subparsers(dest="cmd", required=True)
    start = sub.add_parser("start", help="open the paper account (once)")
    start.add_argument("--session", type=date.fromisoformat, required=True)
    run = sub.add_parser("run", help="run a job")
    run.add_argument("job", choices=("evening", "morning"))
    sub.add_parser("status", help="read-only summary")
    sub.add_parser("replay", help="re-run the replay check; writes nothing")
    jobs_cmd = sub.add_parser("launchd", help="write the launchd job files (not installed)")
    jobs_cmd.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())
    root: Path = args.root.resolve()
    data_dir: Path = args.data_dir if args.data_dir.is_absolute() else root / args.data_dir
    try:
        return _dispatch(args, root, data_dir)
    except REFUSALS as exc:
        log.error("%s", exc)
        return 1


def _out(text: object) -> None:
    sys.stdout.write(f"{text}\n")


def _dispatch(args: argparse.Namespace, root: Path, data_dir: Path) -> int:
    setup = load_paper_setup(root)
    paths = PaperPaths(data_dir)
    if args.cmd == "status":
        reader = TradingReader(paths.trading_db, TradingMode.PAPER)
        try:
            _out("\n".join(status_lines(reader, setup, now=datetime.now(UTC))))
        finally:
            reader.close()
        return 0
    if args.cmd == "launchd":
        program = Path(sys.argv[0]).resolve()
        for p in write_jobs(setup.file.schedule_ist, program=program, root=root, out=args.out):
            _out(p)
        _out("Not installed. To install them, see docs/operations/PAPER_RUNBOOK.md")
        return 0

    def strategies(md: MarketData) -> list[Strategy]:
        return [build(c, md) for c in setup.strategies]

    jobs = Jobs(
        setup,
        paths,
        NseCalendar.bundled(),
        HistoryPanels(data_dir),
        strategies,
        clock=lambda: datetime.now(UTC),
    )
    if args.cmd == "start":
        r = jobs.start(args.session)
        log.info("paper account opened: Rs %s from the evening of %s", f"{r.capital:,.0f}", r.start)
        return 0
    if args.cmd == "replay":
        return _replay(jobs)
    return _evening(jobs) if args.job == "evening" else _morning(jobs)


def _replay(jobs: Jobs) -> int:
    rep = jobs.replay()
    if rep is None:
        log.info("no completed paper evening yet")
        return 0
    _out(rep.summary())
    for d in rep.differences:
        _out(f"  {d.session} {'explained' if d.explained else 'UNEXPLAINED'}: {d.what}")
    return 0 if rep.matched else 1


def _evening(jobs: Jobs) -> int:
    ev = asyncio.run(jobs.evening())
    for r in ev.reports:
        log.info(
            "evening %s: %d filled, %d proposed, %s",
            r.session,
            r.fills,
            r.proposed,
            "clean" if r.clean else "DIFFERENCES: RECONCILIATION lockout entered",
        )
    if ev.waiting_for is not None:
        log.info("waiting for the bhavcopy of %s (drop it into data/inbox)", ev.waiting_for)
    return 0 if all(r.clean for r in ev.reports) else 1


def _morning(jobs: Jobs) -> int:
    rep = asyncio.run(jobs.morning())
    if rep is not None:
        log.info(
            "morning %s: %d approved, %d rejected, %d missed, %d command(s); data %s",
            rep.session,
            len(rep.approved),
            len(rep.rejected),
            len(rep.missed),
            len(rep.commands),
            rep.data_status.value,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
