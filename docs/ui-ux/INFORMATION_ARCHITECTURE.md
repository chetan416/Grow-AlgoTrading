# Information Architecture & Navigation Specification: QuantPilot Control Center

> **Reconciled 2026-12-10 (ADR-0008):** imported into the unified repository and aligned with `API_CONTRACTS.md` R1–R10, the M3 domain types and `shared/contracts/*`. Where this document and those disagree, those win.

> **Design Goal:** Flat, predictable two-tier navigation separating **always-visible global safety telemetry** (Top Command Bar) from **focused operational workspaces** (Left Sidebar Rail + Main Canvas + Contextual Trace/Detail Slide-Over).

---

## 1. Global Application Chrome & Persistent Telemetry

Every screen shares a fixed outer shell ensuring the owner never loses sight of mode, safety, or emergency controls:

### 1.1 Top Status & Safety Bar (`height: 52px`, sticky)
Left-to-Right layout:
1. **Brand & Environment Mode Pill:** `QUANTPILOT` + high-contrast mode badge:
   - `RESEARCH` (Neutral Slate `#64748B`)
   - `PAPER` (Amber `#F59E0B` subtle outline)
   - `LIVE` (Crimson/Emerald high-visibility border — **never silent**)
2. **Market Session & IST Clock:** e.g., `NSE OPEN | 10:42:18 IST` or `PRE-OPEN` / `CLOSED`
3. **Connectivity & Freshness Pills (Real-time indicators):**
   - `Broker API`: `OK (64ms)` / `DEGRADED` / `OFFLINE`
   - `Market Feed`: `LIVE (1.2s ago)` / `STALE (>15s)` / `DISCONNECTED`
   - `UI Stream`: `WS CONNECTED` / `POLLING FALLBACK` / `OFFLINE`
4. **Daily Risk Headroom Mini-Meter:** `Daily Loss: -₹1,240 / -₹15,000 (8.3%)` + Lockout badge (`UNLOCKED` / `REDUCE_ONLY` / `HALTED`)
5. **Global Trace Search Trigger:** `⌘K` (jump directly to any `trace_id`, `order_id`, `symbol`, or `strategy_id`)
6. **Emergency Stop Button:** High-contrast outlined crimson action button `[ STOP TRADING ]` (always visible, opens confirmed 4-tier stop modal — never buried inside settings).

### 1.2 Left Navigation Rail (`width: 224px` expanded / `64px` collapsed)
Grouped cleanly into 4 operational clusters (11 modules):

1. **OPERATE (Live Visibility)**
   - **A.** Executive Overview (`/`)
   - **B.** Agent Operations Center (`/agents`)
   - **C.** Agent Action Traceability (`/traces`)
2. **MARKETS & ALPHA**
   - **E.** Market Intelligence (`/markets`)
   - **F.** Strategy Laboratory (`/strategies`)
3. **EXECUTION & RISK**
   - **D.** Portfolio & Profitability (`/analytics`)
   - **G.** Risk Management Center (`/risk`)
   - **H.** Order & Execution Monitor (`/orders`)
4. **SYSTEM & GOVERNANCE**
   - **I.** System Health & M4 Infra (`/health`)
   - **J.** Audit & Compliance (`/audit`)
   - **K.** Configuration & Settings (`/settings`)

*(Plus pinned footer badge in rail showing `Trading Engine Core: ALIVE (PID 4182 | Up 3h 14m)` vs `UI Backend: ALIVE`.)*

---

## 2. Detailed Page Specifications (Modules A–K)

### Module A: Executive Overview (`/`)
- **Primary KPI Strip (6 compact cards max — avoid card sprawl):**
  1. Total Portfolio Value + Available Cash vs Invested Capital
  2. Net P&L Today *(shows Realized + Unrealized − Estimated Costs explicitly)*
  3. Cumulative Net Return % & Max Drawdown *(vs Peak Equity)*
  4. Active Positions (`open / max_allowed`) & Pending Orders
  5. Active Strategies & Healthy Services (`9/9 OK`)
  6. Risk Utilization (`Daily Loss %` + `Margin Used %`)
