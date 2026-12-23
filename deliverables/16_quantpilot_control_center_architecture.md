# Deliverable 16: QuantPilot Control Center — System, Observability & Dashboard Architecture

> **Reconciled 2026-12-10 (ADR-0008):** imported into the unified repository and aligned with `API_CONTRACTS.md` R1–R10, the M3 domain types and `shared/contracts/*`. Where this document and those disagree, those win.

> **Scope:** Consolidates M0 architecture, agent observability data model, FastAPI backend, React/Vite frontend evaluation, MacBook Air M4 (16 GB) resource constraints, and integrated milestones **D1–D15** alongside core milestones **M0–M15**.  
> **Gate Rule:** Per Section 11 of [`prompts/quantpilot_control_center_prompt.md`](../prompts/quantpilot_control_center_prompt.md), **no frontend/dashboard code is generated until these specifications and acceptance criteria are reviewed.**

---

## 1. Process Isolation Architecture (`ADR-0001` Four-Component Topology)

Consistent with `CLAUDE.md` Section 4, QuantPilot Section 4, and [`docs/decisions/ADR-0001-process-topology.md`](../docs/decisions/ADR-0001-process-topology.md), the control center operates as **`P3 Control Center API`** + **`Frontend`**, strictly decoupled from **`P1 Market Data Service`** and **`P2 Trading Engine`** via separated SQLite WAL databases (`market.db`, `trading.db`, `control.db`):

```mermaid
flowchart LR
    subgraph P12["Trading Core (P1 & P2 — Critical Safety Boundary)"]
        P1["P1: Market Data Service\n(EOD source on free tier; GrowwFeed on paid tier + Validator)"]
        P2["P2: Trading Engine\n(Strategy -> Risk Veto -> Execution -> Recon)"]
        KEY["macOS Keychain / chmod 600 .env\n(Groww API Keys)"]
        KEY -.->|Auth Only Inside P1/P2| P1
        KEY -.->|Auth Only Inside P1/P2| P2
    end

    subgraph Persist["Separated SQLite WAL Stores + Parquet (Zero Server Daemon)"]
        MDB[("market.db (WAL)\nTicks, Bars, Feed Health")]
        PARQ[("Parquet + DuckDB\nHistorical OHLCV & Backtests")]
        TDB[("trading.db (WAL)\nEvents, Traces, Orders, Risk, Audit")]
        CDB[("control.db (WAL)\nOperator Commands & Config Versions")]
    end

    subgraph P3UI["P3 + Frontend: QuantPilot Control Center (Zero Broker Keys)"]
        P3["P3: FastAPI + Uvicorn (Python 3.12)\nREST + WebSocket Broadcaster"]
        UI["Static Vite React + TS Bundle\n(Served by P3 in Prod; Dev Server Only in Coding)"]
        P3 <-->|60 FPS / WS + HTTP Fallback| UI
    end

    P1 -->|Write Market State| MDB
    P1 -->|Append OHLCV| PARQ
    MDB -->|Read-Only| P2
    PARQ -->|Read-Only| P2
    P2 -->|Write Events/Orders/Audit| TDB
    P2 <-->|Read Commands / Apply Risk| CDB

    P3 -->|Read-Only WAL Queries| MDB
    P3 -->|Read-Only WAL Queries| TDB
    P3 -->|Analytics Queries| PARQ
    P3 -->|Write Validated Operator Commands| CDB
```

### Critical Failure Isolation Guarantees
1. **Browser Crash / P3 FastAPI `SIGKILL`:** Zero impact on `P1` (`Market Data`) or `P2` (`Trading Engine`). Broker-side stops (`SL`/`OCO`/`GTT`), reconciliation polling, and daily loss kill switches continue executing undisturbed.
2. **Zero Direct Broker Connectivity from UI or P3:** Neither React nor `P3` FastAPI holds Groww credentials or talks to `api.groww.in`.
3. **Fail-Closed Control Path:** `P3` writes operator commands (`PAUSE_JOB`, `EMERGENCY_STOP`, `CONFIG_UPDATE`) only to `control.db`; `P2` reads `control.db`, enforces its independent Risk Engine validation, records the resulting `AuditEvent` in `trading.db`, and reports execution outcome back.
4. **Groww Execution ID Constraint (`M0` Verified):** `order_reference_id` passed by `P2` adheres strictly to Groww's **8–20 alphanumeric character** format (preventing `GA007` duplicate/format rejection errors).

