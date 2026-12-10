# Wireframes Specification: QuantPilot Control Center

> Structural blueprints designed for a **1280×800 / 1440×900** MacBook Air M4 desktop viewport. Clean dark-mode hierarchy with zero decorative clutter, zero card bloat, and strict separation between live telemetry, trace diagnostics, and safety controls.

---

## 1. Global Application Shell (All Views)

```text
+---------------------------------------------------------------------------------------------------+
| [QUANTPILOT] [MODE: PAPER] | NSE OPEN 10:42:18 IST | API: OK 68ms | FEED: LIVE 0.8s | WS: OK     |
| Daily Loss: -₹1,240 / -₹15,000 (8.3%) [UNLOCKED]          [ ⌘K Trace Search ]  [ !! STOP TRADING ] |
+-------------------+-------------------------------------------------------------------------------+
| OPERATE           |                                                                               |
|  > Overview (A)   |                                                                               |
|    Agents (B)     |                                                                               |
|    Traces (C)     |                         MAIN MODULE VIEWPORT                                  |
|                   |                    (12-Column Responsive Grid)                                |
| MARKETS & ALPHA   |                                                                               |
|    Markets (E)    |                                                                               |
|    Strategies (F) |                                                                               |
|                   |                                                                               |
| EXECUTION & RISK  |                                                                               |
|    Analytics (D)  |                                                                               |
|    Risk (G)       |                                                                               |
|    Orders (H)     |                                                                               |
|                   |                                                                               |
| SYSTEM            |                                                                               |
|    Health M4 (I)  |                                                                               |
|    Audit Log (J)  |                                                                               |
|    Settings (K)   |                                                                               |
+-------------------+-------------------------------------------------------------------------------+
| Core Engine: ALIVE (PID 4182 | 3h14m) | UI Backend: ALIVE | Last Recon: 10:42:12 (MATCHED)       |
+---------------------------------------------------------------------------------------------------+
```

---

## 2. Module A: Executive Overview (`/`)

```text
+-----------------------+-----------------------+-----------------------+-----------------------+
| PORTFOLIO VALUE       | NET P&L TODAY (PAPER) | CUMULATIVE RETURN     | RISK HEADROOM         |
| ₹10,14,820            | +₹2,410 (+0.24%)      | +1.48% | MDD -0.92%   | Daily: 8.3% | Pos 3/8 |
| Cash: ₹6.4L Inv: 3.7L | Gross +2.9k Cost -490 | Real: +1.8k Unr: +610 | Margin Util: 37.0%    |
+-----------------------+-----------------------+-----------------------+-----------------------+

+-------------------------------------------------------------+-------------------------------------+
| NET EQUITY & DRAWDOWN CURVE (PAPER | ₹ | Updated 10:42:15)  | STRATEGY CONTRIBUTION (NET)         |
| [1D] [1W] [1M] [ALL]                                        | Strategy      | Gross  | Cost | Net |
|                                                             | ORB_15M_v1.2  | +1,950 | -260 |+1.69|
|   [ TradingView Lightweight Charts Canvas ]                 | VolBrk_Day_v1 | +1,120 | -180 | +940|
|   (Upper pane: Net Equity vs Gross line)                    | MeanRev_CNC   |   -170 |  -50 | -220|
|   (Lower pane: Underwater Drawdown %)                       +-------------------------------------+
|                                                             | PORTFOLIO ALLOCATION                |
|                                                             | Cash 63% | IT 18% | Bank 11% | Ind 8% |
+-------------------------------------------------------------+-------------------------------------+

+-----------------------------------------------+---------------------------------------------------+
| RECENT ORDERS & TRADES (Click -> Trace)       | CRITICAL ALERTS & RECENT AGENT ACTIVITY           |
| Time     Sym      Side Qty   Status   Slip    | [WARN] 10:12 DataValidator: SBIN spread 17bps>15  |
| 10:35:02 INFY     BUY  100   FILLED  +2.1bps  | [INFO] 10:35 ExecMgr: Order GRW984122 reconciled  |
| 10:18:44 TCS      SELL  25   OPEN    --       | [INFO] 10:30 Scanner: 142/1000 symbols scanned    |
| 09:45:01 HDFCBANK BUY   50   FILLED  +1.4bps  | Agent Summary: 9/9 Deterministic OK | 1 AI Idle   |
+-----------------------------------------------+---------------------------------------------------+
```

---

## 3. Module B: Agent Operations Center (`/agents`) & Module C: Trace Explorer (`/traces`)

