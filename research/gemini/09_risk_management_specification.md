# Deliverable 9: Institutional-Quality Risk Management Specification (Module 7)

> **Core Risk Philosophy:** On a retail API connection with external broker dependencies, **capital preservation is strictly prioritized over signal capture**. Every safeguard below runs inside the **Independent Risk Engine (Engine 7)**, completely decoupled from strategy alpha logic, failing **closed** (blocking new exposure) on any uncertainty.

---

## 1. Comprehensive Quantitative Risk Safeguards (15 Mandatory Controls)

| # | Control Dimension | Quantitative Default Limit (`Configurable Bounds`) | Deterministic Enforcement Mechanism |
| :--- | :--- | :--- | :--- |
| **1** | **Max Capital Allocation** | Never deploy `> 80%` of clear margin/cash in `MIS`/`FNO`; keep `>= 20%` cash buffer for intraday MTM swings & slippage. | Engine 7 compares `required_margin + existing_used` against `0.80 * net_available_margin` via `/v1/margins/detail/user` + `/orders`. |
| **2** | **Max Position Exposure** | Single equity `<= 10%` of total equity (max `0.5%–1.0%` stop-loss equity risk per trade); single sector `<= 25%`; F&O notional leverage `<= 2.0x` net equity. | Hard cap applied inside Engine 7 before signing `RiskApprovalToken`. Orders exceeding cap are scaled down or rejected. |
| **3** | **Max Daily Loss Limit** | **`-1.5%` to `-2.0%` of day-start equity** (realized + unrealized MTM combined). | Triggering daily loss trips **Daily Kill Switch**: cancels open entry orders, flattens intraday `MIS`/short positions (or places protective stops on `CNC`), locks system until next day manual reset. |
| **4** | **Max Portfolio Drawdown** | **Soft Throttle at `-8%`** from Peak Equity (cut position sizes by 50%); **Hard System Halt at `-12%` to `-15%`** MDD. | Requires formal human post-mortem & strategy validation review before re-enabling live trading. |
| **5** | **Stop-Loss Handling** | **100% of open positions MUST have an active stop** (`SL`/`SL_M`/`OCO` on broker server OR deterministic client monitor for `CNC` gaps + broker `GTT` catastrophe backup). | If protective stop leg fails placement after entry fill, immediately market-flatten the unprotected entry within `2 seconds`! |
| **6** | **Max Open Positions** | `<= 6–8` concurrent intraday positions; `<= 10–12` concurrent `CNC` swing positions. | Enforced against reconciled union of local + broker positions (prevents strategy stacking from draining margin). |
| **7** | **Order Frequency Limits** | Client token-bucket capped at **`<= 5 req/sec`** and **`<= 150 req/min`** (well below Groww's `10/s, 250/m` & NSE `10 OPS`); max **`50` orders/day** per strategy; OTR guard **`<= 15:1`**. | Blocks infinite retry/cancel loops ("algo gone wild"). Crossing internal daily order ceiling freezes new entries immediately. |
| **8** | **Duplicate Order Prevention** | Deterministic `order_reference_id` hashed on `(strategy_id, symbol, side, bar_timestamp, leg_seq)` + `15-second` same-symbol/side cooldown lock. | Checked atomically inside SQLite `WAL` (`UNIQUE` constraint on `order_reference_id`) before calling `POST /v1/order/create`. |
| **9** | **Stale Data Detection** | Tick age `> 15 sec` (or closed-bar arrival delay `> 5 sec` past bar close) marks symbol `STALE`; `> 30 sec` global feed silence marks `MARKET_FEED_DOWN`. | Engine 6 & 7 immediately block all **new entry orders**; open positions rely on already-armed broker `SL`/`OCO`/`GTT` stops until feed recovers. |
| **10** | **API Disconnection Handling** | HTTP `5xx`, connection timeout (`> 3s`), or consecutive `3` REST failures switches system to `DEGRADED_RECON_ONLY`. | Exponential backoff reconnection; zero blind order retries; queries `/v1/order/list` to resolve `UNKNOWN` order states before resuming. |
| **11** | **Partial Execution Handling** | Track `filled_qty` vs `pending_qty` on every `OPEN`/`PARTIAL` order. Timeout unfilled remainder (`IOC` or `T_wait = 30–60s` for `LIMIT`), then cancel remainder. | Protective stop-loss / `OCO` quantity is dynamically matched strictly to **actual `filled_qty`** (never over-sizing a stop leg to turn a partial buy into an accidental short!). |
| **12** | **Unexpected Position Detection** | Any discrepancy between `SQLite local_positions` and `/v1/positions/user` + `/v1/holdings/user` persisting across `2` reconciliation cycles (`~30s`). | Immediate transition to `HALT_NEW_ENTRIES` + Critical Telegram alert. Never automatically flatten manual Demat holdings blindly—require explicit tagged isolation or human action! |
| **13** | **Emergency Kill Switch** | Three independent kill triggers: **(a)** Automated Risk breach, **(b)** Telegram `/kill` command / local CLI trigger, **(c)** Dead-man's switch file/heartbeat. | Sequence: `1) Block all new OrderIntents` -> `2) Cancel all pending OPEN entry orders` -> `3) Optional Flatten-All Intraday MIS/FNO` -> `4) Persist LOCKED state to SQLite` -> `5) Send Critical Alert`. |
| **14** | **Broker Reconciliation** | Event-driven (`GrowwFeed order_updates`) + Polling (`15s` active / `3m` idle / `15:12 IST` pre-close sweep / `15:45 IST` EOD). | Reconciles order status, average fill price, realized/unrealized MTM, and available margin; logs every diff to 5-year audit ledger. |
| **15** | **Credential Security** | Keys/Secrets/TOTP stored in **macOS Keychain** (`keyring`) or encrypted `systemd` `EnvironmentFile` (`chmod 600`); **zero `.env` commits**; IP whitelist restricted to dedicated Static IP. | API tokens rotated daily at 06:00 AM; separate read-only AI research exports stripped of all tokens/account IDs; 2FA active on Groww web portal. |

---

## 2. Deterministic Incident Response Playbooks

### Scenario A: Network / ISP Failure (Home Mac or VPS Network Drop)
1. **Detection (`0–15s`):** `GrowwFeed` NATS ping fails or REST heartbeat throws `ConnectError` / DNS error.
2. **Immediate Protection:** Because **all active trades carry broker-side `SL` / `GTT` / `OCO` stops placed immediately upon entry fill**, existing downside risk remains guarded at Groww/NSE even while our process is offline!
3. **Recovery Upon Reconnect:**
   - Re-establish TCP/NATS connection; wait for `10s` stable feed before lifting `STALE` flag.
   - Run **Full Reconciliation Sweep** (`get_order_list`, `get_positions`, `get_holdings`, `get_margins`) to catch any fills/SL triggers that occurred during the blackout.
   - Backfill missed intraday candles via `GET /v1/historical/candles` so indicators (`VWAP`, `ATR`, `EMA`) do not distort.
   - *Rule:* If outage spans across `15:05–15:15 IST` with open `MIS` positions, keep phone/Groww Mobile App ready as manual Level-2 fallback!

### Scenario B: Market Halts (MWCB 10%/15%/20% or Individual Stock Circuit Lock)
1. **Detection:**
   - `Nifty 50` drop hits 10% / 15% / 20% MWCB thresholds (`Deliverable 3`), OR individual symbol `last_price == lower_circuit_limit` / `upper_circuit_limit` with zero bid/ask depth on one side (from `/v1/live-data/quote`).
2. **System Behavior:**
   - Immediately freeze **all new entries** across affected symbol(s) or market-wide during MWCB halt.
   - Cancel pending unfilled entry limit orders cleanly (do not spam orders during pre-open/halt windows—avoids `REJECTED` churn and OTR inflation).
   - If a long `MIS` stock hits **lower circuit** (no buyers): **stop spamming market sell orders** (triggers `429` rate limit!); convert to single resting `LIMIT` sell at `lower_circuit` and trigger `CRITICAL` operator alert for overnight conversion (`MIS -> CNC` margin check) or manual risk handling.

### Scenario C: Groww API Outage / `429` Storm / `6:00 AM` Token Expiry Bug
1. **Detection:** Consecutive HTTP `500/502/503/504`, `401 Unauthorized`, or `GrowwAPIRateLimitException` (`429`).
2. **System Behavior:**
   - **`401 Unauthorized`:** Attempt **at most 1** scheduled token refresh (respecting `150/24h` auth cap); if refresh fails, halt automated trading and alert immediately (`CRITICAL`).
   - **`429 Rate Limit`:** Pause non-critical polling (`Live Data` & `Non-Trading` buckets) immediately for `60 seconds` so critical **Exit / Stop-Loss** order budget remains unthrottled!
   - **Order `5xx` / Timeout:** **NEVER retry `POST /v1/order/create` blindly** (could double-buy!). Query `GET /v1/order/list` filtering by our unique `order_reference_id`; only submit a new order if verified absent after timeout settle window.

### Scenario D: Abnormal Price Movements / Flash Crash / LPP Rejection
1. **Detection:** Single bar move `> 4 * ATR(20)`, spread `> 50 bps`, sudden `> 5%` tick spike, or exchange `REJECTED` due to **Limit Price Protection (LPP)** or dynamic price bands.
2. **System Behavior:**
   - **Spike/Spread Guard:** Engine 6 blocks market/breakout entries during extreme spread widening (`> 15–25 bps` on Nifty 100 cash) — prevents getting filled at catastrophic fat-finger wicks.
   - **Stop-Loss vs. LPP Protection:** Note that pure `SL_M` orders can suffer extreme slippage in flash crashes or be rejected/restricted in illiquid F&O strikes. Use **`SL` (Stop-Loss Limit)** with a disciplined volatility-scaled limit buffer (`trigger_price` + `0.3%–0.5%` slippage tolerance), monitored by Engine 10: if price gaps completely past the limit buffer leaving the `SL` order `OPEN` unfilled for `> 10 seconds`, Engine 10 re-prices conservatively inside the live LPP band to guarantee exit!

---

## 3. Sources
- Groww Rate Limits, Error Envelopes & Smart Orders: https://groww.in/trade-api/docs
- NSE Market-Wide Circuit Breakers & Limit Price Protection (LPP): https://www.nseindia.com
- SEBI Retail Algorithmic Trading Risk & Audit Guidelines (`SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013` & `NSE/INVG/67858`)
