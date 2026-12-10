"""NSE equity session phase from the IST clock and the NSE holiday calendar.

Times: pre-open 09:00-09:15, continuous 09:15-15:30, closing session to 16:00.
The calendar's holiday list is only as complete as ``nse_holidays.json``; the
note says when a year's list is unverified.
"""

from __future__ import annotations

from datetime import datetime, time

from growalgo.controlcenter.schemas import MarketSession, SessionPhase
from growalgo.domain.calendar import IST, NseCalendar

PRE_OPEN, OPEN, CLOSE, POST_END = time(9, 0), time(9, 15), time(15, 30), time(16, 0)
SATURDAY = 5


def market_session(now: datetime, calendar: NseCalendar | None = None) -> MarketSession:
    cal = calendar or NseCalendar.bundled()
    local = now.astimezone(IST)
    t = local.time()
    holiday = cal.holiday_name(local.date())
    phase: SessionPhase
    if local.weekday() >= SATURDAY:
        phase = "WEEKEND"
    elif holiday is not None:
        phase = "HOLIDAY"
    elif PRE_OPEN <= t < OPEN:
        phase = "PRE_OPEN"
    elif OPEN <= t < CLOSE:
        phase = "OPEN"
    elif CLOSE <= t < POST_END:
        phase = "POST_CLOSE"
    else:
        phase = "CLOSED"
    if holiday:
        note = f"NSE holiday: {holiday}"
    elif cal.is_verified(local.year):
        note = "NSE calendar verified for this year"
    else:
        note = (
            f"NSE holiday list for {local.year} is incomplete; a holiday may show as a trading day"
        )
    return MarketSession(phase=phase, now_ist=local.strftime("%Y-%m-%d %H:%M:%S IST"), note=note)