### Module B Layout
```text
+---------------------------------------------------------------------------------------------------+
| AGENT & SERVICE REGISTRY   Filter: [All] [Deterministic Services (9)] [AI Assistant (1)]          |
+-------+--------------------+--------------+----------+---------------+----------+---------+-------+
| ID                   | Name               | Kind         | Status   | Current Task  | Heartbeat| Done/Err| Acts  |
+----------------------+--------------------+--------------+----------+---------------+----------+---------+-------+
| market-scanner       | Market Scanner     | SERVICE (P1) | RUNNING  | scan_rvol_1m  | 1s ago   | 412 / 0 | [||]  |
| data-validator       | Market Validator   | SERVICE (P1) | RUNNING  | check_ticks   | 1s ago   | 1840/ 1 | [Lock]|
| strategy-evaluator   | Strategy Evaluator | SERVICE (P2) | IDLE     | wait_bar_5m   | 2s ago   |  84 / 0 | [||]  |
| signal-generator     | Signal Generator   | SERVICE (P2) | IDLE     | wait_eval     | 2s ago   |  19 / 0 | [||]  |
| risk-manager         | Risk Manager       | SERVICE (P2) | RUNNING  | guard_active  | 1s ago   |  19 / 0 | [Lock]|
| execution-manager    | Execution Manager  | SERVICE (P2) | WAITING  | ack_GRW984125 | 1s ago   |   6 / 0 | [Lock]|
| portfolio-reconciler | Portfolio Reconcil | SERVICE (P2) | RUNNING  | poll_15s      | 3s ago   | 215 / 0 | [Lock]|
| analytics-engine     | Analytics Engine   | SERVICE (B)  | IDLE     | next_eod_1545 | 5s ago   |   1 / 0 | [||]  |
| supervisor           | Supervisor         | SERVICE (P2) | RUNNING  | m4_health_chk | 1s ago   | 940 / 0 | [Lock]|
| research-assistant   | Research Assistant | AI_OFFLINE  | IDLE     | offline_only  | --       |   2 / 0 | [Log] |
+-------+--------------------+--------------+----------+---------------+----------+---------+-------+
```

### Module C: Trace Explorer Split View (`/traces/:traceId`)
```text
+--------------------------------------------------+------------------------------------------------+
| TRACE TIMELINE: 01JEQW8Z9R3M2T4X7Y1K5V0B8N     | EVENT INSPECTOR: 01JEQW8Z... (Risk Approved)   |
| Total Duration: 142 ms | Mode: PAPER | INFY      |                                                |
|                                                  | Source:       risk-manager (P2_TRADING_ENGINE) |
| (●) 09:35:00.012 Market Observation [OK]   1ms   | Trace ULID:   01JEQW8Z9R3M2T4X7Y1K5V0B8N       |
|  |                                               | Parent ULID:  01JEQW8Z9R3M2T4X7Y1K5V0B8M       |
| (●) 09:35:00.015 Market Scanner     [OK]   3ms   | Occurred UTC: 2026-12-10T04:05:00.024112Z      |
|  |                                               | Sequence:     412 | Duration: 1.8 ms           |
| (●) 09:35:00.019 Strategy Evaluator [OK]   4ms   | Refs:         signal_id | order_ref ORBINFY001 |
|  |                                               |                                                |
| (●) 09:35:00.023 Signal Generator   [OK]   1ms   | STRUCTURED DECISION EVIDENCE:                  |
|  |                                               |  - kill_switch_halted: false       [PASS]      |
| [●] 09:35:00.025 Risk Manager       [OK]   2ms <-|  - daily_loss_pct: 0.00% <= 1.50%  [PASS]      |
|  |                                               |  - single_pos_wt:  5.20% <= 10.0%  [PASS]      |
| (●) 09:35:00.028 Execution Manager  [OK]  78ms   |  - rate_bucket:    1 / 5 req/s     [PASS]      |
|  |                                               |  - issued_token:   hmac_sha256_... (TTL 2.0s)  |
| (●) 09:35:00.106 Groww Ack & Fill   [OK]  32ms   |                                                |
|  |                                               | API CALLS / TOOLS:                             |
| (●) 09:35:00.140 Portfolio Reconcil [OK]   4ms   |  None (Pure deterministic check against cache) |
+--------------------------------------------------+------------------------------------------------+
```

---

## 4. Module D (Analytics), Module E (Markets), Module F (Strategy Lab)

