"""Market-data domain types, independent of any data source (Groww, NSE files)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True, slots=True)
class DailyBar:
    """One instrument's end-of-day bar. Prices in INR as float64 (ADR-0006)."""

    trade_date: date
    symbol: str
    series: str
    isin: str
    open: float
    high: float
    low: float
    close: float
    prev_close: float
    volume: int
    turnover_inr: float
    trades: int | None


@dataclass(frozen=True, slots=True)
class ParseIssue:
    line: int
    symbol: str
    problem: str


@dataclass(slots=True)
class DailyBarBatch:
    """One source file's bars for one trade date, before validation."""

    trade_date: date
    bars: list[DailyBar] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    skipped_series: dict[str, int] = field(default_factory=dict)
    total_rows: int = 0
