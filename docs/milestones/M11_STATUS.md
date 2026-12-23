# M11 — Control Center completion (status)

> **Status:** In progress. Plan [M11_PLAN.md](M11_PLAN.md), approved 2026-12-23 (D1–D6). Also approved the same day: paper jobs may peak at 1 GB (ADR-0014 amended).

## Step 1: decisions and the chart library

- ADR-0015 records D1–D3:
  - **Recharts 3.11.3**, pinned with `react-is` 19.3.1. MIT; its runtime dependencies are MIT, ISC or BSD-3-Clause; no known vulnerabilities at install;
  - no candlestick charts yet;
  - settings read-only.
- ADR-0014 amended to 1 GB; SYSTEM_ARCHITECTURE §7 and M10 criterion 9 updated to match.

## Step 2: the records the pages need (trading.db schema 4)

- **`declined_candidates`**: every entry the allocator turned down in an evening (strategy, symbol, decision such as `STRATEGY_MAX_POSITIONS`, detail).
  - One row per (signal session, strategy, symbol), so a rerun of the step records nothing twice.
  - A by-product only: the replay does not read it.
- **`job_run_events`**: a START row once a job holds the lock and its account exists, and an END row with `OK`, `BLOCKED` or `FAILED: <error>` and the peak memory (MB).
  - A process killed outright (power loss, `kill -9`) leaves a START with no END, and the Health page will show it as "did not finish".
  - `replay` and `status` write nothing, so they leave no rows.
- **Tests** (`tests/test_paper_jobs.py`, 3 new):
  - a declined candidate recorded once, with the replay still matching;
  - job runs recorded with their outcomes (OK, BLOCKED) and a real memory figure;
  - nothing recorded before paper has started.

## Step 3: the read-only API

- **Four new endpoints:** `/paper/overview`, `/paper/signals`, `/paper/performance` and `/health/jobs`. `/settings` also gains the config files in force. API_CONTRACTS §5 lists them, and the schemas are exported to `shared/contracts/api/`.
- **The views are built in `controlcenter/paper_views.py`, from the records only:**
  - Round trips are rebuilt from the simulated fills and the split rescales.
  - A job whose START has no END after 15 minutes reads "did not finish", never "running".
  - Ratios are withheld below 30 closed trades.
  - Backtest context appears only for identical strategy versions.
- **Tests** (`tests/test_p3_m11.py`, 7):
  - every view is empty before any run, and no file is created;
  - a real paper round trip read back. The trade's net equals the ledger's net, the ratios are withheld, and the replay matched;
  - backtest context only for the same versions;
  - job states and their alerts (OK over budget, did not finish, running);
  - a round trip across a 1:5 split;
  - config file hashes;
  - the constants agree with the paper code.
- `make check`: 828 Python tests and 66 frontend tests pass.
