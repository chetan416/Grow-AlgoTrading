"""The paper jobs as launchd runs them (ADR-0014, M10 step 6).

Each job starts, takes ``data/paper/p2.lock`` (the single-writer rule for
``trading.db``; the OS releases it if the job dies), does its work and exits.

- ``start(session)``: the owner's explicit first step. Opens the paper account
  with the configured capital and the first session paper trades. Nothing else
  runs before it, so paper never starts by accident or on a guessed date.
- ``evening()``: catches up. Runs, in order, every session after the last
  completed evening for which P1 holds a bhavcopy. A session whose data is not
  stored (or not yet exported to history) stops the loop: the job waits for the
  file and runs again at its next slot (D6). Several sessions in one run happen
  only after a stall; the mornings in between never ran, so their intents are
  recorded EXPIRED (D5).
- ``morning()``: today's session only (IST). Not a trading day, or before the
  first morning: nothing to do. Late: run anyway, so every order not sent by
  09:15 is recorded MISSED.

Every evening loads the panel ``as_of`` its own session, so a corporate action
announced later can never reach back into a decision (look-ahead). The panel
starts ``panel_calendar_days`` before the session, or at the paper start if
that is earlier, because the replay check re-runs the whole paper period.

Panel loading and strategy building are passed in (``PanelSource``,
``StrategyFactory``) so the tests can drive the same jobs on a synthetic panel.
"""

from __future__ import annotations

import logging
import resource
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from growalgo.domain.modes import TradingMode
from growalgo.observability.ids import new_id
from growalgo.paper.broker import PaperBroker
from growalgo.paper.config import PaperSetup
from growalgo.paper.evening import DONE as EVENING_DONE
from growalgo.paper.evening import EveningReport, run_evening
from growalgo.paper.morning import MorningReport, check_ready, run_morning
from growalgo.paper.replay import ReplayReport, replay
from growalgo.paper.run import (
    CalendarNotVerifiedError,
    DataMissingError,
    OutOfOrderError,
    PaperBooks,
    PaperRun,
    SessionCalendar,
)
from growalgo.storage.locks import WriterLock
from growalgo.storage.paper_ledger import PaperLedger
from growalgo.storage.trading_db import TradingDB
from growalgo.strategies.base import Strategy
from growalgo.strategies.market import MarketData

IST = ZoneInfo("Asia/Kolkata")
P2_LOCK = "p2.lock"
log = logging.getLogger("growalgo.paper")


def peak_rss_mb() -> float:
    """This process's peak resident memory (macOS reports bytes, Linux KiB)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1e6 if sys.platform == "darwin" else peak / 1e3


class PaperNotStartedError(RuntimeError):
    """No paper account yet: the owner runs ``quantpilot-paper start`` first."""


class JobBusyError(RuntimeError):
    """Another paper job holds ``p2.lock``."""


class PanelSource(Protocol):
    def load(self, start: date, end: date) -> MarketData:
        """Bars from ``start`` to ``end``, adjusted as known on ``end``."""
        ...

    def p1_latest(self) -> date | None:
        """The latest session in P1's ``market.db``; ``None`` if unreadable."""
        ...


StrategyFactory = Callable[[MarketData], Sequence[Strategy]]


@dataclass(frozen=True, slots=True)
class PaperPaths:
    data_dir: Path

    @property
    def paper_dir(self) -> Path:
        return self.data_dir / "paper"

    @property
    def trading_db(self) -> Path:  # P3's default paper path (controlcenter.app.P3Config)
        return self.paper_dir / "trading.db"

    @property
    def lock(self) -> Path:
        return self.paper_dir / P2_LOCK

    @property
    def control_db(self) -> Path:
        return self.data_dir / "control.db"


@dataclass
class EveningRun:
    reports: list[EveningReport] = field(default_factory=list)
    waiting_for: date | None = None  # the session whose data has not arrived


