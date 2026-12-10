"""Startup preflight checks for the host machine.

Every long-running process (market data, trading engine, monitoring) calls
:func:`run_preflight` before doing any work. If a check fails, the caller must
refuse to start in PAPER or LIVE mode ("fail closed", CLAUDE.md §9).

Checks are pure functions with injectable inputs so they can be unit-tested
without depending on the machine the tests run on.

Traceability: T-02 (arm64), T-06 (memory/swap), T-01/R-13 (disk) in
docs/research/RESEARCH_TO_IMPLEMENTATION_MATRIX.md.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

GIB = 1024**3
MIB = 1024**2

_SYSCTL = "/usr/sbin/sysctl"
_SWAP_UNITS = {"K": 1024, "M": MIB, "G": GIB}
_SWAP_FIELD = re.compile(r"(total|used|free)\s*=\s*([\d.]+)([KMG])")


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Outcome of one preflight check."""

    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class PreflightThresholds:
    """Limits used by :func:`run_preflight`. Values are defaults, not facts."""

    min_free_disk_bytes: int = 10 * GIB
    max_swap_used_bytes: int = 12 * GIB
    min_python: tuple[int, int] = (3, 12)


@dataclass(frozen=True, slots=True)
class SwapUsage:
    """Swap usage in bytes, as reported by ``sysctl vm.swapusage``."""

    total: int
    used: int
    free: int


def check_architecture(machine: str | None = None) -> CheckResult:
    """Pass only on native Apple Silicon / ARM64.

    An x86_64 result on a Mac means the interpreter runs under Rosetta 2,
    which is slower and indicates the wrong Python was launched.
    """
    arch = machine if machine is not None else platform.machine()
    ok = arch == "arm64"
    detail = f"machine={arch}" + ("" if ok else " (expected arm64; Rosetta or wrong interpreter?)")
    return CheckResult("architecture", ok, detail)


def check_python_version(
    version: tuple[int, int] | None = None, minimum: tuple[int, int] = (3, 12)
) -> CheckResult:
    """Pass if the running Python is at least ``minimum``."""
    current = version if version is not None else (sys.version_info.major, sys.version_info.minor)
    ok = current >= minimum
    return CheckResult(
        "python_version",
        ok,
        f"python={current[0]}.{current[1]} minimum={minimum[0]}.{minimum[1]}",
    )


def check_free_disk(path: Path, min_free_bytes: int, free_bytes: int | None = None) -> CheckResult:
    """Pass if the volume holding ``path`` has at least ``min_free_bytes`` free.

    A full disk makes SQLite fail with ``SQLITE_FULL`` and stops macOS from
    growing swap, so the trading engine must not start when space is low.
    """
    free = free_bytes if free_bytes is not None else shutil.disk_usage(path).free
    ok = free >= min_free_bytes
    return CheckResult(
        "free_disk",
        ok,
        f"free={free / GIB:.1f} GiB minimum={min_free_bytes / GIB:.1f} GiB path={path}",
    )


def parse_swapusage(text: str) -> SwapUsage:
    """Parse ``sysctl -n vm.swapusage`` output.

    Example input: ``total = 9216.00M  used = 8476.56M  free = 739.44M  (encrypted)``

    Raises:
        ValueError: if any of total/used/free is missing.
    """
    values: dict[str, int] = {}
    for key, number, unit in _SWAP_FIELD.findall(text):
        values[key] = int(float(number) * _SWAP_UNITS[unit])
    missing = {"total", "used", "free"} - values.keys()
    if missing:
        raise ValueError(f"unrecognised vm.swapusage output; missing {sorted(missing)}: {text!r}")
    return SwapUsage(total=values["total"], used=values["used"], free=values["free"])


def read_swapusage() -> SwapUsage:
    """Read current swap usage from the macOS kernel."""
    out = subprocess.run(  # noqa: S603 - fixed absolute path, no user input
        [_SYSCTL, "-n", "vm.swapusage"], capture_output=True, text=True, check=True, timeout=5
    ).stdout
    return parse_swapusage(out)


def check_swap(max_used_bytes: int, usage: SwapUsage | None = None) -> CheckResult:
    """Pass if swap in use is below ``max_used_bytes``.

    Heavy swap use means the machine is short of memory; latency becomes
    unpredictable and processes may be killed.
    """
    try:
        swap = usage if usage is not None else read_swapusage()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return CheckResult("swap", False, f"could not read swap usage: {exc}")
    ok = swap.used <= max_used_bytes
    return CheckResult(
        "swap",
        ok,
        f"used={swap.used / GIB:.2f} GiB of {swap.total / GIB:.2f} GiB "
        f"maximum={max_used_bytes / GIB:.1f} GiB",
    )


def run_preflight(
    data_dir: Path, thresholds: PreflightThresholds | None = None
) -> list[CheckResult]:
    """Run every host check. Callers must treat any failed result as fatal."""
    t = thresholds or PreflightThresholds()
    return [
        check_architecture(),
        check_python_version(minimum=t.min_python),
        check_free_disk(data_dir, t.min_free_disk_bytes),
        check_swap(t.max_swap_used_bytes),
    ]


def all_passed(results: list[CheckResult]) -> bool:
    """True only if at least one check ran and every check passed (fail closed)."""
    return bool(results) and all(r.ok for r in results)
