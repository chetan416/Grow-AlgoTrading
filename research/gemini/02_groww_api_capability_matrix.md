# Deliverable 2: Groww API Capability Matrix & Technical Assessment (Module 1)

> **Official Primary Source:** [Groww Trade API Documentation](https://groww.in/trade-api/docs) and official `growwapi` Python SDK changelog (verified through v1.5.0).
> **Evidence Classification Key:**
> - `[Verified Fact]` — Directly observed in official Groww documentation or SDK changelog.
> - `[Reasoned Estimate]` — Derived quantitatively from documented API limits, protocols, and retail broker architecture.
> - `[Requires Confirmation]` — Not unambiguously documented publicly; requires written confirmation from Groww before live deployment.

---

## 1. Executive Summary of Groww API Capabilities

Groww provides a modern, retail-oriented REST and NATS-over-WebSocket trading API suite (`growwapi` Python SDK, v1.5.0 as of December 2025 changelog) covering **NSE** and **BSE** across **Equity Cash (`CASH`)** and **Equity Derivatives (`FNO`)**. Its flat pricing (**₹499/month + 18% GST** for live data and historical candles; ₹0 trial for execution/portfolio endpoints only) makes it economically accessible for personal algorithmic systems.

However, the API enforces strict **categorical rate limits** (most critically, **10 order requests/sec and 250 order requests/min**), **daily token expiration at 6:00 AM IST**, **mandatory whitelisted Static IPv4/IPv6** (modifiable only once every 7 days), and a **3-month rolling ceiling on intraday historical candles** (`1m` to `4h`). Consequently, Groww API is structurally viable for **intraday swing, multi-minute tactical, daily/positional, and low-frequency systematic options/equity strategies**, while being structurally unsuitable for **sub-second scalping, market-making, or deep multi-year intraday backtesting without external historical data**.

---

## 2. Detailed Technical Breakdown by Subsystem

### 2.1 Authentication & Token Lifecycle `[Verified Fact]`
- **Endpoints & Flows:** Supports access token generation via `POST /v1/token/api/access` using API Key + Secret checksum verification, TOTP-based automated session generation (e.g., via `pyotp`), and manual dashboard approval flows.
- **Request Headers:** All authenticated REST requests require:
  - `Accept: application/json`
  - `Authorization: Bearer {ACCESS_TOKEN}`
  - `X-API-VERSION: 1.0`
- **Token Expiration:** Access tokens expire daily at **6:00 AM IST**, requiring programmatic re-authentication or manual approval before the 09:00 AM NSE pre-open session.
- **Auth Rate Limits:** **5 requests/sec**, **30 requests/min**, and **150 token requests per 24 hours**.
- **Compliance Alignment Gap `[Requires Confirmation]`:** Under SEBI circular `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013` and NSE operational standards (fully effective April 1, 2026), brokers must enforce OAuth + 2FA and daily logout. Whether Groww's unattended API Key + TOTP flow remains permitted indefinitely or will require daily interactive OAuth 2FA browser consent must be confirmed with Groww.

### 2.2 Market Data Endpoints & Instrument Master `[Verified Fact]`
- **Instrument Master:** Static/daily CSV downloaded from `GET https://growwapi-assets.groww.in/instruments/instrument.csv`, containing `exchange`, `exchange_token`, `trading_symbol`, `groww_symbol`, `name`, `instrument_type`, `segment`, `series`, `isin`, `lot_size`, `expiry_date`, `strike_price`, and `tick_size`.
- **Live Snapshot REST Endpoints (Paid Plan Required):**
  - **LTP / OHLC / Quote:** `GET https://api.groww.in/v1/live-data/quote` (plus bulk LTP/OHLC endpoints in SDK v0.0.3+), requiring `exchange`, `segment`, `trading_symbol`. Returns `last_price`, OHLC, volume, OI, circuit limits, best bid/offer, and `depth` (`buy` and `sell` arrays).
  - **Option Chain:** `GET https://api.groww.in/v1/option-chain/exchange/{exchange}/underlying/{underlying}?expiry_date={expiry_date}` (added in SDK v1.3.0, Nov 2025). Returns CE/PE LTP, OI, volume, and Greeks across strikes.
  - **Greeks:** Exposed via Option Chain / Live Data endpoints (Delta, Gamma, Theta, Vega, IV).
- **Live Data Rate Limits:** **10 requests/sec**, **300 requests/min**.

### 2.3 Live Streaming & WebSocket (`GrowwFeed`) `[Verified Fact]`
- **Protocol:** Uses **NATS messaging over WebSockets** with **Protobuf** binary response parsing (stabilized in SDK v0.0.7 and NATS ping handling fixed in v1.1.0, Oct 2025).
- **SDK Interface:** `GrowwFeed(groww_client)` supports both **synchronous** cache reads (e.g., `feed.get_ltp()`, `feed.get_stocks_ltp(..., timeout=3)`) and **asynchronous** callbacks (`on_data_received(meta)`).
- **Stream Types:**
  1. Market live data (`CASH`, `FNO`, `Indices`) — LTP, quotes, depth.
  2. Private account feeds: `order_updates` (Equity & FNO) and `position_updates` (FNO).
- **Subscription Cap:** Maximum **1,000 instruments** subscribed concurrently.
- **Unverified Feed Behaviors `[Requires Confirmation]`:**
  - Exact feed aggregation cadence (is Groww streaming every NSE/BSE tick or 500ms–1000ms throttled snapshots?).
  - Whether the 1,000-instrument cap is per WebSocket connection or across the entire account, and how many concurrent `GrowwFeed` connections are permitted.
  - Replay/sequence-number behavior on NATS reconnect (missed messages during disconnect?).

### 2.4 Historical OHLC Availability & Limitations `[Verified Fact]`
- **Current Endpoint:** `GET /v1/historical/candles` (replaces deprecated `GET /v1/historical/candle/range`).
- **Parameters:** `exchange`, `segment`, `groww_symbol` / `trading_symbol`, `start_time`, `end_time`, `candle_interval` (or `interval_in_minutes`).
- **Intervals & Window Constraints:**

| Timeframe Tier | Supported Intervals | Max Span per API Call (`/v1/historical/candles`) | Max Span per Call (Legacy `/range`) | Rolling Retention Window |
| :--- | :--- | :--- | :--- | :--- |
| **Ultra-Short Intraday** | `1 min`, `2 min`, `3 min`, `5 min` | **30 days** | 7 days (1m) / 15 days (5m) | **Last 3 months only** |
| **Mid Intraday** | `10 min`, `15 min`, `30 min` | **90 days** | 30 days (10m) | **Last 3 months only** |
| **Hourly** | `1 hour (60m)`, `4 hours (240m)` | **180 days** | 150 days (1h) / 365 days (4h) | **Last 3 months only** |
| **Daily / Weekly / Monthly** | `1 day`, `1 week`, `1 month` | **180 days** (note: legacy `/range` allowed 1,080 days for 1d & unlimited for 1w) | 1,080 days (1d) / Unlimited (1w) | Multi-year (F&O from **2020** onward) |

- **Critical Research Limitations `[Verified Fact]` / `[Requires Confirmation]`:**
  1. **3-Month Intraday Ceiling:** Three months (~60 trading days) of intraday data is statistically insufficient for walk-forward optimization or multi-regime validation of intraday strategies. An **external historical data vendor** (e.g., NSE Data & Analytics / authorized historical feed vendor) is mandatory for valid intraday strategy R&D.
  2. **Corporate Action Adjustments & Expired F&O `[Requires Confirmation]`:** Groww documentation does not specify whether Cash OHLC candles are split/bonus/dividend-adjusted, nor whether expired F&O contract candles or historical index option chains are queryable after expiry.
  3. **Historical Order Book / Tick Data:** **Not supported** via Groww API.

### 2.5 Order Book Depth Availability `[Verified Fact]`
- **REST & Feed Depth:** `/v1/live-data/quote` and `GrowwFeed` return a `depth` object containing `buy` and `sell` arrays with `price` and `quantity`.
- **Limitations `[Requires Confirmation]`:** Retail exchange feeds in India typically expose **5-level L2 depth** (unless specifically licensed for 20-level L2 or TBT L3). Groww docs' example payload displays only `price` and `quantity` without confirming exact level count (5 vs 20) or number of orders (`orders`) at each price level. **No Level-3 order-by-order feed exists.**

### 2.6 Order Placement, Modification, Cancellation & Smart Orders `[Verified Fact]`
- **Core Order Endpoints:**
  - `POST https://api.groww.in/v1/order/create`
  - `POST https://api.groww.in/v1/order/modify`
  - `POST https://api.groww.in/v1/order/cancel`
  - `GET https://api.groww.in/v1/order/detail/{groww_order_id}` (+ order list & trade list endpoints)
- **Order Parameters:**
  - **Exchanges:** `NSE`, `BSE` (`MCX` / Commodity is **not supported** for API execution).
  - **Segments:** `CASH`, `FNO`.
  - **Products:** `CNC` (Delivery), `MIS` (Intraday), `NRML` (F&O Carry Forward).
  - **Order Types:** `LIMIT`, `MARKET`, `SL` (Stop-Loss Limit), `SL_M` (Stop-Loss Market). *(Note: NSE restricts `SL_M` in certain illiquid options/stocks — exchange rules apply.)*
  - **Validity:** `DAY`, `IOC` (Immediate or Cancel).
  - **Client Tagging:** Supports `order_reference_id` for deterministic client-side idempotency & tracking.
  - **AMO (After Market Orders):** Tracked via `amo_status` in order responses.
- **Smart Orders API (`POST https://api.groww.in/v1/order-advance/create`):**
  - **Supported:** **GTT** (Good Till Triggered — defaults to 1-year validity) and **OCO** (One Cancels the Other — simultaneous target and stop-loss exit legs) for `CASH` and `FNO` only (added in SDK v1.2.0, Oct 2025).
  - **Not Supported:** Bracket Orders (BO — single-call 3-leg entry+target+SL) and Cover Orders (CO) are available in Groww's retail app UI (including commodities), **not** exposed as distinct API order types; instead, traders combine entry orders with OCO/GTT or manage exit legs client-side.
  - **Basket / Iceberg Orders `[Requires Confirmation]`:** Basket margin calculation is supported (`POST /v1/margins/detail/orders`), but single-call atomic multi-leg basket execution and native exchange Iceberg/Slicing parameters are not documented.
- **Order Rate Limits:** **10 requests/sec** and **250 requests/min** shared across create, modify, and cancel. Notice `250/min` averages **4.17 requests/sec**, even though peak 1-second burst allows 10! Exceeding limits raises `GrowwAPIRateLimitException` / HTTP `429`.

### 2.7 Portfolio, Positions, Holdings & Margin APIs `[Verified Fact]`
- **Holdings:** `GET https://api.groww.in/v1/holdings/user` (Demat delivery holdings).
- **Positions:** `GET https://api.groww.in/v1/positions/user` (active/closed intraday & F&O positions by segment; includes `realised_pnl` since v1.2.0).
- **User Profile:** `GET https://api.groww.in/v1/user/detail` (`vendor_user_id`, `ucc`, `nse_enabled`, `bse_enabled`, `ddpi_enabled`, `active_segments`).
- **Margins:**
  - Account margin: `GET https://api.groww.in/v1/margins/detail/user` (`clear_cash`, `net_margin_used`, `collateral_used`, `collateral_available`, `fno_margin_details`, `equity_margin_details`).
  - Pre-trade margin calculator: `POST https://api.groww.in/v1/margins/detail/orders` (single order and `FNO` basket margin estimation).
- **Non-Trading Rate Limits:** **20 requests/sec** and **500 requests/min** (shared across order status, order list, trade list, positions, holdings, and margins).

### 2.8 Pricing, Static IP, Latency & Deployment `[Verified Fact]` / `[Reasoned Estimate]`
- **Pricing:**
  - **Free Trial (₹0/month):** Execution, smart orders, portfolio, and margin APIs only. **No Live Data and No Historical Data.**
  - **Standard Paid Plan:** **₹499/month + 18% GST = ₹588.82/month** (annual packages available with slight variance). Unlocks Live Data REST, `GrowwFeed` streaming, Option Chain/Greeks, and Historical Candles.
- **Static IP Mandate:** Primary static IPv4/IPv6 + optional secondary static IP configured via Groww API Key dashboard. Dynamic IPs are blocked/rejected for order placement. **Static IP updates are restricted to once every 7 days.**
- **Latency Profile `[Reasoned Estimate]`:** Groww publishes no SLA or latency distribution. End-to-end order RTT (`Mac/VPS -> Public Internet -> Groww API Gateway -> Groww OMS/RMS -> Exchange Lease Line -> NSE/BSE Matching Engine -> Ack back`) typically spans **40 ms to 250+ ms** (from a Mumbai cloud VPS near Groww's AWS ap-south-1 / Mumbai DC) and **80 ms to 400+ ms** from a home Mac ISP connection.
- **Failure Modes:**
  - Structured JSON `ErrorEnvelope` (`status: "FAILURE"`, error codes e.g. `GA004`).
  - HTTP `429 Too Many Requests` / `GrowwAPIRateLimitException`.
  - Daily 6:00 AM token invalidation mid-process if daemon runs overnight without scheduled token refresh.
  - NATS WebSocket silent drop / ping timeout (`GrowwFeedConnectionException`).
  - LPP (Limit Price Protection) or RMS margin rejections returning `REJECTED`.

---

## 3. Master Groww API Capability Matrix

| Capability Domain | Specific Feature | Status | Verified Details / Constraints |
| :--- | :--- | :--- | :--- |
| **Authentication** | Access Token & Bearer Auth | **Supported** | `POST /v1/token/api/access`; expires daily 6:00 AM IST; `X-API-VERSION: 1.0`. |
| **Authentication** | Automated TOTP Token Generation | **Supported** | API Key + Secret checksum + TOTP flow (`pyotp`), subject to `150 calls / 24h`. |
| **Authentication** | Daily SEBI OAuth + 2FA Compliance | **Requires Confirmation** | Confirm if unattended TOTP remains valid post-Apr 2026 OAuth mandate. |
| **Instruments** | Daily Master CSV (`CASH` & `FNO`) | **Supported** | `https://growwapi-assets.groww.in/instruments/instrument.csv`. |
| **Market Data (REST)** | Quote, LTP, OHLC, Bulk LTP | **Supported** (Paid) | `GET /v1/live-data/quote`; capped at `10 req/s`, `300 req/min`. |
| **Market Data (REST)** | Option Chain & Greeks | **Supported** (Paid) | `/v1/option-chain/...`; provides OI, IV, Delta, Gamma, Theta, Vega. |
| **Market Data (Stream)** | NATS WebSocket (`GrowwFeed`) | **Supported** (Paid) | Sync + async callbacks; Protobuf payloads; max **1,000 instruments**. |
| **Market Data (Stream)** | True Tick-by-Tick (L3 / Full Unthrottled) | **Not Supported** | Retail feed is aggregated/L2; confirm exact snapshot cadence (ms). |
| **Order Book Depth** | Live Bid/Ask Depth (`depth.buy/sell`) | **Partially Supported** | Returned in Quote & Feed; depth level count (5 vs 20) & order count unconfirmed. |
| **Order Book Depth** | Historical Order Book Depth | **Not Supported** | No historical L2/L3 endpoints exist. |
| **Historical OHLC** | Daily / Weekly / Monthly Candles | **Supported** (Paid) | `/v1/historical/candles`; F&O from 2020; max 180d/call (new) or 1,080d (legacy). |
| **Historical OHLC** | Intraday Candles (`1m` to `4h`) | **Partially Supported** | Strictly **last 3 months rolling**; insufficient alone for multi-year backtesting. |
| **Historical OHLC** | Expired F&O & Corp-Action Adjusted | **Requires Confirmation** | Not documented whether expired options/futures or split-adjusted cash OHLC exist. |
| **Order Execution** | Equity Cash (`CNC`, `MIS`) & F&O (`NRML`, `MIS`) | **Supported** | `POST /v1/order/create`, `modify`, `cancel`; `NSE` & `BSE`. |
| **Order Execution** | Commodity (`MCX`) / Currency (`CDS`) | **Not Supported** | Explicitly unsupported in API docs/changelog (v1.2.0). |
| **Order Execution** | Smart Orders (`GTT` and `OCO`) | **Partially Supported** | Supported via `/v1/order-advance/create` for `CASH`/`FNO`; no 3-leg BO/CO. |
| **Order Execution** | Native Iceberg / Atomic Basket Orders | **Requires Confirmation** | Basket *margin* API exists; single-call atomic basket/iceberg execution undocumented. |
| **Order Updates** | Streaming Order & FNO Position Feed | **Supported** | `order_updates` and `position_updates` over `GrowwFeed` NATS. |
| **Portfolio & Margin** | Holdings, Positions, Margin & Margin Calc | **Supported** | `/v1/holdings/user`, `/v1/positions/user`, `/v1/margins/detail/user`, `.../orders`. |
| **Rate Limits** | Categorical Throttling (`429`) | **Supported** | Orders: `10/s, 250/m`; Live Data: `10/s, 300/m`; Non-Trade: `20/s, 500/m`. |
| **Compliance / Network** | Static IP Whitelisting | **Supported** (Mandatory) | Primary + optional Secondary IPv4/IPv6; editable **once per 7 days**. |
| **Compliance / Ops** | SEBI Algo ID Tagging (`99999` vs Custom) | **Requires Confirmation** | Confirm exact Algo ID tagging & Nov 2026 tech-savvy declaration flow on Groww. |
| **Testing / Sandbox** | Dedicated Paper Trading / Mock Sandbox | **Requires Confirmation** | Free ₹0 trial connects to live/account order endpoints; no documented sandbox URL. |
| **Performance** | Latency SLA / Co-location | **Not Supported** | Retail internet API; no co-location, DMA, or guaranteed latency SLA. |

---

## 4. Sources
- Groww Trade API Official Documentation: https://groww.in/trade-api/docs
- Groww Python SDK (`growwapi`) & Changelog (v0.0.3 through v1.5.0): https://groww.in/trade-api/docs/python-sdk and https://pypi.org/project/growwapi/
- Groww Endpoints Referenced: `/v1/token/api/access`, `/v1/user/detail`, `/v1/live-data/quote`, `/v1/option-chain/...`, `/v1/historical/candles`, `/v1/order/create`, `/v1/order/modify`, `/v1/order/cancel`, `/v1/order-advance/create`, `/v1/holdings/user`, `/v1/positions/user`, `/v1/margins/detail/user`, `/v1/margins/detail/orders`, `https://growwapi-assets.groww.in/instruments/instrument.csv`.
