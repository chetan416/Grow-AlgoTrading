"""M1 environment report and sustained-load benchmark for the MacBook Air M4.

Usage:
    uv run python tools/env_report.py [--seconds 60] [--workers 4] [--no-bench]

Prints a Markdown report to stdout. Read-only: changes no system settings.

The benchmark answers two questions from the research (G15 §2.3, §2.13):
1. Does NumPy use Apple Accelerate, and how fast is one process?
2. How much does sustained all-core load slow down over time on a fanless
   chassis (thermal throttling)? Workers pin BLAS to one thread each, as the
   backtest runner will, to avoid thread oversubscription.
"""

from __future__ import annotations

import argparse
import os
import platform
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from importlib.metadata import version
from pathlib import Path

import numpy as np

from growalgo.system.preflight import GIB, all_passed, run_preflight

ROOT = Path(__file__).resolve().parent.parent
MATRIX_N = 512
WINDOW_S = 10.0
# Single-thread BLAS settings for worker processes (G15 §2.3).
WORKER_ENV = {"VECLIB_MAXIMUM_THREADS": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, check=False, timeout=10
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unavailable ({exc})"


def _blas_name() -> str:
    try:
        cfg = np.show_config(mode="dicts")
        return str(cfg["Build Dependencies"]["blas"]["name"])
    except (KeyError, TypeError) as exc:
        return f"unknown ({exc})"


def _matmul_windows(seconds: float, n: int = MATRIX_N) -> list[float]:
    """Run float64 matmuls for ``seconds``; return GFLOP/s for each WINDOW_S window."""
    rng = np.random.default_rng(0)
    a = rng.standard_normal((n, n))
    b = rng.standard_normal((n, n))
    flop_per_op = 2.0 * n**3
    windows: list[float] = []
    start = time.perf_counter()
    window_start, ops = start, 0
    while (now := time.perf_counter()) - start < seconds:
        a @ b
        ops += 1
        if now - window_start >= WINDOW_S:
            windows.append(ops * flop_per_op / (now - window_start) / 1e9)
            window_start, ops = now, 0
    return windows


def _bench_parallel(seconds: float, workers: int) -> list[float]:
    """Run ``workers`` single-threaded processes; return summed GFLOP/s per window."""
    saved = {k: os.environ.get(k) for k in WORKER_ENV}
    os.environ.update(WORKER_ENV)  # inherited by spawned workers before they import numpy
    try:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            per_worker = list(pool.map(_matmul_windows, [seconds] * workers))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    length = min(len(w) for w in per_worker)
    return [sum(w[i] for w in per_worker) for i in range(length)]


def _fmt_series(series: list[float]) -> str:
    if not series:
        return "no complete windows"
    drop = (1 - series[-1] / series[0]) * 100 if series[0] else 0.0
    values = ", ".join(f"{v:.0f}" for v in series)
    return f"{values} GFLOP/s (first→last change: {-drop:+.1f}%)"


def report(seconds: float, workers: int, bench: bool) -> str:
    lines = ["# M1 Environment Report", ""]
    lines.append(f"- Generated: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    lines.append("")
    lines.append("## Platform")
    lines.append(f"- CPU: {_run(['/usr/sbin/sysctl', '-n', 'machdep.cpu.brand_string'])}")
    perf = _run(["/usr/sbin/sysctl", "-n", "hw.perflevel0.physicalcpu"])
    eff = _run(["/usr/sbin/sysctl", "-n", "hw.perflevel1.physicalcpu"])
    lines.append(f"- Cores: {perf} performance + {eff} efficiency")
    mem = int(_run(["/usr/sbin/sysctl", "-n", "hw.memsize"]) or 0)
    lines.append(f"- Memory: {mem / GIB:.0f} GiB")
    lines.append(f"- macOS: {platform.mac_ver()[0]}")
    lines.append(f"- Power: {_run(['/usr/bin/pmset', '-g', 'batt']).splitlines()[0:2]}")
    low_power = [
        ln.strip() for ln in _run(["/usr/bin/pmset", "-g"]).splitlines() if "lowpowermode" in ln
    ]
    lines.append(f"- Low Power Mode: {low_power or 'not reported'}")
    lines.append("")
    lines.append("## Python environment")
    lines.append(f"- Interpreter: `{sys.executable}`")
    lines.append(f"- Version: {platform.python_version()} ({platform.machine()})")
    lines.append(f"- NumPy {np.__version__}, BLAS backend: **{_blas_name()}**")
    for pkg in ("pandas", "pyarrow", "duckdb", "httpx", "pydantic", "keyring"):
        lines.append(f"- {pkg} {version(pkg)}")
    lines.append(f"- SQLite linked into Python: {sqlite3.sqlite_version}")
    lines.append("")
    lines.append("## Preflight")
    results = run_preflight(ROOT)
    for r in results:
        lines.append(f"- {'PASS' if r.ok else 'FAIL'} `{r.name}`: {r.detail}")
    lines.append(f"- Overall: **{'PASS' if all_passed(results) else 'FAIL'}**")
    if bench:
        lines.append("")
        lines.append(
            f"## Benchmark ({MATRIX_N}x{MATRIX_N} float64 matmul, {WINDOW_S:.0f}s windows)"
        )
        single = _matmul_windows(seconds)
        lines.append(f"- 1 process, default BLAS threads: {_fmt_series(single)}")
        par = _bench_parallel(seconds, workers)
        lines.append(f"- {workers} processes, 1 BLAS thread each: {_fmt_series(par)}")
        lines.append(f"- Thermal state after run: `{_run(['/usr/bin/pmset', '-g', 'therm'])}`")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, default=60.0, help="duration of each phase")
    parser.add_argument("--workers", type=int, default=4, help="parallel worker processes")
    parser.add_argument("--no-bench", action="store_true", help="skip the benchmark")
    args = parser.parse_args()
    print(report(args.seconds, args.workers, not args.no_bench))


if __name__ == "__main__":
    main()
