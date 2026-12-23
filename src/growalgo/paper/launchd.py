"""launchd job files for the paper jobs (ADR-0014).

Written for the owner to install; this module never installs or loads them.
The times in ``config/paper.json`` are IST and launchd uses the Mac's local
time, so the files are refused unless the Mac's time zone has IST's offset
(Asia/Kolkata has no daylight saving: equal today means equal all year only
if the local zone has none either, which is checked over a whole year).

A calendar job missed while the Mac slept runs once on wake (``launchd.plist(5)``).
The morning job then finds it is past 09:15 and records MISSED (D5).
"""

from __future__ import annotations

import plistlib
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from growalgo.paper.config import Schedule

IST = ZoneInfo("Asia/Kolkata")
LABEL = "com.quantpilot.paper"
EVENING_LABEL = f"{LABEL}-evening"
MORNING_LABEL = f"{LABEL}-morning"


class TimeZoneError(RuntimeError):
    """The Mac's local time is not IST all year: the schedule would be wrong."""


def local_is_ist(year: int = 2027) -> bool:
    """True when the local time zone has IST's offset on every day of ``year``."""
    start = datetime(year, 1, 1, 12, tzinfo=UTC)
    ist = timedelta(hours=5, minutes=30)
    for d in range(0, 366, 1):
        local = (start + timedelta(days=d)).astimezone()
        if local.utcoffset() != ist:
            return False
    return True


def _interval(t: time) -> dict[str, int]:
    return {"Hour": t.hour, "Minute": t.minute}


def job(label: str, program: Path, args: list[str], times: list[time], root: Path) -> bytes:
    logs = root / "data" / "logs"
    return plistlib.dumps(
        {
            "Label": label,
            "ProgramArguments": [str(program), *args],
            "WorkingDirectory": str(root),  # config/ and .env are read from here
            "StartCalendarInterval": [_interval(t) for t in times],
            "StandardOutPath": str(logs / f"{label}.log"),
            "StandardErrorPath": str(logs / f"{label}.log"),
            "ProcessType": "Background",
            "LowPriorityIO": True,
            "RunAtLoad": False,
        }
    )


def write_jobs(schedule: Schedule, *, program: Path, root: Path, out: Path) -> list[Path]:
    """Write the evening and morning job files into ``out``; returns their paths."""
    if not local_is_ist():
        raise TimeZoneError(
            "this Mac's time zone is not IST (+05:30) all year; the paper schedule is in IST"
            " and launchd uses local time. Set the time zone to Asia/Kolkata, or convert the"
            " times by hand"
        )
    out.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    (root / "data" / "logs").mkdir(parents=True, exist_ok=True)
    files = {
        EVENING_LABEL: (["run", "evening"], [time.fromisoformat(t) for t in schedule.evening]),
        MORNING_LABEL: (["run", "morning"], [schedule.morning_at]),
    }
    paths = []
    for label, (args, times) in files.items():
        p = out / f"{label}.plist"
        p.write_bytes(job(label, program, args, times, root))
        paths.append(p)
    return paths
