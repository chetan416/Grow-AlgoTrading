"""NSE equity session phase from the IST clock.

Times: pre-open 09:00-09:15, continuous 09:15-15:30, closing session to 16:00.
Exchange holidays are NOT known yet (calendar arrives with market data, M4), so
a holiday on a weekday is shown by clock time with an explicit note.
"""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from growalgo.controlcenter.schemas import MarketSession, SessionPhase

IST = ZoneInfo("Asia/Kolkata")
PRE_OPEN, OPEN, CLOSE, POST_END = time(9, 0), time(9, 15), time(15, 30), time(16, 0)
SATURDAY = 5
NOTE = "By IST clock only; NSE holiday calendar not loaded yet (M4)"


def market_session(now: datetime) -> MarketSession:
    local = now.astimezone(IST)
    t = local.time()
    phase: SessionPhase
    if local.weekday() >= SATURDAY:
        phase = "WEEKEND"
    elif PRE_OPEN <= t < OPEN:
        phase = "PRE_OPEN"
    elif OPEN <= t < CLOSE:
        phase = "OPEN"
    elif CLOSE <= t < POST_END:
        phase = "POST_CLOSE"
    else:
        phase = "CLOSED"
    return MarketSession(phase=phase, now_ist=local.strftime("%Y-%m-%d %H:%M:%S IST"), note=NOTE)
