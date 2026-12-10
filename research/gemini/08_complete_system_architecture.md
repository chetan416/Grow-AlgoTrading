# Deliverable 8: Complete System Architecture (Module 6)

> **Core Architectural Invariant:** Deterministic, single-process asynchronous execution (`Python 3.12 + asyncio/uvloop`) separated cleanly into **13 modular engines** with explicit typed contracts (`Pydantic v2`), **independent pre-trade Risk Veto**, **SQLite WAL atomic state persistence**, and a **strictly air-gapped read-only AI Research Assistant** that cannot place orders or override risk controls.

---

## 1. High-Level System & Control Flow Diagram

```mermaid
flowchart TB
    subgraph External["External Services (Groww & NSE/BSE)"]
        GF["GrowwFeed NATS WebSocket\n(Market Ticks + Order/Pos Updates)"]
        GREST["Groww REST HTTPS API\n(Orders, Smart Orders, Margins, Candles)"]
        GCSV["Groww Instruments CSV\n(Daily Master)"]
    end

    subgraph CoreLive["Live Deterministic Trading Core (Python asyncio / uvloop)"]
        MDE["1. Market Data Engine"]
        IUM["2. Instrument Universe Manager"]
        DSE["3. Data Storage Engine\n(SQLite WAL + DuckDB/Parquet)"]
        FEE["4. Feature Engineering Engine"]
        SE["5. Strategy Engine"]
        SVE["6. Signal Validation Engine"]
        PM["8. Portfolio Manager"]
        IRE["7. Independent Risk Engine\n(Hard Veto Gate)"]
        OEE["9. Order Execution Engine"]
        ORE["10. Order Reconciliation Engine"]
        MAE["11. Monitoring & Alerting Engine"]
    end

    subgraph OfflineResearch["Offline Research & Advisory Boundary (NO API KEYS / NO EXEC ACCESS)"]
        PAE["12. Performance Analytics Engine"]
        ARA["13. AI Research Assistant\n(Claude Code / Gemini — Read-Only)"]
    end

    GCSV -->|08:30 IST Daily| IUM
    GF -->|NATS Protobuf| MDE
    GREST -->|REST Snapshots / Hist| MDE
    IUM -->|Eligible Symbols & Lot Sizes| MDE
    IUM -->|Contract Metadata| PM

    MDE -->|Normalized Tick/Bar| DSE
    MDE -->|Closed Bar / Tick Event| FEE
    FEE -->|Causal Feature Vector| SE
    SE -->|Raw SignalEvent| SVE
    SVE -->|Validated Signal| PM
    PM -->|Sized OrderIntent| IRE
    IRE -->|Approved + Token| OEE
    IRE -->|Veto / Breach Alert| MAE

    OEE -->|Idempotent REST + Rate Limit| GREST
    OEE -->|Pending Order Ledger| DSE
    GF -->|order_updates / pos_updates| ORE
    GREST -->|Poll Positions/Holdings/Orders| ORE
    ORE -->|State Sync & Anomaly Flags| DSE
    ORE -->|Sync Position/Cash State| PM
    ORE -->|Mismatch / Ghost Pos Alert| MAE
    MDE -->|Stale Feed Alert| MAE

    DSE -.->|Anonymized Read-Only Export| PAE
    PAE -.->|Post-Trade Reports| ARA
    ARA -.->|Human-Reviewed Code PRs| SE
```

---

## 2. Live Order Execution & Risk Veto Sequence

```mermaid
sequenceDiagram
    participant MDE as Market Data Engine
    participant FEE as Feature Engine
    participant SE as Strategy Engine
    participant SVE as Signal Validator
    participant PM as Portfolio Manager
    participant IRE as Independent Risk Engine
    participant OEE as Order Execution Engine
    participant DB as SQLite WAL
    participant API as Groww REST API
    participant ORE as Reconciliation Engine

    MDE->>FEE: Closed Bar t (verified timestamp <= now)
    FEE->>SE: FeatureSnapshot(t)
    SE->>SVE: SignalEvent(BUY/SELL, score, stop, horizon)
    SVE->>SVE: Check data freshness, spread, liquidity, regime
    SVE->>PM: ValidatedSignal
    PM->>IRE: OrderIntent(symbol, qty, product, limit_price, stop_price)
    IRE->>IRE: Check Kill Switch, Daily Loss, MDD, Exposure, OPS Cap, Idempotency
    alt Risk Veto
        IRE-->>DB: Log RiskRejection
        IRE-->>PM: REJECTED(reason)
    else Risk Approved
        IRE->>OEE: RiskApprovalToken(TTL=2s, intent_hash)
        OEE->>DB: Persist NEW order + deterministic order_reference_id
        OEE->>API: POST /v1/order/create (inside token-bucket <=5 req/s)
        API-->>OEE: groww_order_id / ACK
        OEE->>DB: Update status = SUBMITTED/OPEN
        API-->>ORE: GrowwFeed order_updates + periodic poll
        ORE->>DB: Update FILLED / PARTIAL / REJECTED + attach SL/OCO
    end
```