---

## 2. Architecture Decision Record: React + Vite + FastAPI vs. Streamlit (`CLAUDE.md` Resolution)

`CLAUDE.md` Section 4 initially recommended `Streamlit` as an early monitoring placeholder, whereas the QuantPilot Control Center addendum specifies evaluating `React + TypeScript + Vite + Tailwind + shadcn/ui + Recharts + TradingView Lightweight Charts + TanStack Query + FastAPI`. Per `CLAUDE.md` contradiction resolution rules:

| Criterion | Streamlit (`CLAUDE.md` Baseline) | React + Vite + FastAPI (`QuantPilot Target`) | Decision Impact on 16 GB M4 Air |
| :--- | :--- | :--- | :--- |
| **Real-Time Telemetry & WebSockets** | Top-to-bottom Python script re-execution on interactions; fragile custom WS state; stutters under live streaming. | Native persistent WebSocket (`WS /ws/stream`) with sequence deduplication (`seq`) + automatic HTTP polling fallback (`TanStack Query`). | Essential for Module C, G, H & Section 7 real-time reliability. |
| **Trace Explorer & 10,000+ Row Logs** | No native split-pane causal trace timeline or 60 FPS virtualized grids; re-renders bloat memory. | `@tanstack/react-virtual` + split-pane `GlobalTraceDrawer` inspects 10-step workflows in `< 16 ms`. | Essential for Module C Traceability mandate. |
| **Charting CPU/Thermal on Fanless M4** | Plotly/Altair heavy JSON serialization & DOM/SVG updates spike CPU on live bars. | **TradingView Lightweight Charts (HTML5 Canvas, Apache 2.0)** updates ticks via `.update()` at 60 FPS with minimal CPU heat. | Prevents fanless M4 thermal throttling during market hours. |
| **RAM Footprint in Steady Operation** | `~250–400 MB` Python Tornado server. | **FastAPI (`~90–140 MB`)** serving **pre-built static Vite bundle** (`0 MB` Node server!) + Browser Tab (`~250–320 MB`). | **Beats** running a live Node dev server while matching Streamlit RAM! |
| **Implementation Complexity** | Lower initial boilerplate (1 file). | Higher initial scaffolding (D1–D4), strictly modular & typed (`TypeScript` + `Pydantic v2`). | Justified by the 11-module institutional safety scope. |

**Resolved Architectural Decision (ADR-001):** Adopt **FastAPI + React + TypeScript + Vite + Tailwind + shadcn/ui + TradingView Lightweight Charts + Recharts**, subject to two strict M4 optimizations:
1. Run Vite dev server (`npm run dev`) **only during UI coding**, and serve the compiled static `dist/` assets directly from FastAPI (`app.mount("/", StaticFiles(...))`) during daily trading/paper operations (`saves ~350–500 MB RAM`).
2. Restrict `Recharts` (SVG) strictly to low-frequency aggregated charts (`< 200` points); route all candlesticks, equity curves, and drawdown curves to Canvas-based `lightweight-charts`.

---

## 3. Agent Registry: Deterministic Services vs. AI Assistant (Module B)

QuantPilot strictly rejects wrapping deterministic control loops as LLM agents:

| `service_id` (from `service_registry.json`) | Display Name | Kind | Process | Responsibility | Pausable? |
| :--- | :--- | :--- | :---: | :--- | :---: |
| `market-scanner` | **Market Scanner** | `DETERMINISTIC` | `P1_MARKET_DATA` | Acquire market data & maintain eligible universe | **Yes** |
| `data-validator` | **Market Data Validator** | `DETERMINISTIC` | `P1_MARKET_DATA` | Reject/quarantine invalid, stale, or inconsistent data | **No** |
| `strategy-evaluator` | **Strategy Evaluator** | `DETERMINISTIC` | `P2_TRADING_ENGINE` | Compute causal features & evaluate enabled strategies | **Yes** |
| `signal-generator` | **Signal Generator** | `DETERMINISTIC` | `P2_TRADING_ENGINE` | Emit & pre-validate trading signals | **Yes** |
| `risk-manager` | **Risk Manager** | `DETERMINISTIC` | `P2_TRADING_ENGINE` | Independently authorize/reject every order intent; lockouts | **No** |
| `execution-manager` | **Execution Manager** | `DETERMINISTIC` | `P2_TRADING_ENGINE` | Persist approved intents & submit orders without blind retries | **No** |
| `portfolio-reconciler` | **Portfolio Reconciler** | `DETERMINISTIC` | `P2_TRADING_ENGINE` | Reconcile orders, fills & positions with broker/paper state | **No** |
| `analytics-engine` | **Analytics Engine** | `DETERMINISTIC` | `BATCH` | Compute costs, P&L attribution & performance metrics | **Yes** |
| `supervisor` | **Supervisor** | `DETERMINISTIC` | `P2_TRADING_ENGINE` | Preflight, heartbeats, staleness & kill-switch supervision | **No** |
| `research-assistant` | **AI Research Assistant** | `AI_OFFLINE` | `OFFLINE` | Offline research & post-trade diagnostics on read-only exports (no runtime rights) | **No** |

---

## 4. Agent Observability & Correlation Data Model (SQLite WAL Schema)

Every workflow carries a shared `trace_id` (`tr_{date}_{time}_{sym}_{rand4}`) and parent-child `parent_event_id` link:

```text
Market Observation (evt_1, trace_id=T1)
  └─> Market Scanner (evt_2, parent=evt_1, trace_id=T1)
        └─> Strategy Evaluator (evt_3, parent=evt_2, trace_id=T1)
              └─> Signal Generator (evt_4, parent=evt_3, sig_id=S1, trace_id=T1)
                    └─> Risk Manager (evt_5, parent=evt_4, dec_id=D1, trace_id=T1)
                          └─> Execution Manager (evt_6, parent=evt_5, ord_id=O1, trace_id=T1)
                                └─> Groww Broker Response (evt_7, parent=evt_6, tool_call=TC1)
                                      └─> Order Reconciliation (evt_8, parent=evt_7)
                                            └─> Trade Record (trd_1) -> Portfolio Snapshot (snap_1)
```

1. **Runtime & Observability Stores (`ADR-0002` — 3 Single-Writer SQLite WAL DBs):**
   - `market.db` (`P1` writer), `trading.db` (`P2` writer), `control.db` (`P3` writer); `P3` reconstructs traces by merging `events` across DBs ordered by `(occurred_at, source, sequence)`.
   - `events` matches `shared/contracts/event_envelope.schema.json`: `event_id` (26-char ULID primary deduplication key), `occurred_at`, `source`, `sequence`, `category`, `type` (`35` enums), `mode`, `outcome`, `trace_id` (ULID), `parent_event_id` (ULID), `task_id` (ULID), `refs` (`broker_order_id`, `instrument`, `order_ref` 8–20 alnum, `risk_decision_id`, `signal_id`, `strategy_id`, `strategy_version`, `trade_id`), `payload` (structured decision evidence; NO CoT), `duration_ms`, `retry_count`, `error`, `summary`.
2. **Trading Domain & Governance:** `strategies`, `signals`, `risk_decisions`, `orders` (idempotent `order_ref`, `recon_status`), `trades` (itemized 2026 costs), `portfolio_snapshots`, `system_metrics`, plus immutable `events` with `category = AUDIT` (enforced via SQLite `UPDATE`/`DELETE` prevention triggers).

---

## 5. MacBook Air M4 (16 GB RAM) Resource Budget With Dashboard Active