- **Primary Visual Row (2 columns `65% / 35%`):**
  - Left: **Net Cumulative Equity & Drawdown Chart** (Lightweight Charts Canvas, mode-labeled `PAPER` or `LIVE`, time range selector `1D | 1W | 1M | ALL`, explicit timestamp of last snapshot).
  - Right: **Strategy Contribution & Allocation Table** (clean numerical table showing Gross, Costs, Net P&L, Capital Weight % per strategy).
- **Operational Activity Row (2 columns `50% / 50%`):**
  - Left: **Recent Executed / Pending Orders** (clickable rows opening Order + Trace drawer).
  - Right: **Critical Alerts & Recent Agent Activity Summary** (latest 10 milestone events + active warnings).

### Module B: Agent Operations Center (`/agents`)
- **Header Summary:** Deterministic Services (`9`) vs Offline AI Research Assistant (`1`) — explicitly separated with distinct `DETERMINISTIC` and `AI ADVISORY (READ-ONLY)` badges.
- **Registry Table / Grid:** Columns:
  `ID`, `Name`, `Type (Service/AI)`, `Status Badge` (`IDLE`, `RUNNING`, `WAITING`, `COMPLETED`, `FAILED`, `PAUSED`, `DISCONNECTED`, `DISABLED`), `Current Task`, `Last Heartbeat` (`relative + absolute`), `Last Success`, `Last Failure`, `Avg Duration (ms)`, `Completed / Failed / Retries`, `CPU / RAM`, `Version`, `Safe Actions` (`Inspect Traces`, `Pause/Resume` where eligible).
- **Detail Drawer:** Clicking any row displays full service contract, recent 25 tasks, failure stack summary, and explicit permission scope (e.g., `Can Propose Signals: Yes`, `Can Bypass Risk: NO`).

### Module C: Agent Action Traceability (`/traces`)
- **Dual-Tab Workspace:**
  1. **Chronological Event Stream:** Multi-facet filter bar (`Agent`, `Task ID`, `Trace ID`, `Instrument`, `Strategy`, `Date Range`, `Event Type`, `Status`, `Order ID`, `Error Category`). Virtualized high-speed table showing `Timestamp (ms)`, `Trace ID`, `Agent`, `Event Type`, `Status`, `Duration`, `Summary`.
  2. **End-to-End Trace Explorer (`/traces/:traceId`):** Visual vertical causal timeline reconstructing the exact workflow:
     `Market Observation -> Scanner -> Data Validator -> Strategy Eval -> Signal Gen -> Risk Auth -> Execution Request -> Groww Response -> Reconciliation -> Trade & Portfolio Update`.
  - Clicking any node opens **Structured Decision Evidence Inspector**: `input_refs`, `rule_evaluations` (pass/fail booleans & thresholds), `tool_calls` / `api_calls`, `output_summary`, `error_details`. **Zero hidden LLM CoT exposed.**

### Module D: Portfolio & Profitability Analytics (`/analytics`)
- **Cost-Truth Accounting Header:** Interactive Waterfall / Breakdown row:
  `Gross P&L` `−` (`Brokerage` + `STT` + `NSE Txn/IPFT` + `SEBI` + `Stamp` + `GST` + `DP`) `−` `Modeled/Realized Slippage` `=` **`Net P&L`**.
- **Time-Window Switcher:** `Daily` | `Weekly` | `Monthly` | `Inception` *(all charts state units ₹ / %, timeframe, and last update)*.
- **Charts:**
  - Cumulative Net vs Gross Equity Curve + Underwater Drawdown Curve (Lightweight Charts).
  - Period P&L Bar Chart (Daily/Weekly/Monthly via Recharts).
- **Attribution Tables:** Tabbed switch: `By Strategy` | `By Instrument` | `Closed Trades Ledger`.
- **11-Metric Quantitative Scorecard:** `Win Rate`, `Profit Factor`, `Avg Winner`, `Avg Loser`, `Trade Expectancy (₹ & R)`, `Sharpe`, `Sortino`, `Max Drawdown`, `Calmar`, `Turnover`, `Exposure`. Includes **Sample-Size Guard** (`N < 30 trades -> badge: "Insufficient statistical sample"`).

