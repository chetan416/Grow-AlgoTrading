"""Host telemetry for Module I (System Health), built on the M1 preflight checks.

Everything is read with macOS tools (``sysctl``, ``ps``) and short timeouts;
anything that cannot be read is reported as unknown, never guessed. Results
are cached for a few seconds so a busy dashboard cannot hammer the host.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from growalgo.config.settings import Settings
from growalgo.controlcenter.schemas import (
    Check,
    DiskInfo,
    HealthMetrics,
    HostInfo,
    MemoryInfo,
    ProcessInfo,
)
from growalgo.system.preflight import (
    GIB,
    PreflightThresholds,
    all_passed,
    read_swapusage,
    run_preflight,
)

MIB = 1024 * 1024
RSS_BUDGETS = {  # SYSTEM_ARCHITECTURE.md §7
    "P1_MARKET_DATA": 300 * MIB,
    "P2_TRADING_ENGINE": 600 * MIB,
    "P3_CONTROL_CENTER": 250 * MIB,
}
_SYSCTL = "/usr/sbin/sysctl"
_PS = "/bin/ps"
PressureLevel = Literal["NORMAL", "WARN", "CRITICAL", "UNKNOWN"]
_PRESSURE: dict[int, PressureLevel] = {1: "NORMAL", 2: "WARN", 4: "CRITICAL"}
CACHE_SECONDS = 5.0
_NOT_YET: tuple[Literal["P1_MARKET_DATA", "P2_TRADING_ENGINE"], ...] = (
    "P1_MARKET_DATA",
    "P2_TRADING_ENGINE",
)


def _run(argv: list[str]) -> str | None:
    if not Path(argv[0]).exists():
        return None
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=2, check=True)  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def _sysctl_int(name: str) -> int | None:
    value = _run([_SYSCTL, "-n", name])
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def memory_pressure() -> PressureLevel:
    level = _sysctl_int("kern.memorystatus_vm_pressure_level")
    return _PRESSURE.get(level, "UNKNOWN") if level is not None else "UNKNOWN"


def rss_bytes(pid: int) -> int | None:
    value = _run([_PS, "-o", "rss=", "-p", str(pid)])
    try:
        return int(value) * 1024 if value else None
    except ValueError:
        return None


def collect(settings: Settings, started_monotonic: float) -> HealthMetrics:
    thresholds = PreflightThresholds(
        min_free_disk_bytes=int(settings.min_free_disk_gb * GIB),
        max_swap_used_bytes=int(settings.max_swap_used_gb * GIB),
    )
    disk_path = settings.data_dir if settings.data_dir.exists() else Path.cwd()
    preflight = run_preflight(disk_path, thresholds)
    usage = shutil.disk_usage(disk_path)
    swap_used: int | None
    swap_total: int | None
    try:
        swap = read_swapusage()
        swap_used, swap_total = swap.used, swap.total
    except (OSError, ValueError, RuntimeError):
        swap_used = swap_total = None
    try:
        load = os.getloadavg()
    except OSError:
        load = None

    pid = os.getpid()
    p3 = ProcessInfo(
        process="P3_CONTROL_CENTER",
        running=True,
        pid=pid,
        rss_bytes=rss_bytes(pid),
        rss_budget_bytes=RSS_BUDGETS["P3_CONTROL_CENTER"],
        uptime_s=round(time.monotonic() - started_monotonic, 1),
        detail="this process",
    )
    not_yet = [
        ProcessInfo(
            process=name,
            running=None,
            pid=None,
            rss_bytes=None,
            rss_budget_bytes=RSS_BUDGETS[name],
            uptime_s=None,
            detail="not built yet; reports heartbeats from M4",
        )
        for name in _NOT_YET
    ]
    return HealthMetrics(
        host=HostInfo(
            machine=platform.machine(),
            python_version=sys.version.split()[0],
            cpu_count=os.cpu_count(),
            load_avg=(round(load[0], 2), round(load[1], 2), round(load[2], 2)) if load else None,
        ),
        memory=MemoryInfo(
            total_bytes=_sysctl_int("hw.memsize"),
            pressure=memory_pressure(),
            swap_used_bytes=swap_used,
            swap_total_bytes=swap_total,
        ),
        disk=DiskInfo(
            path=str(disk_path),
            free_bytes=usage.free,
            total_bytes=usage.total,
            min_free_bytes=thresholds.min_free_disk_bytes,
        ),
        processes=(*not_yet, p3),
        preflight=tuple(Check(name=r.name, ok=r.ok, detail=r.detail) for r in preflight),
        preflight_ok=all_passed(preflight),
    )


class CachedTelemetry:
    def __init__(
        self,
        settings: Settings,
        *,
        collector: Callable[[Settings, float], HealthMetrics] = collect,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._collector = collector
        self._now = now
        self._started = now()
        self._lock = threading.Lock()
        self._value: HealthMetrics | None = None
        self._at = 0.0

    def get(self) -> HealthMetrics:
        with self._lock:
            if self._value is None or self._now() - self._at > CACHE_SECONDS:
                self._value = self._collector(self._settings, self._started)
                self._at = self._now()
            return self._value
