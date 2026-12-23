"""NSE capital-market trading calendar (weekends + notified holidays).

Holidays come from ``nse_holidays.json``. Only dates checked against an NSE
circular belong there; each year carries a ``verified`` flag so the UI can say
when the list is incomplete. An incomplete list never invents a trading day as
"missing data" silently: callers report such days as "missing, or a holiday not
in the calendar".
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from importlib import resources
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
SATURDAY = 5
# NSE publishes the CM bhavcopy in the evening; before this we do not expect
# today's file. Conservative so the "stale" reminder is not premature.
EXPECT_TODAYS_FILE_AFTER = time(19, 0)


@dataclass(frozen=True, slots=True)
class HolidayYear:
    year: int
    verified: bool
    source: str
    holidays: dict[date, str]


class NseCalendar:
    def __init__(self, years: dict[int, HolidayYear]) -> None:
        self._years = years

    @classmethod
    def bundled(cls) -> NseCalendar:
        raw = json.loads(resources.files(__package__).joinpath("nse_holidays.json").read_text())
        years = {
            int(y): HolidayYear(
                year=int(y),
                verified=bool(v["verified"]),
                source=str(v["source"]),
                holidays={date.fromisoformat(d): str(n) for d, n in v["holidays"].items()},
            )
            for y, v in raw["years"].items()
        }
        return cls(years)

    def holiday_name(self, d: date) -> str | None:
        y = self._years.get(d.year)
        return y.holidays.get(d) if y else None

    def is_verified(self, year: int) -> bool:
        y = self._years.get(year)
        return y is not None and y.verified

    def is_trading_day(self, d: date) -> bool:
        return d.weekday() < SATURDAY and self.holiday_name(d) is None

    def previous_trading_day(self, d: date) -> date:
        d -= timedelta(days=1)
        while not self.is_trading_day(d):
            d -= timedelta(days=1)
        return d

    def next_trading_day(self, d: date) -> date:
        d += timedelta(days=1)
        while not self.is_trading_day(d):
            d += timedelta(days=1)
        return d

    def expected_latest(self, now: datetime) -> date:
        """The most recent trading day whose bhavcopy should exist by ``now``."""
        local = now.astimezone(IST)
        today = local.date()
        if self.is_trading_day(today) and local.time() >= EXPECT_TODAYS_FILE_AFTER:
            return today
        return self.previous_trading_day(today)

    def trading_days(self, start: date, end: date) -> list[date]:
        out, d = [], start
        while d <= end:
            if self.is_trading_day(d):
                out.append(d)
            d += timedelta(days=1)
        return out