@dataclass
class Jobs:
    setup: PaperSetup
    paths: PaperPaths
    calendar: SessionCalendar
    panels: PanelSource
    strategies: StrategyFactory
    clock: Callable[[], datetime]

    # --- the lock and the books -------------------------------------------------------

    def lock(self) -> WriterLock:
        lock = WriterLock(self.paths.lock)
        if not lock.acquire():
            raise JobBusyError(f"another paper job is running: {self.paths.lock} is held")
        return lock

    def _books(self) -> PaperBooks:
        self.setup.require_capital()  # refused before any file is created
        self.paths.paper_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        ledger = PaperLedger(TradingDB(self.paths.trading_db, TradingMode.PAPER))
        return PaperBooks(ledger, PaperBroker(ledger, clock=self.clock), self.calendar)

    def _run(self, books: PaperBooks) -> PaperRun:
        account = books.ledger.account()
        if account is None:
            raise PaperNotStartedError(
                "paper trading has not started: run `quantpilot-paper start --session DATE`"
            )
        run = PaperRun.from_setup(self.setup, start=account[1])
        books.ledger.open_account(capital_inr=run.capital, start=run.start, at=self.clock())
        return run  # open_account above refuses a capital other than the file's

    @contextmanager
    def _recorded(self, books: PaperBooks, job: str) -> Iterator[None]:
        """A START row now and an END row on the way out, with the outcome and the
        peak memory. A job killed in between leaves a START without an END."""
        run_id = new_id()
        books.ledger.record_job(run_id, job, "START", at=self.clock())
        status = "OK"
        try:
            yield
        except OutOfOrderError:
            status = "BLOCKED"
            raise
        except BaseException as exc:
            status = f"FAILED: {type(exc).__name__}"
            raise
        finally:
            books.ledger.record_job(
                run_id, job, "END", at=self.clock(), exit_status=status, peak_rss_mb=peak_rss_mb()
            )

    def _panel(self, run: PaperRun, end: date) -> MarketData:
        days = self.setup.file.panel_calendar_days
        return self.panels.load(min(run.start, end - timedelta(days=days)), end)

    # --- jobs --------------------------------------------------------------------------

    def start(self, session: date) -> PaperRun:
        """Open the paper account: capital from config, first session ``session``.
        Everything is checked before ``trading.db`` is created."""
        run = PaperRun.from_setup(self.setup, start=session)
        if not self.calendar.is_verified(session.year):
            raise CalendarNotVerifiedError(
                f"the NSE holiday list for {session.year} is not verified: add it from NSE's"
                " circular to nse_holidays.json before paper trading starts"
            )
        if not self.calendar.is_trading_day(session):
            raise ValueError(f"{session} is not an NSE trading day")
        with self.lock():
            books = self._books()
            try:
                books.ledger.open_account(capital_inr=run.capital, start=session, at=self.clock())
                return run
            finally:
                books.db.close()

    async def evening(self) -> EveningRun:
        out = EveningRun()
        with self.lock():
            books = self._books()
            try:
                run = self._run(books)  # refused before any job record if not started
                with self._recorded(books, "evening"):
                    await self._catch_up(run, books, out)
            finally:
                books.db.close()
        return out

    async def _catch_up(self, run: PaperRun, books: PaperBooks, out: EveningRun) -> None:
        last = books.ledger.last_session_with(EVENING_DONE)
        nxt = run.start if last is None else self.calendar.next_trading_day(last)
        while True:
            books.require_verified(nxt)
            latest = self.panels.p1_latest()
            if latest is None or nxt > latest:
                out.waiting_for = nxt
                return
            md = self._panel(run, nxt)
            try:
                rep = await run_evening(run, books, md, self.strategies(md), nxt, now=self.clock())
            except DataMissingError as exc:  # stored in P1, not yet in history
                log.info("%s", exc)
                out.waiting_for = nxt
                return
            finally:
                del md
            out.reports.append(rep)
            nxt = rep.next_session

    async def morning(self) -> MorningReport | None:
        """Today's morning; ``None`` when there is none to run."""
        with self.lock():
            books = self._books()
            try:
                run = self._run(books)
                today = self.clock().astimezone(IST).date()
                if not self.calendar.is_trading_day(today):
                    log.info("%s is not an NSE trading day: no morning", today)
                    return None
                if self.calendar.previous_trading_day(today) < run.start:
                    log.info("paper starts with the evening of %s: no morning yet", run.start)
                    return None
                with self._recorded(books, "morning"):
                    prev = check_ready(run, books, today, now=self.clock())
                    md = self._panel(run, prev)
                    return await run_morning(
                        run,
                        books,
                        md,
                        today,
                        clock=self.clock,
                        control_db=self.paths.control_db,
                        p1_latest=self.panels.p1_latest(),
                        submit_by=self.setup.file.schedule_ist.submit_deadline,
                    )
            finally:
                books.db.close()

    def replay(self) -> ReplayReport | None:
        """Re-run the check for the last completed evening; writes nothing."""
        if not self.paths.trading_db.exists():
            return None
        with self.lock():
            books = self._books()
            try:
                run = self._run(books)
                last = books.ledger.last_session_with(EVENING_DONE)
                if last is None:
                    return None
                md = self._panel(run, last)
                return replay(
                    run,
                    books.ledger,
                    md,
                    self.strategies(md),
                    session=last,
                    next_session=self.calendar.next_trading_day(last),
                )
            finally:
                books.db.close()
