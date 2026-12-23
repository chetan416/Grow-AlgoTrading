"""Data-quality rules for end-of-day bars (service: data-validator).

Three outcomes, each with the rule that decided it:

- **File rejected** — a file-level rule failed; nothing from it is stored.
- **Row rejected** — the bar is impossible (e.g. high < low); it is not stored.
- **Row flagged** — the bar is possible but suspicious (e.g. a >20 % move, which
  may be a corporate action); it is stored with the flag so strategies and the
  owner can see it.

Thresholds are explicit constants so the evidence shown in the Control Center
(``RuleEvaluation``) matches the code exactly.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from growalgo.domain.calendar import NseCalendar
from growalgo.domain.marketdata import DailyBar, DailyBarBatch
from growalgo.observability.events import RuleEvaluation

MIN_EQUITY_BARS = 100  # NSE lists ~2,000+ EQ instruments; far fewer means a truncated file
MAX_UNPARSEABLE_FRACTION = 0.05
PRICE_JUMP_LIMIT = 0.20  # widest NSE price band; beyond it is a corporate action or an error
ISIN_RE = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")


@dataclass(frozen=True, slots=True)
class RowFinding:
    symbol: str
    series: str
    rule_id: str
    message: str


@dataclass(slots=True)
class ValidationReport:
    trade_date: date
    file_checks: list[RuleEvaluation] = field(default_factory=list)
    accepted: list[DailyBar] = field(default_factory=list)
    rejected: list[RowFinding] = field(default_factory=list)
    flagged: list[RowFinding] = field(default_factory=list)

    @property
    def file_ok(self) -> bool:
        return all(c.passed for c in self.file_checks)


def _check(
    rule_id: str,
    passed: bool,
    message: str,
    threshold: float | str | None = None,
    actual: float | str | None = None,
) -> RuleEvaluation:
    return RuleEvaluation(
        rule_id=rule_id, passed=passed, threshold=threshold, actual=actual, message=message[:300]
    )


def _file_checks(
    parsed: DailyBarBatch, name_date: date | None, today: date, cal: NseCalendar
) -> list[RuleEvaluation]:
    d = parsed.trade_date
    checks = []
    if name_date is not None:
        checks.append(
            _check(
                "file.date_matches_name",
                name_date == d,
                "Trade date inside the file matches the file name",
                str(name_date),
                str(d),
            )
        )
    checks.append(
        _check("file.not_future", d <= today, "Trade date is not in the future", str(today), str(d))
    )
    holiday = cal.holiday_name(d)
    weekday_ok = d.weekday() < 5
    checks.append(
        _check(
            "file.trading_day",
            weekday_ok and holiday is None,
            "Trade date is an NSE trading day"
            + ("" if weekday_ok else " (it is a weekend)")
            + (f" (calendar lists it as {holiday})" if holiday else ""),
            actual=str(d),
        )
    )
    n_eq = len(parsed.bars) + len(parsed.issues)
    checks.append(
        _check(
            "file.min_equity_rows",
            n_eq >= MIN_EQUITY_BARS,
            "Enough equity rows for a complete file",
            MIN_EQUITY_BARS,
            n_eq,
        )
    )
    bad = len(parsed.issues) / n_eq if n_eq else 1.0
    checks.append(
        _check(
            "file.unparseable_fraction",
            bad <= MAX_UNPARSEABLE_FRACTION,
            "Few enough unreadable rows",
            MAX_UNPARSEABLE_FRACTION,
            round(bad, 4),
        )
    )
    return checks


def _row_problem(b: DailyBar) -> tuple[str, str] | None:
    if min(b.open, b.high, b.low, b.close) <= 0:
        return "bar.prices_positive", "a price is zero or negative"
    if not (b.low <= min(b.open, b.close) and b.high >= max(b.open, b.close) and b.low <= b.high):
        return (
            "bar.ohlc_consistent",
            f"OHLC inconsistent (O={b.open} H={b.high} L={b.low} C={b.close})",
        )
    if b.volume < 0:
        return "bar.volume_nonnegative", "negative volume"
    return None


def _row_flags(b: DailyBar) -> list[tuple[str, str]]:
    flags = []
    if b.prev_close > 0 and abs(b.close / b.prev_close - 1) > PRICE_JUMP_LIMIT:
        flags.append(
            (
                "bar.price_jump",
                f"close moved {b.close / b.prev_close - 1:+.1%} vs previous close;"
                " possible corporate action",
            )
        )
    if b.volume == 0:
        flags.append(("bar.zero_volume", "no shares traded"))
    if not ISIN_RE.match(b.isin):
        flags.append(("bar.isin_format", "ISIN is not in the expected IN########## format"))
    return flags


def validate(
    parsed: DailyBarBatch, *, name_date: date | None, today: date, calendar: NseCalendar
) -> ValidationReport:
    report = ValidationReport(
        trade_date=parsed.trade_date, file_checks=_file_checks(parsed, name_date, today, calendar)
    )
    if not report.file_ok:
        return report
    for issue in parsed.issues:
        report.rejected.append(RowFinding(issue.symbol, "", "bar.parseable", issue.problem))
    counts = Counter((b.symbol, b.series) for b in parsed.bars)
    for b in parsed.bars:
        if counts[(b.symbol, b.series)] > 1:
            report.rejected.append(
                RowFinding(
                    b.symbol, b.series, "bar.unique", "symbol appears more than once in this series"
                )
            )
            continue
        problem = _row_problem(b)
        if problem:
            report.rejected.append(RowFinding(b.symbol, b.series, *problem))
            continue
        report.accepted.append(b)
        for rule_id, msg in _row_flags(b):
            report.flagged.append(RowFinding(b.symbol, b.series, rule_id, msg))
    return report