### Module E: Market Intelligence (`/markets`)
- **Feed Banner** *(paid Groww tier only, C-18; on the free tier the banner shows the end-of-day source and `Live feed: unavailable on free tier`)*: Live `GrowwFeed` status (`NATS CONNECTED` / `DEGRADED`), active subscription count (`e.g., 142 / 1,000 max`), last tick latency & age.
- **Watchlist Table (`left 35%`):** Filterable symbols showing `Symbol`, `Segment (CASH/FNO)`, `LTP`, `Day Chg %`, `Spread (bps)`, `RVOL`, `Eligibility Status` (`ELIGIBLE` / `FNO BAN` / `LOW LIQ` / `STALE`).
- **Chart & Features Inspector (`right 65%`):**
  - **TradingView Lightweight Charts (Canvas):** Candlesticks + Volume + optional overlay (`VWAP`, `EMA20`, `Bollinger/Keltner`) with explicit timeframe (`1m`, `5m`, `15m`, `1d`) & note when intraday history comes from external archive vs Groww's 3-month rolling window.
  - **Depth & Features Strip:** Best 5 Bid/Ask depth (strictly if returned by Groww quote/feed; hidden with `"Unavailable"` if free-trial or unsubscribed), `ATR(14)`, `RSI`, `Spread bps`.

### Module F: Strategy Laboratory (`/strategies`)
- **Strategy Inventory Table:** Lists each registered strategy (`Name`, `ID`, `Version`, `Horizon`, `Validation Gate Status`, `Activation Status`, `Paper/Live Mode`).
- **Strategy Detail Tabs:**
  1. **Specification & Rules:** Mathematical rationale, exact entry/exit/stop predicates, versioned config diff viewer.
  2. **Validation Reports:** In-sample vs Walk-Forward (`WFE`), Purged CPCV results, `DSR`, `PBO`, Out-of-Sample Holdout summary.
  3. **Paper Trading Performance:** Separate clean ledger of simulated paper runs (never mixed with live P&L!).
  4. **Alpha Degradation Monitor:** Rolling OOS expectancy vs backtest baseline + regime alert flags.
- **Comparison Mode:** Side-by-side matrix comparing up to 3 strategies on Net Sharpe, MDD, Turnover, and Cost Drag.
- **Promotion Gate Control:** Attempting to promote `RESEARCH -> PAPER` checks validation gates (`WFA`/`DSR`/`PBO`). **`LIVE` mode cannot be activated from the UI (`ADR-0003`, `SYSTEM_ARCHITECTURE.md` §6)** — the UI shows read-only Paper-to-Live readiness checklists and points to the explicit offline host activation procedure.

### Module G: Risk Management Center (`/risk`)
- **Top Gauge Bar:**
  - Daily Loss Meter (`Current vs Hard Limit %`)
  - Portfolio Drawdown Meter (`Soft Throttle` vs `Hard Halt`)
  - Capital Allocation & Cash Reserve (`>= 20%` buffer indicator)
  - Open Positions (`count / cap`) & Max Sector/Single-Stock Concentration Bars
- **Emergency Control Panel (Aligned With `SYSTEM_ARCHITECTURE.md` §6):** Distinct, documented actions routed via `control.db`:
  1. `LOCKOUT_NEW_ENTRIES` (`REDUCE_ONLY` — blocks new entries; existing broker stops & exits continue normally)
  2. `CANCEL_PENDING_ENTRIES` (cancels all `OPEN` entry limit orders; stops untouched)
  3. `PAUSE` Entry Evaluators (freezes `strategy-evaluator`/`signal-generator`; never liquidates open positions)
  4. `FLATTEN_ALL` *(Disabled in Release 1 per `SYSTEM_ARCHITECTURE.md` §6 — displays explicit architectural restriction note)*
- **Risk Decisions & Rejections Ledger:** Filterable table showing every `APPROVED` (with the `risk_decision_id` of the persisted, intent-bound approval — C-09) and `REJECTED` intent with human-readable rule explanation (e.g., `"Rejected by R-03: Spread 28.4 bps exceeds limit 15.0 bps"`).

