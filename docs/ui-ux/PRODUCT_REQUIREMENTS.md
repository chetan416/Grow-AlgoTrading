# Product Requirements Document (PRD): QuantPilot Control Center

> **Reconciled 2026-12-10 (ADR-0008):** imported into the unified repository and aligned with `API_CONTRACTS.md` R1–R10, the M3 domain types and `shared/contracts/*`. Where this document and those disagree, those win.

> **Version:** 1.0 (M0 / D1 Specification Gate)  
> **Target Environment:** MacBook Air M4 (16 GB Unified RAM, macOS ARM64) + Groww Trade API Engine  
> **Status:** Design Review Required Prior to Frontend/Backend Implementation

---

## 1. Product Vision & Mission

**QuantPilot Control Center** is the operational cockpit, agent observability console, quantitative laboratory, and financial risk terminal for the Personal Quantitative Trading Engine. It is **not** an optional visualization layer—it is a core operational safety component decoupled from the trading execution engine.

### The 10 Core Questions QuantPilot Must Always Answer With Verifiable Evidence
At any instant, the owner must be able to look at the UI and determine:
1. **What is the system doing right now?** (Mode, active workflow stage, running tasks)
2. **Which agent or deterministic service is doing it?** (Service vs AI registry, heartbeat, task ID)
3. **Why did it take this action?** (Structured decision evidence, rule evaluations, input refs — never opaque chain-of-thought)
4. **What data and strategy produced the signal?** (Symbol bar snapshot, strategy version, threshold values)
5. **Did the independent risk engine approve it?** (RiskDecision ID, checked bounds, or exact rejection rule)
6. **What did Groww do with the order?** (`order_reference_id`, `groww_order_id`, broker response payload, reconciliation state)
7. **What is the actual financial outcome?** (Gross vs Realized vs Unrealized vs Costs vs Net P&L)
8. **Is the system healthy?** (CPU, M4 memory pressure/swap, SQLite WAL health, Groww API latency & WebSocket lag)
9. **Is the portfolio within risk limits?** (Daily loss meter, MDD gauge, exposure concentration, lockout state)
10. **Can trading be safely stopped right now?** (Always-accessible Emergency Stop control with explicit scope & confirmation)

---

## 2. Non-Negotiable Operational & Product Invariants

1. **Strict Process Separation:** The QuantPilot FastAPI backend and React UI run in a dedicated process (`Process 3`) completely independent of the Trading Core (`Process 1/2`). Crashing, closing, or restarting the browser or FastAPI server **must never** disrupt active stop-losses, order reconciliation, or risk enforcement.
2. **Zero Direct Broker Access from Frontend:** React/TypeScript never holds Groww API keys, access tokens, or TOTP seeds and never calls `api.groww.in` directly.
3. **Zero Fabricated Data:** Never simulate ticks with `Math.random()`, never backfill missing account balances with fake defaults, and never compute metrics when sample size is insufficient (`display "Insufficient sample (N < 30)"` instead of misleading ratios).
4. **Mode Isolation (`RESEARCH` | `PAPER` | `LIVE`):**
   - `RESEARCH` and `PAPER` badges are visually distinct from `LIVE` at all times in the global header.
   - `LIVE` mode is **never** the default and **can NEVER be enabled from the Control Center UI (`ADR-0003`, `SYSTEM_ARCHITECTURE.md` §6)**. Activating `LIVE` requires explicit out-of-band host/CLI configuration after three independent safety conditions pass; the UI displays read-only preflight status and permits switching *down* to `PAPER` (`SET_MODE_PAPER`).
5. **Deterministic Services vs. AI Agents:** All 9 runtime components (`market-scanner`, `data-validator`, `strategy-evaluator`, `signal-generator`, `risk-manager`, `execution-manager`, `portfolio-reconciler`, `analytics-engine`, `supervisor`) are **deterministic Python services (`kind = DETERMINISTIC`)** defined in `shared/contracts/service_registry.json`. The offline `AI Research Assistant` (`kind = AI_OFFLINE`) has zero runtime execution presence and never exposes private chain-of-thought.
6. **Cost-Truth Financial Accounting:** Every P&L view strictly separates **Gross P&L**, **Explicit + Implicit Transaction Costs** (Brokerage, 2026 STT, NSE True-to-Label + IPFT, SEBI fees, Stamp Duty, 18% GST, DP charges), **Realized P&L**, **Unrealized MTM P&L**, and **Net P&L**.

---

## 3. Scope of Control Center Modules (A–K)