---

## 3. Specification of All 13 Modular Engines

### 1. Market Data Engine (`src/data/market_data.py`)
- **Responsibilities:**
  - Maintains `GrowwFeed` NATS-over-WebSocket connection for up to 1,000 active instruments (`CASH`, `FNO`, `Indices`).
  - Aggregates ticks into deterministic bar intervals (`1m`, `5m`, `15m`, `1d`) aligned strictly to IST exchange boundaries (`09:15:00`).
  - Computes incremental intraday VWAP starting strictly at `09:15:00` (if reconnected mid-day, automatically backfills missing minutes from `GET /v1/historical/candles` before re-enabling signals!).
  - Publishes `TickEvent`, `BarClosedEvent`, and `FeedHealthEvent` (measuring tick arrival lag).
- **Failure Handling:** Exponential backoff reconnect (`1s, 2s, 4s, 8s, max 30s`); immediately marks feeds **STALE** if no heartbeat/market tick arrives for `> 15 seconds` during market hours (`09:15–15:30 IST`), halting new entries in Engine 6.

### 2. Instrument Universe Manager (`src/universe/manager.py`)
- **Responsibilities:**
  - Downloads `https://growwapi-assets.groww.in/instruments/instrument.csv` daily at `08:30 IST` (pre-market).
  - Resolves `trading_symbol`, `groww_symbol`, `exchange_token`, `isin`, `lot_size`, `tick_size`, and `expiry_date`.
  - Applies dynamic liquidity & investability screens: minimum trailing 20-day median daily turnover (`>= ₹25 Cr`), excluded ASM/GSM/T2T surveillance stocks, F&O ban list checks, and `<= 1,000` active subscription cap budget.
- **Failure Handling:** If daily CSV download fails or yields abnormal row drop (`> 20%` fewer symbols), refuses to overwrite yesterday's verified snapshot and triggers critical pre-market alert.

### 3. Data Storage Engine (`src/storage/store.py`)
- **Responsibilities:**
  - **Transactional Ledger (`SQLite WAL`):** Stores `orders`, `trades`, `positions_local`, `positions_broker`, `risk_state`, `audit_events` (5-year compliance trail), and `idempotency_keys`.
  - **Analytical Time-Series (`Parquet + DuckDB`):** Writes daily partitioned OHLCV, feature vectors, option chain snapshots, and execution slippage logs to `data/parquet/...`.
- **Failure Handling:** `fsync` / `PRAGMA synchronous=FULL` on order submission & risk state updates; automated daily encrypted backup of SQLite DB + Parquet delta after market close (`16:00 IST`).

### 4. Feature Engineering Engine (`src/features/pipeline.py`)
- **Responsibilities:**
  - Maintains rolling memory-bounded `NumPy`/`Polars` state buffers per subscribed symbol (`e.g., last 250 bars`).
  - Computes pure causal indicators (`ATR`, `RVOL`, `EMA`, `RSI`, `BBW`, `VWAP`, `OBI` execution guard) shared identically between **live trading** and **backtesting** (preventing train/serve skew!).
- **Failure Handling:** Rejects/quarantines symbol bars containing `NaN`, zero/negative prices, or timestamp regressions (`t <= prev_t`), emitting a `DataQualityAlert`.

### 5. Strategy Engine (`src/strategies/base.py`)
- **Responsibilities:**
  - Executes isolated, stateless-per-bar strategy plugins (`TrendFollower`, `VolatilityBreakout`, `OpeningRangeBreakout`, `MeanReversionDaily`).
  - Outputs standardized `SignalEvent(strategy_id, symbol, side, target_weight_or_r, stop_price, target_price, valid_until_ts, rationale_dict)`.
  - **Strict Isolation:** Strategy Engine has **zero access** to Groww client objects, credentials, or capital balances.
- **Failure Handling:** Unhandled exception inside any strategy plugin catches cleanly, isolates/disables *that* strategy ID, alerts the operator, and leaves existing Risk/Exit supervision intact!