| Running Component | `SYSTEM_ARCHITECTURE.md` §7 Target | Expected CPU (Market Hours) | Safeguard |
| :--- | :---: | :---: | :--- |
| macOS + WindowServer + Base Apps | `~4.5 – 5.5 GB` | `< 8%` | Keep heavy Electron/Docker apps closed |
| `P1`: Market Data Service | **`<= 300 MB` RSS** | `< 2%` | Bounded buffers (`<= 1,000` symbols) |
| `P2`: Trading Engine | **`<= 600 MB` RSS** | `< 4%` | Ring buffers capped at `250` bars |
| `P3`: Control Center API + Static UI | **`<= 250 MB` RSS** | `< 2%` | Static Vite bundle served by FastAPI (`0 MB` Node in ops) |
| Browser Tab (`QuantPilot UI`) | `~0.25 – 0.35 GB` | `< 5%` | Canvas charts + `@tanstack/react-virtual` + `1,000`-event cap |
| **Total Runtime Envelope (`P1+P2+P3+Tab`)** | **`~1.1 – 1.5 GB`** | **`< 15%` avg** | Leaves **> 8.5 GB** free on 16 GB M4 Air (zero swap, zero throttling!) |

---

## 6. Integrated Development Milestones (`D1–D15` Mapped to `M0–M15`)

| Dashboard Milestone | Core Engine Alignment | Scope & Deliverable |
| :--- | :--- | :--- |
| **D1–D2** | **M0–M2** | UI/UX PRD, IA, Journeys, Wireframes, Design System, Contracts (`docs/ui-ux/*`) — *Completed in M0!* |
| **D3** | **M2** | Vite + React + TS + Tailwind + shadcn/ui Dark Shell (`AppShell`, `TopCommandBar`, `NavRail`, shared primitives) |
| **D4** | **M2–M3** | FastAPI `Process 3` skeleton, Pydantic schemas, SQLite WAL read pool, `/health` & `/system/status` |
| **D5–D6** | **M4–M5** | Agent Registry (descriptive IDs from `service_registry.json`, R4), SQLite `events`/`traces`/`decisions` schema, Event Stream & **Trace Explorer** |
| **D7** | **M7–M8** | Portfolio & Profitability Analytics (Cost-Truth Waterfall, 11 metrics with `N < 30` guard, Lightweight Equity/DD) |
| **D8** | **M4, M6–M8** | Market Intelligence (Watchlist, Canvas Candlesticks, Freshness guards) & Strategy Lab (WFA/CPCV/DSR/PBO views) |
| **D9** | **M9** | Risk Management Center (Meters, Rejected Signals Explainer, **4-Tier Emergency Stop Modal**) |
| **D10** | **M10, M12** | Order Execution Monitor (Slippage, Recon Status, Order -> Trace deep links) |
| **D11** | **M1, M13** | MacBook Air M4 System Health (`psutil`/macOS `memory_pressure`, Swap, SQLite `VACUUM INTO` backup status, Groww rate buckets) |
| **D12** | **M13** | Immutable Audit & Compliance Explorer (`category=AUDIT`) + CSV export + read-only Settings (boolean `configured` status only, `R7`/`R10`) |
| **D13** | **M10, M12** | WebSocket `seq` deduplication, gap replay, `POLLING FALLBACK`, `STALE DATA` freeze & crash-isolation tests |
| **D14–D15** | **M13–M14** | Security audit (zero secret leakage), Playwright/pytest E2E verification across all **14 Acceptance Criteria (`AC-01..AC-14`)** |

---

## 7. Complete UI/UX Specification Suite Index
- [`docs/ui-ux/PRODUCT_REQUIREMENTS.md`](../docs/ui-ux/PRODUCT_REQUIREMENTS.md)
- [`docs/ui-ux/INFORMATION_ARCHITECTURE.md`](../docs/ui-ux/INFORMATION_ARCHITECTURE.md)
- [`docs/ui-ux/USER_JOURNEYS.md`](../docs/ui-ux/USER_JOURNEYS.md)
- [`docs/ui-ux/WIREFRAMES.md`](../docs/ui-ux/WIREFRAMES.md)
- [`docs/ui-ux/DESIGN_SYSTEM.md`](../docs/ui-ux/DESIGN_SYSTEM.md)
- [`docs/ui-ux/COMPONENT_SPECIFICATION.md`](../docs/ui-ux/COMPONENT_SPECIFICATION.md)
- [`docs/ui-ux/DASHBOARD_API_CONTRACTS.md`](../docs/ui-ux/DASHBOARD_API_CONTRACTS.md)
- [`docs/ui-ux/INTERACTION_SPECIFICATION.md`](../docs/ui-ux/INTERACTION_SPECIFICATION.md)
