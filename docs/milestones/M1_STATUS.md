# M1 — Mac Environment Inspection and Development Setup

> **Started:** 2026-12-10 · **Status:** In progress
> **Traceability:** T-01 … T-07 in [RESEARCH_TO_IMPLEMENTATION_MATRIX.md](../research/RESEARCH_TO_IMPLEMENTATION_MATRIX.md)

## 1. Objective

Give the project a reproducible, native-arm64 Python environment with quality tooling, version control and an automated environment check. **No trading code, no broker connection, no market data.**

## 2. Scope

| In scope | Out of scope (later milestone) |
| :--- | :--- |
| `git init` + protective `.gitignore` | Commits (owner decides when) |
| uv-managed CPython 3.12 (arm64) in `.venv` | Groww SDK (`growwapi`) — M3, after reading its source |
| `pyproject.toml` + `uv.lock`: numpy, pandas, pyarrow, duckdb, httpx, pydantic, pydantic-settings, keyring | Streamlit (M11), scipy/statsmodels (M8), polars (M5 if needed) |
| Dev tools: pytest, pytest-asyncio, hypothesis, ruff, mypy | Pre-commit secret-scanning hook (M2) |
| `growalgo.system.preflight`: arm64, Python version, disk, memory/swap checks (reused later as startup guards) | LaunchAgents (M10) |
| `tools/env_report.py`: environment report + short CPU/thermal benchmark | Changing macOS settings (owner actions) |

## 3. Failure scenarios considered

| Scenario | Guard |
| :--- | :--- |
| Interpreter silently runs under Rosetta (universal2 python.org build) | Use uv-managed arm64 build; preflight asserts `arm64` |
| A wheel missing for arm64 → source build or x86 fallback | `uv sync` must succeed with binary wheels only; report lists each package's platform |
| NumPy not linked to Apple Accelerate | Report prints BLAS backend |
| BLAS thread oversubscription in parallel backtests | Benchmark workers set `VECLIB_MAXIMUM_THREADS=1` |
| Disk fills up again | Preflight fails below a configurable free-space threshold |
| Secrets accidentally committed later | `.gitignore` covers env files, DBs, data, logs, keys |

## 4. Acceptance criteria

1. `uv sync --locked` succeeds; `.venv/bin/python` is arm64-only, CPython 3.12.x.
2. `ruff check`, `ruff format --check`, `mypy --strict src`, and `pytest` all pass.
3. Preflight tests cover pass and fail paths for arch, disk, and memory checks.
4. Environment report generated and its results recorded below.
5. `.gitignore` verified to ignore `.env`, `*.db`, `data/`, `logs/`.
6. Owner actions listed (OS settings Claude must not change).

## 5. Results (2026-12-10)

### 5.1 Acceptance criteria

| # | Criterion | Result |
| :-- | :--- | :---: |
| 1 | `uv sync --locked` succeeds; arm64-only CPython 3.12.x | ✅ CPython **3.12.16**, `Mach-O 64-bit executable arm64` (no x86 slice) |
| 2 | ruff format, ruff check, mypy --strict, pytest pass | ✅ 5 files clean; mypy strict clean; **26 tests passed** |
| 3 | Preflight tests cover pass and fail paths | ✅ arch, Python version, disk, swap parsing, swap check, fail-closed on unreadable swap and on empty results |
| 4 | Environment report generated | ✅ see §5.2 |
| 5 | `.gitignore` verified | ✅ `.env`, `.env.local`, `*.db`, `data/`, `logs/`, `secrets/`, `*.parquet`, `.venv/` ignored; `.env.example` trackable |
| 6 | Owner actions listed | ✅ §6 |

### 5.2 Measured environment

| Item | Value |
| :--- | :--- |
| Interpreter | `.venv/bin/python` → uv-managed CPython 3.12.16, arm64 |
| NumPy | 2.5.5, BLAS backend **Apple Accelerate** (T-05 ✅) |
| pandas / pyarrow / duckdb | 3.1.2 / 26.0.1 / 2.0.1 |
| httpx / pydantic / keyring | 0.29.0 / 2.14.4 / 25.7.0 |
| SQLite linked into Python | **3.54.1** (the old python.org 3.12.1 linked 3.43.1 → contradiction C-11 resolved by the runtime change) |
| `.venv` size | 359 MB |
| Free disk | 44.7 GiB after install |
| Swap in use | 8.24 GiB (still high — see §6) |

### 5.3 Benchmark (512×512 float64 matmul, 60 s per phase, 10 s windows, on battery)

| Phase | GFLOP/s per window | Change first→last |
| :--- | :--- | :---: |
| 1 process, Accelerate default threads | 438, 442, 442, 440, 436 | −0.4% |
| 4 processes, 1 BLAS thread each | 501, 494, 488, 483, 481 | −4.1% |

No thermal or performance warning was recorded afterwards.

**What this tells us:**
- Matrix math through Accelerate runs on Apple's matrix coprocessor. **One process already gets ~88% of what four processes get**, so multiprocessing helps little for vectorised NumPy work. Parallel workers are worth it mainly for Python-level loops (for example, event-driven backtests over many parameter sets). This refines G15's "use 4 workers" advice.
- One minute is too short to see the 15–25% sustained throttling that G15 estimates for 5–10 minute loads. **T-07 stays open** and will be measured with a real backtest workload in M8.

### 5.4 Not done in M1 (deliberately)

- No Git commit (awaiting owner instruction).
- Pre-commit secret-scanning hook → M2.
- Groww SDK, Streamlit, scipy/statsmodels, polars → added in the milestones that use them.
- No macOS settings changed.

### 5.5 Observations

- An empty `deliverables/` directory (created 18:07) exists at the repo root; it is not used.
- A `.env.example` (created 18:15, not by Claude) holds empty credential placeholders. It conflicts with the Keychain-only secrets design; reconcile in M2.
- The current active power profile reports `lowpowermode 0`, while `pmset -g custom` earlier showed `1` for both profiles — re-check on AC power.
- The default swap threshold (12 GiB) passes on this machine today. It should be tuned in M2 configuration once we know the normal working level.

## 6. Owner Actions (Claude does not change system settings)

| # | Action | Why |
| :-- | :--- | :--- |
| O1 | Turn off **automatic installation of macOS updates** (System Settings → General → Software Update → Automatic Updates) | Prevents restarts during paper-trading sessions (R-15) |
| O2 | Stop the **Redis** and **Ollama** background services (`brew services stop redis`; quit Ollama) or uninstall them | They use RAM and are not part of this project (R-18) |
| O3 | Close unused Chrome tabs / AI desktop apps during research sessions | Swap is at 8.2 GiB (R-14) |
| O4 | Check your public IP type (router WAN IP vs public IP) and whether wired Ethernet is possible | Needed later for LIVE static IP decision (T-53) |
| O5 | Decide whether to keep the empty `deliverables/` folder and the `.env.example` file | Housekeeping |
| O6 | Decide when to make the first Git commit | Claude commits only on request |