### 6. Signal Validation Engine (`src/validation/signal_guard.py`)
- **Responsibilities:** Pre-sizing sanity & microstructure filter verifying:
  1. Market session window validity (no intraday entries before `09:20` or after `14:45` IST unless strategy explicitly permits; no entries during MWCB market halts).
  2. Data freshness (`now - last_tick_ts <= max_staleness_sec`).
  3. Quote sanity (`best_ask > best_bid > 0` and `(ask - bid)/mid <= max_spread_bps` e.g., `15 bps`).
  4. Circuit/band buffer (rejects buys within `1.5%` of upper circuit / sells within `1.5%` of lower circuit).
  5. Signal expiry (`now <= signal.valid_until_ts`).
- **Failure Handling:** Drops invalid signals with structured `ValidationRejectionLog` for Engine 12 analytics.

### 7. Independent Risk Engine (`src/risk/engine.py`)
- **Responsibilities:** Hard **pre-trade gatekeeper** running independently of strategy logic. Evaluates every `OrderIntent` against immutable limits (`Deliverable 9`):
  - Global Kill Switch state (`ACTIVE` vs `HALTED`)
  - Max Daily Loss & Max Drawdown from peak equity
  - Max Capital Allocation & Margin buffer (queries cached + fresh `/v1/margins/detail/user`)
  - Max Single-Position Exposure & Sector Concentration
  - Max Open Positions count
  - Client-side Rate Cap (`<= 5 req/sec`, `<= 150 req/min`) & Daily Order Cap
  - Duplicate Order / Re-entry Cool-down check
  - Allows **RISK-REDUCING / EXIT / STOP-LOSS** orders even when new entries are frozen (`REDUCE_ONLY` mode), unless Kill Switch explicitly halts all API traffic!
- **Interface:** Emits cryptographically/HMAC-signed `RiskApprovalToken(intent_hash, expires_at)` valid for `2.0 seconds`. Engine 9 refuses any order without a valid unexpired token!

### 8. Portfolio Manager (`src/portfolio/manager.py`)
- **Responsibilities:**
  - Converts validated signals into concrete `OrderIntent` targets using volatility-normalized sizing (`Deliverable 6`), lot-size rounding (`FNO`), minimum economic notional floor (`>= ₹50,000` to keep ₹20 brokerage `<= 4 bps`), and net portfolio exposure targets.
  - Resolves conflicting signals across strategies (e.g., nets or prioritizes based on strategy risk budget rather than firing contradictory buy+sell churn on the same stock).
  - Pre-checks estimated margin via `POST /v1/margins/detail/orders` before routing F&O intents to Risk Engine.

### 9. Order Execution Engine (`src/execution/router.py`)
- **Responsibilities:**
  - Consumes `RiskApprovalToken` + `OrderIntent`.
  - Generates deterministic idempotent `order_reference_id` (e.g., `f"{strat_short}-{symbol}-{bar_epoch}-{seq}"`), checks SQLite `idempotency_keys` to prevent double-submission on retries.
  - Applies Groww rate-limit token bucket (`5/s` order calls, `150/m` hard ceiling — safely below Groww's `10/s, 250/m` and NSE's `10 OPS`).
  - Chooses execution order type: `LIMIT` (collared within aggressive tick offset to guard against slippage & LPP rejections) or `SL`/`SL_M`/`OCO` smart orders (`POST /v1/order-advance/create`).
  - Handles intraday `15:10 IST` scheduled `MIS` flatten sweeps ahead of Groww's auto-square-off window.
- **Failure Handling:** NEVER blindly retries `POST /v1/order/create` on network read timeout! On timeout/5xx, immediately transitions order to `UNKNOWN_PENDING_RECON` and triggers Engine 10 (`get_order_detail` / `get_order_list` lookup by `order_reference_id`) before deciding whether to resubmit!

### 10. Order Reconciliation Engine (`src/reconciliation/reconciler.py`)
- **Responsibilities:**
  - Combines asynchronous `GrowwFeed` (`order_updates`, `position_updates`) with scheduled REST polling (`every 15–30s` when orders are open, `every 2–5 min` idle, respecting Non-Trading `20/s, 500/m` limits).
  - Reconciles **three views of truth**: (1) Local SQLite `orders/positions`, (2) Groww `/v1/order/list` & `/v1/positions/user`, (3) Groww `/v1/holdings/user` & `/v1/margins/detail/user`.
  - Automatically arms protective stop-loss / `OCO` exit legs once an entry order reports `FILLED` (or `PARTIALLY_FILLED` above minimum threshold).
- **Failure Handling:** If broker position != local position for `> 2` consecutive polls (ghost fill, manual app trade, or missed WebSocket update), freezes new entries (`REDUCE_ONLY` mode) and fires a high-priority `RECONCILIATION_MISMATCH` alert!