### Module D (`/analytics`): Cost-Truth Waterfall + Metrics
```text
+---------------------------------------------------------------------------------------------------+
| NET P&L RECONCILIATION (Mode: PAPER | Period: Dec 1–10, 2026 | Realized vs MTM Separated)         |
| Gross Realized: +₹18,450 | Explicit Costs: -₹2,110 | Realized Slippage: -₹640 | NET REALIZED: +₹15,700
| Unrealized MTM: +₹2,800  | Est. Exit Cost: -₹320   | NET TOTAL (MTM):  +₹18,180 (+1.82%)          |
+---------------------------------------------------+-----------------------------------------------+
| CUMULATIVE NET vs GROSS EQUITY (Lightweight Cnv)  | PERIOD P&L BARS (Daily / Weekly / Monthly)    |
+---------------------------------------------------+-----------------------------------------------+
| 11 QUANT METRICS (Sample N = 42 closed trades)                                                    |
| Win Rate: 47.6% | Profit Factor: 1.62 | Avg Win: ₹1,180 | Avg Loss: ₹-660 | Expectancy: +₹374    |
| Sharpe (ann): 1.41 | Sortino: 2.04 | Max DD: -2.18% | Calmar: -- (<1yr) | Turnover: 4.2x | Exp: 31%
+---------------------------------------------------------------------------------------------------+
```

### Module E (`/markets`) & Module F (`/strategies`)
- **Module E:** Two-pane split (`32%` Watchlist with Spread/RVOL/Eligibility badges + `68%` Lightweight Charts OHLCV + Volume + Overlay + Freshness/Depth bar).
- **Module F:** Left strategy selector list -> Right workspace with 4 tabs (`Rules & Config Diffs`, `Validation WFA/CPCV/DSR/PBO`, `Paper Results`, `Degradation Alerts`) + guarded `[Promote Mode]` checklist modal.

---

## 5. Module G (Risk), Module H (Orders), Module I (Health M4), Module J (Audit), Module K (Config)

### Module G (`/risk`) & Emergency Stop Modal
```text
+---------------------------------------------------------------------------------------------------+
| RISK UTILIZATION MONITORS                                                                         |
| Daily Loss:  [==--------] -0.12% / -1.50% | Max Drawdown: [===-------] -0.92% / -12.0%            |
| Cash Buffer: [========--] 63.0% >= 20%min | Open Pos: 3 / 8 | Max Single Stock: 7.4% / 10.0%      |
+---------------------------------------------------------------------------------------------------+
| REJECTED & AUTHORIZED INTENTS LOG (Every rejection shows exact rule + numeric failure value)      |
+---------------------------------------------------------------------------------------------------+

--- MODAL: EMERGENCY STOP TRADING (Triggered from Top Bar) ---
+-----------------------------------------------------------------------+
|  !! EMERGENCY TRADING CONTROL — SELECT ACTION SCOPE                   |
|  Current Mode: PAPER | Open Positions: 3 | Pending Entry Orders: 1    |
|                                                                       |
|  (•) Tier 1: LOCKOUT_NEW_ENTRIES (REDUCE_ONLY) [Safe Default]         |
|      Stops new entries; keeps broker SL/GTT/OCO exits working.        |
|  ( ) Tier 2: CANCEL_PENDING_ENTRIES (Blocks New + Cancels Open Entry) |
|  ( ) Tier 3: Pause Signal/Strategy Evaluators (Manual Exit Watch)     |
|  [x] Tier 4: FLATTEN_ALL (Disabled in Release 1 per ADR / Arch §6)    |
|                                                                       |
|  Reason (audited): [________________________________________]         |
|                            [ Cancel ]    [ EXECUTE SELECTED STOP ]    |
+-----------------------------------------------------------------------+
```

### Module I: MacBook Air M4 System Health (`/health`)
```text
+-----------------------+-----------------------+-----------------------+---------------------------+
| M4 CPU & THERMAL      | 16 GB UNIFIED MEMORY  | SQLITE & BACKUPS      | GROWW API & RATE BUCKETS  |
| Total CPU: 4.2%       | Used: 7.8 / 16.0 GB   | WAL Size: 1.4 MB      | Orders: 4 / 250 min       |
| P-Cores: 2% E-Cor: 6% | Pressure: NORMAL      | Last Backup: 16:00 OK | Live:  12 / 300 min       |
| Thermal: NOMINAL      | Swap Used: 0 MB       | Integrity: OK         | Token Exp: 19h 18m left   |
| Core Engine RSS:380MB | UI Backend RSS: 95MB  | Disk Free: 214 GB     | RTT p50: 68ms p95: 142ms  |
+-----------------------+-----------------------+-----------------------+---------------------------+
```
*(Module H = tabbed Order Lifecycle + Reconciliation Diffs; Module J = searchable append-only Audit Table + CSV/JSONL export; Module K = read-only Config Tabs until M11 with boolean `configured: true/false` credential status only.)*