| Module | Name | Primary User Objective |
| :--- | :--- | :--- |
| **A** | Executive Overview | 10-second situational awareness of capital, Net P&L, risk headroom, open positions, system health, and critical alerts. |
| **B** | Agent Operations Center | Registry of all 9 deterministic services + offline AI assistant with live statuses (`IDLE`..`DISABLED`), heartbeats, failure counts, and safe pause/resume. |
| **C** | Agent Action Traceability | Chronological, filterable structured event stream & **End-to-End Trace Explorer** reconstructing any workflow via shared `trace_id`. |
| **D** | Portfolio & Profitability Analytics | Institutional-grade Net vs Gross P&L breakdown, cumulative equity/drawdown, strategy/instrument attribution, and 11 validated metrics. |
| **E** | Market Intelligence | Watchlists, live Groww quotes/candles/depth (strictly where paid API permits), technical features, feed freshness, and eligibility status. |
| **F** | Strategy Laboratory | Strategy versions, config diffs, entry/exit specs, Walk-Forward/OOS/Paper results, alpha-decay flags, and guarded promotion workflow. |
| **G** | Risk Management Center | Daily loss/MDD utilization, concentration caps, authorization/rejection log with plain-English rule explanations, and 4-tier Emergency Stop. |
| **H** | Order & Execution Monitor | Complete order lifecycle (`OrderState`: `OPEN` → `PARTIALLY_FILLED` → `FILLED` / `CANCELLED` / `REJECTED`, or `UNKNOWN`; reconciliation `MATCHED` / `ORDER_UNKNOWN` / `POSITION_MISMATCH`), slippage tracking, latency, broker responses, and clickable links to Trace ID. |
| **I** | System Health & Infrastructure | MacBook Air M4 16 GB telemetry (CPU P/E load, memory pressure, swap, thermal/throttling indicator, SQLite WAL lag, Groww latency & error rates). |
| **J** | Audit & Compliance | Append-only tamper-evident audit trail for config, mode, risk, agent, manual, and order lifecycle events; CSV/JSON export. |
| **K** | Configuration & Settings | Read-only configuration inspection until M11 (risk limits tighten-only once enabled); credential status shown strictly as booleans (`configured: true \| false`). |

---

## 4. Hardware & Performance Constraints (MacBook Air M4, 16 GB RAM)

- **Target Viewport:** Optimized cleanly for the MacBook Air 13.6"/15" native desktop resolution (`1280×800` / `1440×900` logical pixels) with full support up to external `2560×1440` displays.
- **Memory & Thermal Discipline:**
  - **TradingView Lightweight Charts (Canvas)** handles all price candlesticks, equity curves, and drawdown series at 60 FPS with minimal CPU/memory overhead.
  - **Recharts (SVG)** is restricted strictly to low-frequency aggregated charts (monthly bars, allocation, strategy breakdown) so React DOM reconciliation never heats the fanless M4 chassis.
  - In steady-state local operation, serve the **compiled Vite static bundle directly from FastAPI (`StaticFiles`)** so `node`/`vite dev` does not consume an extra `300–500 MB` RAM alongside the trading engine.

---

## 5. Master Acceptance Criteria (D15 Verification Matrix)

| ID | Requirement | Verification Test |
| :--- | :--- | :--- |
| **AC-01** | Every registered agent/service shows live operational status | Kill/pause each worker in test harness; UI reflects `DISCONNECTED`/`PAUSED` within `< 5s`. |
| **AC-02** | Every important task emits a persistent event | Inspect SQLite `events` table after scan, signal, risk check, and order; zero silent transitions. |
| **AC-03** | Full workflow reconstructable via shared `trace_id` | Open Trace Explorer for a test order; verify 10-step causal chain from Market Scan to Portfolio Update. |
| **AC-04** | Every order links to strategy, signal, risk decision & task | Order drawer displays deep links to `strategy_id`, `signal_id`, `risk_decision_id`, `task_id`, `trace_id`. |
| **AC-05** | Portfolio P&L reconciles against broker/account snapshots | Compare QuantPilot ledger against mock/live Groww `/positions` & `/holdings` payloads; mismatch triggers alert. |
| **AC-06** | Gross and net performance strictly distinguished | Verify every summary card & analytics table separates `Gross`, `Fees/Taxes`, and `Net`. |
| **AC-07** | Stale data visibly identified | Halt mock feed > 15s; global banner + Market Intel + Executive cards flip to amber `STALE DATA` badge with age timer. |
| **AC-08** | Agent and API failures observable | Inject Groww HTTP `429` and `500` responses; errors surface in Module B, C, H, and I alerts immediately. |
| **AC-09** | Frontend/FastAPI crash does not interrupt trading core | `SIGKILL` FastAPI + close browser while paper position open; verify trading core continues SL/reconciliation unaffected. |
| **AC-10** | Sensitive configuration protected | Inspect network responses, DOM, and exported logs; zero API keys, secrets, TOTP seeds, tokens, or masked suffixes present (boolean `configured` status only). |
| **AC-11** | Live trading cannot bypass risk controls | Attempt API call enabling unvalidated strategy or forcing order without a persisted, intent-bound risk approval (`risk_decision_id`; C-09 — no HMAC token); backend rejects `403/422`. |
| **AC-12** | Emergency lockout tested | Trigger Emergency Stop in paper harness; verify pending entries cancelled, new intents blocked, positions managed per chosen tier. |
| **AC-13** | All operator actions auditable | Change risk threshold, pause agent, export CSV; inspect Module J append-only log for actor, timestamp, old/new diff. |
| **AC-14** | Performs acceptably on MacBook Air M4 (16 GB) | Combined `P3` FastAPI + static frontend stays **`<= 250 MB` RSS** (`SYSTEM_ARCHITECTURE.md` §7), browser tab `< 350 MB`, CPU `< 10%` steady state. |