### 11. Monitoring and Alerting Engine (`src/monitoring/alerts.py`)
- **Responsibilities:**
  - Heartbeat monitor across event loop lag (`asyncio` loop drift > 500 ms), WebSocket uptime, token expiry countdown (must refresh cleanly at `06:15–08:30 IST`), VPS CPU/RAM/disk, and API latency percentiles.
  - Sends tiered alerts via **Telegram Bot API / Email / SMS webhook**:
    - `INFO`: Daily startup/token refresh, morning instrument check, EOD summary.
    - `WARNING`: WebSocket reconnect, `429` throttle warning, elevated slippage.
    - `CRITICAL`: Kill-switch trip, reconciliation mismatch, daily loss breach, orphaned open `MIS` position after `15:12 IST`.

### 12. Performance Analytics Engine (`src/analytics/attribution.py`)
- **Responsibilities:**
  - Runs end-of-day (`15:45 IST` onward) batch jobs over SQLite + Parquet ledgers.
  - Computes realized vs modeled slippage (`fill_price - signal_decision_price`), full Indian statutory cost attribution (`brokerage`, `STT`, `exchange`, `IPFT`, `SEBI`, `stamp`, `GST`, `DP`), rolling 12-metric health dashboard (`Deliverable 10`), and tax-ledger export (`Intraday Speculative` vs `F&O Non-Speculative` vs `STCG/LTCG Delivery` for ITR-3).

### 13. AI Research Assistant (`research/assistant/` — Strictly Air-Gapped!)
- **Responsibilities:**
  - Uses Claude Code / Claude Pro / Gemini Deep Research **offline** to:
    1. Synthesize quantitative finance literature and draft candidate feature/strategy modules.
    2. Analyze anonymized post-trade slippage logs, regime degradation reports, and risk-rejection statistics produced by Engine 12.
    3. Write `pytest` / `hypothesis` unit and look-ahead bias tests during software engineering.
- **Hard Architectural Guardrails (Mandatory Safety Boundary):**
  - **No Live Credentials:** Never passes Groww `API_KEY`, `API_SECRET`, `ACCESS_TOKEN`, or `TOTP` secrets into LLM prompts, MCP tools, or agent contexts.
  - **No Live Execution / Parameter Authority:** No MCP server or tool bridges the AI Assistant to Engine 7 (`Risk Engine`) or Engine 9 (`Order Execution`).
  - **Human-in-the-Loop Promotion Gate:** Every strategy or parameter change suggested by the AI Assistant must enter Git via PR, pass automated `pytest` + backtest Walk-Forward/DSR/PBO gates (`Deliverable 10`), and receive explicit human sign-off before deployment.

---

## 4. End-to-End Daily Lifecycle Orchestration (IST)

| Time (IST) | Automated System Action | Engines Involved |
| :--- | :--- | :--- |
| **06:05 – 08:15** | Old token expired at 06:00; scheduled daemon refreshes daily Groww token (TOTP/OAuth flow) + verifies Static IP outbound egress check. | Auth Daemon + Engine 11 |
| **08:30** | Download daily `instrument.csv`, refresh tradable universe, check F&O ban list, fetch available margin & overnight holdings/positions. | Engines 2, 3, 8, 10 |
| **08:45** | Connect `GrowwFeed` NATS WebSocket, subscribe active instruments (`<= 1,000`), seed trailing historical candles (`1m`/`1d`). | Engines 1, 3, 4 |
| **09:00 – 09:15** | NSE Pre-Open session: monitor feed health only; **trading entries blocked** until continuous session stabilizes (`09:16`–`09:20`). | Engines 1, 6, 11 |
| **09:15 – 15:10** | Continuous intraday event loop: bar aggregation -> features -> strategies -> validation -> portfolio -> risk veto -> execution -> reconciliation. | Engines 1–11 |
| **15:10 – 15:15** | **Hard `MIS` Square-Off Window:** Auto-flatten all `MIS` intraday legs cleanly before Groww RMS square-off penalties; verify zero `MIS` remnants. | Engines 8, 9, 10 |
| **15:18 – 15:28** | Daily Swing / `CNC` close-window evaluations (if running EOD delivery rebalance strategies). | Engines 4–10 |
| **15:45 – 16:30** | Final full broker reconciliation, Parquet daily snapshot archival, EOD cost/slippage/tax attribution report, and Telegram EOD digest. | Engines 3, 10, 11, 12 |
| **Post-16:30** | Optional read-only diagnostic export to AI Research Assistant for offline human review. | Engine 13 |
