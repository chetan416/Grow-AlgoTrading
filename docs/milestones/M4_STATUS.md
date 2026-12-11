# M4 — Market data ingestion and validation (+ D5 dashboard)

> **Status:** Done — confirmed on real NSE files 2026-12-11 · **Branch:** `feature/trading-engine` · **Decision:** manual NSE inbox (owner, 2026-12-11; CONSOLIDATED_RESEARCH C-18)

## 1. Objective

Give the engine trustworthy daily market data at zero cost, within NSE's terms. NSE forbids automated collection from its website, so the owner downloads each day's capital-market bhavcopy in a browser and drops it in `data/inbox/`. P1 validates it, stores it, and reports every decision with evidence.

## 2. What was built

| Area | Files | Notes |
|---|---|---|
| Domain | `domain/marketdata.py`, `domain/calendar.py`, `domain/nse_holidays.json` | `DailyBar`, `DailyBarBatch`; NSE calendar with weekend and holiday rules and an expected-latest-date rule (19:00 IST) |
| Parser | `marketdata/bhavcopy.py` | UDiFF CM bhavcopy, `.csv` or `.zip`. Refuses wrong columns, mixed dates, multi-file or oversized zips. EQ and BE series kept, others counted |
| Validation | `validation/bars.py` | File gate (date matches name, not future, trading day, ≥ 100 rows, ≤ 5 % unreadable); row rejections (non-positive price, OHLC inconsistent, duplicate); flags (move > 20 %, zero volume, ISIN format) |
| Storage | `storage/market_db.py`, `storage/eventlog.py` | `market.db`, single writer (P1), WAL, 0600. Bars, files, findings and events are append-only (triggers). SHA-256 idempotency. A revised file for a stored date is quarantined for review |
| Inbox | `marketdata/inbox.py` | Skips partial downloads; one transaction per file; then archive (`data/raw/nse/cm/<year>/`) or `data/quarantine/` |
| P1 process | `marketdata/service.py`, `marketdata/__main__.py` | `quantpilot-p1`: single-instance lock, heartbeats, pause/resume from `control.db` (read-only), `FEED_STALE` / `FEED_RECOVERED` |
| P3 | `controlcenter/p1_view.py`, `app.py` | Imports P1 events into the stream; services, components and health from heartbeats (> 30 s = DISCONNECTED); `GET /api/v1/marketdata/status`; `HOLIDAY` session phase |
| UI (D5) | `pages/MarketDataPage.tsx`, top-bar data pill | Freshness, how-to, inbox path, missing days, ingested files with trace links |
| Ops | `Makefile` | `make run` starts P1 + P3; smoke test starts P1 |

## 3. Design decisions

- **Manual inbox, not automated download.** NSE's terms. The parser is source-agnostic behind `DailyBarBatch`, so licensed data (Groww or NSE) can replace it later.
- **P3 copies P1's events into `control.db`** instead of merging databases at read time. This refines ADR-0002 §Consequences:
  - P3 still never writes `market.db`.
  - Copying keeps one ordered stream (`stream_seq`) for the WebSocket.
  - A cursor plus `event_id` de-duplication makes the copy safe to repeat.
- **Heartbeats live in a table, not the event log.** They are current state, so they don't add about 17,000 events a day.
- **Corporate actions are flagged, not adjusted.** A > 20 % move is stored with `bar.price_jump`. Adjustment is M5/M6 work and needs corporate-action data.

## 4. Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | Bad data is rejected with events | `test_marketdata.py`: file rules, row rules, quarantine, `DATA_REJECTED` with `rule_evaluations` |
| 2 | Ingestion is idempotent and crash-safe | same-file, crash-between-commit-and-move and revised-file tests |
| 3 | Stored data cannot be edited | append-only trigger tests |
| 4 | P1 liveness is honest in the UI | `test_p3_p1_integration.py`: stale or stopped heartbeat is never RUNNING |
| 5 | Operator pause reaches P1 and is acknowledged | pause round-trip test; refused for a non-pausable service |
| 6 | `make check` green | ruff, mypy (83 files), pytest 315, vitest 55, build, secret scan, smoke |
| 7 | Parser works on real NSE files | Owner's bhavcopies for 2026-12-09 (3755 rows: 2969 EQ/BE accepted, 0 rejected, 1 flagged) and 2026-12-10 (3714 rows: 2968 accepted, 0 rejected, 3 flagged). The 4 flags are all `bar.price_jump` (MONOMARK +24 %, ENCUBE +52 %, KAPSTON −78 %, SPAL −78 %). The two −78 % moves look like splits or bonus issues. NSE's multi-report bundle `Reports-Daily-Multiple.zip` was correctly REJECTED ("zip must contain exactly one .csv file") |

## 5. Limitations

- **Subfolders in `data/inbox/` are ignored without a message.** P1 reads only top-level files. The unpacked `Reports-Daily-Multiple/` folder (about 70 other NSE reports) sits there unreported. A small fix: emit one `INBOX_IGNORED` notice per folder.
- **2026 holiday list is incomplete** (`verified: false`; only 26 Jan and 25 Dec). A missing weekday is reported as "missing, or a holiday not in the calendar". The owner should complete it from NSE's circular.
- **Groww daily-candle adapter not built.** It is deferred until the owner subscribes, because its endpoint and history depth must be checked against Groww's docs at that time (A8).
- **No corporate-action adjustment or history backfill.** Backtesting (M8) needs years of history, which needs licensed data. That decision is due before M8.
- The NSE equity universe (eligible instruments) is not yet maintained; it is planned with M6/M7.

## 6. Next

M4 is done. Next is **M5 (historical storage)**: Parquet history, DuckDB queries within the memory cap, backups with `VACUUM INTO` and a restore test.
