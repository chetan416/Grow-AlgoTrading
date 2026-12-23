"""What one paper cycle runs with (M10_PLAN §3, ADR-0014).

``PaperRun`` holds the owner's capital and the approved files, already loaded.
``PaperBooks`` holds where paper's records live: the ledger in ``trading.db``,
the paper broker, and the trading calendar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.fills import FillRules
from growalgo.paper.broker import PaperBroker
from growalgo.paper.config import PaperSetup
from growalgo.portfolio.allocation import AllocationPolicy
from growalgo.risk.limits import RiskLimits
from growalgo.storage.paper_ledger import PaperLedger
from growalgo.storage.trading_db import TradingDB


class SessionCalendar(Protocol):
    """``domain.calendar.NseCalendar`` in production."""

    def is_trading_day(self, d: date) -> bool: ...

    def is_verified(self, year: int) -> bool: ...

    def next_trading_day(self, d: date) -> date: ...

    def previous_trading_day(self, d: date) -> date: ...


class CalendarNotVerifiedError(RuntimeError):
    """The NSE holiday list for a year paper needs is not verified: nothing runs."""


class OutOfOrderError(RuntimeError):
    """A cycle was asked to run before the one it depends on completed."""


class DataMissingError(RuntimeError):
    """The session's bhavcopy is not in market data yet: the cycle waits (D6)."""


@dataclass(frozen=True, slots=True)
class PaperRun:
    capital: float
    start: date  # the first session paper trades
    policy: AllocationPolicy
    limits: RiskLimits  # the PAPER section
    risk_hash: str
    costs: CostSchedule
    fill_rules: FillRules = field(default_factory=FillRules)

    def __post_init__(self) -> None:
        if not self.capital > 0:
            raise ValueError("paper capital must be positive")

    @classmethod
    def from_setup(cls, setup: PaperSetup, *, start: date) -> PaperRun:
        return cls(
            setup.require_capital(),
            start,
            setup.policy,
            setup.limits,
            setup.risk_hash,
            setup.costs,
        )


@dataclass(frozen=True, slots=True)
class PaperBooks:
    ledger: PaperLedger
    broker: PaperBroker
    calendar: SessionCalendar

    @property
    def db(self) -> TradingDB:
        return self.ledger.db

    def require_verified(self, *days: date) -> None:
        for y in sorted({d.year for d in days}):
            if not self.calendar.is_verified(y):
                raise CalendarNotVerifiedError(
                    f"the NSE holiday list for {y} is not verified: add it from NSE's"
                    " circular to nse_holidays.json before paper trading runs (M10_PLAN §4)"
                )
