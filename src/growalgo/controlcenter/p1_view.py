"""What P3 can honestly say about P1 from ``market.db`` (read-only).

A heartbeat older than ``HEARTBEAT_FRESH_S`` means P1 is not running (or hung):
its services are shown DISCONNECTED with the age, never as RUNNING.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from growalgo.controlcenter.schemas import (
    ComponentStatus,
    IngestedFileView,
    MarketDataStatus,
    ProcessInfo,
)
from growalgo.controlcenter.telemetry import RSS_BUDGETS, rss_bytes
from growalgo.domain.calendar import NseCalendar
from growalgo.observability.services import ServiceStatus
from growalgo.storage.market_db import Heartbeat, MarketReader

HEARTBEAT_FRESH_S = 30.0
MISSING_DAYS_SHOWN = 30
P1: Literal["P1_MARKET_DATA"] = "P1_MARKET_DATA"


def _age(hb: Heartbeat, now: datetime) -> float:
    return max(0.0, (now - hb.at).total_seconds())


def service_status(hb: Heartbeat | None, now: datetime) -> tuple[ServiceStatus, str]:
    if hb is None:
        return ServiceStatus.DISCONNECTED, "No heartbeat yet: P1 has not run"
    if hb.status == "STOPPED":
        return ServiceStatus.DISCONNECTED, "P1 was stopped"
    age = _age(hb, now)
    if age > HEARTBEAT_FRESH_S:
        return ServiceStatus.DISCONNECTED, f"Last heartbeat {age:.0f}s ago; P1 may have crashed"
    if hb.status == "PAUSED":
        return ServiceStatus.PAUSED, hb.detail
    return ServiceStatus.RUNNING, hb.detail


@dataclass(frozen=True, slots=True)
class P1Liveness:
    running: bool | None
    pid: int | None
    last: datetime | None
    detail: str


def p1_liveness(heartbeats: dict[str, Heartbeat], now: datetime) -> P1Liveness:
    if not heartbeats:
        return P1Liveness(None, None, None, "P1 has not run yet (start it with make run)")
    newest = max(heartbeats.values(), key=lambda h: h.at)
    status, detail = service_status(newest, now)
    running = status in (ServiceStatus.RUNNING, ServiceStatus.PAUSED)
    return P1Liveness(running, newest.pid if running else None, newest.at, detail)


def p1_component(live: P1Liveness) -> ComponentStatus:
    state: Literal["RUNNING", "NOT_RUNNING", "UNKNOWN"] = (
        "UNKNOWN" if live.running is None else "RUNNING" if live.running else "NOT_RUNNING"
    )
    return ComponentStatus(component=P1, state=state, last_heartbeat=live.last, detail=live.detail)


def p1_process(live: P1Liveness) -> ProcessInfo:
    return ProcessInfo(
        process=P1,
        running=live.running,
        pid=live.pid,
        rss_bytes=rss_bytes(live.pid) if live.pid else None,
        rss_budget_bytes=RSS_BUDGETS[P1],
        uptime_s=None,
        detail=live.detail,
    )


def market_status(
    reader: MarketReader, calendar: NseCalendar, now: datetime, inbox: str
) -> MarketDataStatus:
    expected = calendar.expected_latest(now)
    dates = reader.accepted_dates()
    latest: date | None = dates[-1] if dates else None
    missing: list[date] = []
    if dates:
        have = set(dates)
        missing = [d for d in calendar.trading_days(dates[0], expected) if d not in have]
    verified = calendar.is_verified(expected.year)
    files = reader.files()
    return MarketDataStatus(
        available=reader.available,
        source="NSE CM bhavcopy, downloaded manually by the owner (NSE terms forbid automation)",
        inbox_path=inbox,
        latest_trade_date=latest,
        expected_trade_date=expected,
        stale=latest is None or latest < expected,
        calendar_verified=verified,
        calendar_note=(
            "Holiday list verified"
            if verified
            else "Holiday list incomplete: a 'missing' day may be an unlisted NSE holiday"
        ),
        accepted_days=len(dates),
        bar_count=reader.bar_count(),
        missing_days=tuple(missing[-MISSING_DAYS_SHOWN:]),
        recent_files=tuple(
            IngestedFileView(
                file_name=f.file_name,
                trade_date=f.trade_date,
                received_at=f.received_at,
                status=f.status,  # type: ignore[arg-type]
                total_rows=f.total_rows,
                accepted=f.accepted,
                rejected=f.rejected,
                flagged=f.flagged,
                detail=f.detail,
                trace_id=f.trace_id,
            )
            for f in files
        ),
    )
