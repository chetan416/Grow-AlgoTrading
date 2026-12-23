# M11 — Control Center completion (plan)

> **Status:** Approved 2026-12-23 (D1–D6 as recommended; ADR-0015). In progress. Nothing in M11 can place, change or cancel an order, or change a risk limit.

## 1. Objective

Finish the Control Center (CLAUDE.md §9) on top of what M3.5 and M10 built, so the owner can run the 20-session paper gate from the browser: see each day's result, each signal and why it was or wasn't taken, how strategies perform, and whether the machine is healthy.

**Built already:** Agents, Traces & Events, Market Data, System Health (preflight), Risk, Orders, Portfolio, Research, Emergency Stop, Resume.

**Missing:**
- Overview (A), Signals (D) and Performance (H) are placeholders;
- Health has no live process metrics;
- Audit and Settings are thin;
- there are no charts;
- if the WebSocket goes silent, nothing falls back to polling.

## 2. Scope

| # | Page / piece | What it shows | Source |
|---|---|---|---|
| 1 | **A Overview** | Paper equity, cash, net and gross return, today's change, drawdown, open positions, lockout state, last evening and morning (time, outcome), next scheduled run, alerts (blocked morning, waiting for data, replay difference, stale P1) | `trading.db` (ro), `market.db` (ro), `control.db` |
| 2 | **D Signals** | For each session: every proposal, sized or not, with the strategy, the risk verdict and the failed rules, and its outcome (filled, missed, expired, cancelled). Also the signals the allocator declined, with the reason | `trading.db`, plus a new evening record of declined candidates (§4) |
| 3 | **H Performance** | Equity and drawdown curves; per strategy: trades, win rate, expectancy, profit factor, gross vs costs vs net. **Paper vs replay vs backtest** side by side. Below 30 closed trades, every ratio is labelled *insufficient sample* (CLAUDE.md §7.4) | `trading.db`, `experiments.db` |
| 4 | **I Health** | Memory per job run (peak RSS, recorded by each paper job), disk, swap, backup age, job durations | new `job_runs` rows in `trading.db`; preflight |
| 5 | **Audit** | `category = AUDIT` events (commands and their outcomes, config hashes in force), CSV export, redacted | `control.db` |
| 6 | **K Settings** | Read-only: paper capital, schedule, risk limits with their hash, strategy configs and versions, credentials as `configured: true/false` only | config files (ro) |
| 7 | **Stream fallback** | If the WebSocket is silent for over 15 s, poll `GET /events` until it recovers (API_CONTRACTS §7) | frontend |

**Out of scope:** any write except the existing operator commands; editing settings (D2); live data; anything LIVE.

## 3. Exit gate

The UI stays correct and honest while the paper jobs run, fail or are killed, and while P3 restarts:
- no stale number shown as current (every panel shows its data time);
- a killed job shows as failed, not running;
- a locked `trading.db` shows "updating", never an error page.

Plus `make check` green and an owner walkthrough in the browser.

## 4. Engine changes (small, paper side)

- **Declined candidates:** each evening records the allocator's declined entries (symbol, strategy, reason: budget, max positions, cash floor, size below minimum) in a new append-only table. Without it, the Signals page can show only what was proposed, and "why didn't it buy X?" has no answer. The replay check is unaffected (the record is a by-product, not an input).
- **Job runs:** each `quantpilot-paper` run appends one row (job, session, start, end, exit code, peak RSS). That gives Health real numbers and the D7 gate its evidence ("every cycle completed or its miss recorded").

## 5. Decisions for the owner

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| **D1** | Chart library | **Recharts** for equity, drawdown and P&L curves (on the CLAUDE.md §9 list; MIT licence, to be confirmed at install with the exact version). One new frontend dependency | Tables only (no dependency, but no curves) |
| **D2** | Settings editing (API R10) | **Read-only in M11.** Limits stay in versioned files changed through Git, so every change is reviewed and hashed. Tighten-only editing from the UI moves to M13, next to the compliance record | Tighten-only editing now: an extra write path into risk config |
| **D3** | Price charts (TradingView Lightweight Charts) | **Defer.** Daily bars with ~10 open positions don't need candles to operate. Revisit with intraday data | Add now (second chart dependency) |
| **D4** | Declined-candidate record (§4) | **Yes** | Signals page shows proposals only |
| **D5** | Job-run record (§4) | **Yes** | Health shows preflight only |
| **D6** | Paper vs backtest comparison | Compare paper with **its own replay** (exact) and with the **last approved backtest trial** for the same strategy versions (context only, labelled BACKTEST). No verdict is drawn from fewer than 30 closed trades | Replay only |

## 6. Failure modes

| Failure | Behaviour |
|---|---|
| `trading.db` busy (job writing) | Panels keep the last good data, marked with its time; retry |
| Job killed mid-run | Its `job_runs` row has no end: shown as "did not finish", with the time |
| P3 restarts | UI reconnects; the stream backfills from the last `event_id` |
| WebSocket silent | Polling fallback; a banner says so |
| < 30 closed trades | Ratios hidden behind *insufficient sample*; counts still shown |
| Backtest trial for another strategy version | Not compared; the page says the versions differ |

## 7. Order of work

1. ADR note for D1–D3; dependency check (licence, version, bundle size).
2. Engine: declined candidates and job runs (tests first; replay unchanged).
3. API: overview, signals, performance, health metrics, audit, settings (contracts exported, validated in the client).
4. Frontend: Overview, Signals, Performance (with charts if D1), Health, Audit, Settings, stream fallback.
5. Exit-gate tests: jobs killed, `trading.db` locked, P3 restarted; then the owner walkthrough.

Each step tested and committed separately.