### Module H: Order & Execution Monitor (`/orders`)
- **Segmented Tabs:** `Active / Pending`, `Completed`, `Partial Fills`, `Rejected / Cancelled`, `Reconciliation Diffs`.
- **Execution Table:** `Order Ref ID`, `Groww Order ID`, `Symbol`, `Side`, `Product`, `Type`, `Qty (Filled/Total)`, `Limit Price`, `Avg Exec Price`, `Slippage (bps)`, `Submit->Ack Latency (ms)`, `Status`, `Recon Status (`MATCHED` / `ORDER_UNKNOWN` / `POSITION_MISMATCH`)`.
- **Mandatory Trace Linkages:** Every order row expands or opens a drawer linking directly to `Strategy`, `Signal`, `RiskDecision`, `Execution Task`, `Broker Raw JSON Envelope`, and full `Trace Explorer`.

### Module I: System Health & Infrastructure (`/health`)
- **MacBook Air M4 Telemetry Grid:**
  - `CPU Usage` (Total + P-core/E-core saturation warning for fanless throttling)
  - `16 GB Unified Memory` (`App RSS` vs `macOS Wired/Active` vs `Memory Pressure Level: Normal/Warn/Critical` + `Swap Used MB`)
  - `Disk Free (GB)` & Parquet/SQLite growth rate
- **Process & Persistence Health:**
  - `P1 Market Data` (`<= 300 MB`), `P2 Trading Engine` (`<= 600 MB`), `P3 Control Center API + Static UI` (`<= 250 MB`): PID, Uptime, Heartbeat lag.
  - `SQLite WAL` (`market.db`, `trading.db`, `control.db`) sizes, last checkpoint, last verified backup (`VACUUM INTO` + `integrity_check`).
- **Groww API & Network Health:**
  - Token Expiry Countdown (`Expires 06:00 AM IST`) and Static IP Match Status *(both reported by P2; P3 never holds tokens; static-IP rules await Groww confirmation, C-15)*, Rate-Limit Bucket Remaining (`Orders /250m`, `Live /300m`, `Non-Trade /500m`), API p50/p95 Latency, `429`/`5xx` error rates, `GrowwFeed` disconnect count.

### Module J: Audit & Compliance (`/audit`)
- **Immutable Event Stream:** Append-only ledger (`NO DELETE` / `NO EDIT` endpoints anywhere in UI or API!).
- **Categories Covered:** Config edits, Risk threshold updates, Strategy versions, Agent pause/resume, Mode changes, Manual overrides, Order auth/submit/cancel, Emergency Stops, Startup/Shutdown, SEBI/Static IP compliance checks.
- **Export:** Date-bounded signed CSV / JSONL export for 5-year compliance archiving & CA tax review.

### Module K: Configuration & Settings (`/settings`)
- **Strict Section Tabs:** `Trading Mode`, `Strategy Params`, `Risk Thresholds`, `Agent Permissions`, `Watchlists`, `Alerts (Telegram/Desktop)`, `Broker & Static IP Status`, `Data Retention & Backups`, `UI Preferences`.
- **Credential Safety Rule (`R7`):** Displays **only boolean configuration status (`configured: true | false`) per credential name** reported by `P2` (e.g., `GROWW_API_KEY: Configured`, `GROWW_TOTP_SECRET: Not Configured`). Never transmits or displays raw secrets **or masked prefixes/suffixes** (`****...`).
- **Settings Edit Policy (`R10`):** Configuration panels are **read-only until M11**. When enabled in M11, risk limits may **only be tightened** from the UI (`403/422` if loosening is attempted; loosening requires host-side config), with `before -> after` diff preview, mandatory `reason`, and `CONFIG_CHANGED` (`AUDIT`) logging.

---

## 3. Responsive Layout Rules

- **Desktop Wide (`>= 1440px`, external monitor):** Expanded 224px sidebar + 12-column grid + optional persistent right Trace/Inspector drawer (`380px`).
- **MacBook Air M4 Native (`1280px–1439px`):** Default 224px sidebar (collapsible via `[` shortcut to `64px` icon rail whenever inspecting wide tables/charts); drawers slide over cleanly without squeezing tables below readable widths.
- **Compact / Split-Screen (`768px–1279px`):** Auto-collapsed `64px` rail; 2-column grids stack cleanly to 1-column cards; financial tables allow horizontal sticky-first-column scroll (`Symbol` / `Timestamp` pinned).
- **Minimum Supported Width:** `768px` (desktop operations console; mobile browser view is read-only/alert emergency status only if accessed via local tailnet).
