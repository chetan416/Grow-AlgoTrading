# Development Roadmap

> **Constraints in force (owner, M0):** free Groww API tier until the prototype proves itself → end-of-day data first; horizon ≥ 15 minutes (daily first); PAPER before any LIVE; owner approval at every milestone boundary.

| M | Milestone | Backend deliverable (Claude) | Frontend phase (Gemini) | Exit gate | Status |
|---|---|---|---|---|---|
| M0 | Research consolidation | Inventory, consolidated research, traceability matrix | — | Owner approval | **Done** |
| M1 | Mac environment | uv, CPython 3.12 arm64, toolchain, preflight | — | Gates green | **Done** |
| M2 | Architecture & scaffolding | ADR-0001–0006, package layout, event envelope, config/modes, secrets, redaction, secret-scan hook, contracts, import-boundary tests | D1–D2 specs (done by Gemini) | ADRs approved | **Done** |
| M3 | Broker abstraction | `BrokerPort`, Groww adapter (read-only first), rate limiter, token lifecycle, fake broker for tests | D3 scaffold on mocks | No order endpoint reachable outside adapter; rate-limit tests | **Done** |
| M3.5 | Control Center slice (D3–D4) | P3 FastAPI + `control.db`, React shell; real M1–M3 telemetry; labelled demo trace | D3 shell + D4 wiring | `make check` green; owner browser walkthrough | **Done** ([status](M3_5_STATUS.md)) |
| M4 | Market data ingestion & validation | Free EOD data source (T-01a), validation, P1 process skeleton, heartbeats | D4–D6 | Bad data rejected with events | **Done** ([status](M4_STATUS.md)) |
| M5 | Storage | Parquet history + DuckDB reads, verified backups, offline restore, writer lock (ADR-0010); `trading.db` schema moves to M9/M10 | — | Single-writer + restore test | **Done** ([status](M5_STATUS.md)) |
| M6 | Features | Corporate-action adjustment (NSE CA CSV, ADR-0011), NumPy feature kernels, no look-ahead tests | — | Point-in-time tests | **Done** ([status](M6_STATUS.md)) |
| M7 | Strategies | TF-1 and VB-1 as independent strategies, shared universe/regime rules, shared allocator (ADR-0012) | D7–D8 | Specs approved; rule and causality tests | **Implemented, review pending** ([status](M7_STATUS.md)) |
| M8 | Backtesting & validation | Cost model (2026 STT), WFA/CPCV, DSR/PBO. Evaluate TF-1 alone, VB-1 alone, and both under shared limits (net return, drawdown, expectancy, profit factor, costs, turnover, risk-adjusted; does combining improve diversification?) | D9 analytics | Passes validation or is rejected. **Needs the historical-data decision first** | **Engine accepted on synthetic data** (M8_STATUS.md); verdicts wait for the data decision and D3 |
| M9 | Independent risk | Risk engine, `RuleEvaluation` evidence, kill switch | D10 risk views | All limit tests | **Done** ([status](M9_STATUS.md); accepted 2026-12-23 with F1, F2) |
| M10 | Paper trading | Paper broker, intents persisted before send | D11 | Operational gate (M10_PLAN D7) | **Built** ([status](M10_STATUS.md)); 20-session operational gate not started. Running it needs ~13 months of past bhavcopies (D10) and a verified NSE holiday list for 2027 (the risk gateway refuses unverified years; [M9_STATUS §6](M9_STATUS.md)) |
| M11 | Control Center API | P3 FastAPI, REST/WS per `API_CONTRACTS.md`, serves `frontend/dist` | D12–D13 integration | UI works with P2 killed/restarted | **Plan proposed** ([M11_PLAN](M11_PLAN.md)), awaiting approval |
| M12 | Reconciliation | Unknown-status handling, restart recovery | D14 | Chaos tests | |
| M13 | Regulatory & ops readiness | Compliance record, Groww written answers, static IP / algo-ID per NSE rules | D15 | Owner signs compliance record | |
| M14 | Controlled LIVE | Smallest size, paid API tier | — | Owner deliberate activation | |
| M15 | Continuous evaluation | Degradation monitoring, strategy retirement | — | Ongoing | |
| M16 | IPO Intelligence (future) | Research-only IPO discovery, fundamentals, valuation, subscription, listing analysis, risk score, suggestions; human approval for every decision ([design note](../architecture/IPO_INTELLIGENCE.md)) | — | Owner review | Not scheduled |
