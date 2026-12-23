# User Journey Maps: QuantPilot Control Center

> **Reconciled 2026-12-10 (ADR-0008):** imported into the unified repository and aligned with `API_CONTRACTS.md` R1–R10, the M3 domain types and `shared/contracts/*`. Where this document and those disagree, those win.
> Steps that mention `GrowwFeed`, live ticks or intraday candles assume the **paid** Groww tier (C-18). On the free tier the same journeys run on end-of-day data and those widgets show `Unavailable on free tier`.

> Maps the 7 primary operational workflows of the project owner across pre-market startup, live monitoring, anomaly investigation, emergency intervention, research promotion, and post-close accounting.

---

## Journey 1: Morning Pre-Market Readiness & Auth Check (`08:30 – 09:14 IST`)
1. **Trigger:** Owner opens QuantPilot Control Center on MacBook Air M4 (`http://localhost:8000` or VPS Tailscale tunnel) at `08:40 IST`.
2. **System State Check (Top Bar + Module I):**
   - Checks Top Bar: `MODE: PAPER` (or `LIVE`), `Broker API: OK`, `Groww Token: Valid until 06:00 AM tomorrow`, `Static IP: Verified`, `Market Feed: PRE-OPEN`.
   - Checks Module I (`System Health`): `Trading Core: RUNNING`, `SQLite WAL: OK`, `Memory Pressure: NORMAL (6.2 GB / 16 GB)`, `Swap: 0 MB`.
3. **Failure Branch (Token Expired or Static IP Mismatch):**
   - Top Bar flashes `Broker API: AUTH FAILED (401)` + Banner alert `"Daily 06:00 AM token refresh failed — entries locked"`.
   - Owner clicks `Inspect Alert` -> jumps to Module I/C -> sees exact error code (`GA_AUTH_...`), triggers safe morning re-auth workflow (outside UI if manual OAuth required, or inspects Keychain/TOTP daemon logs), verifies `Broker API: OK` before `09:15 IST`.

---

## Journey 2: Tracing an Automated Trade End-to-End (Observability Core)
1. **Trigger:** In **Module A (Executive Overview)** or **Module H (Order Monitor)**, owner notices a new executed trade: `BUY 100 INFY @ ₹1,842.50 (MIS)`.
2. **Action:** Owner clicks the order row (`trace_id: 01JEQW8Z9R3M2T4X7Y1K5V0B8N`).
3. **Trace Explorer (Module C Slide-Over / Page):** Reconstructs the entire causal chain merged across `market.db` and `trading.db` ordered by `(occurred_at, source, sequence)`:
   1. `Market Observation`: Bar `09:35:00 IST` closed (`BAR_CLOSED`, `Close=1842.10, Vol=142,300`).
   2. `market-scanner`: `INFY` passed `RVOL=2.3 >= 2.0` & spread `2.1 bps <= 15 bps`.
   3. `strategy-evaluator`: `ORB_15M_v1.2` evaluated predicate `Close > OR_High (1840.00)` -> **TRUE** (`STRATEGY_EVALUATED`).
   4. `signal-generator`: Emitted `SIGNAL_GENERATED` (`BUY`, stop `1831.20`, target `1864.00`).
   5. `risk-manager`: Evaluated deterministic rules -> `RISK_APPROVED` (daily loss `0.0%`, exposure `5.2% <= 10%`).
   6. `execution-manager`: Computed 8–20 char alphanumeric `order_ref = ORBINFY00120261210` (`ORDER_INTENT_PERSISTED`), dispatched `ORDER_SUBMITTED`.
   7. `Groww Response`: HTTP `200`, `groww_order_id = GRW984122` in `78 ms`.
   8. `Portfolio Reconciler`: Received `GrowwFeed order_updates` `FILLED @ 1842.50` (`slippage: +2.17 bps`), armed `SL` exit leg `@ 1831.20`.
   9. `Trade Record`: Recorded `trd_442` with itemized estimated fee `₹48.10`.
   10. `Portfolio Snapshot`: Updated open positions and unrealized MTM.
4. **Outcome:** In `< 30 seconds`, owner knows **what**, **who**, **why**, **how much risk**, and **exact broker execution quality**.

---

## Journey 3: Investigating a Rejected Signal or Risk Lockout
1. **Trigger:** Market moves sharply at `10:15 IST`; owner expects a breakout entry on `RELIANCE`, sees no position in Module A.
2. **Action:** Navigates to **Module G (Risk Management Center) -> Rejected Trade History**.
3. **Inspection:** Sees `sig_9945 (BUY RELIANCE)` marked `REJECTED` at `10:15:02 IST` with explicit structured rule badge:
   - Rule ID: `RISK_MAX_SPREAD_BPS` / `RISK_DAILY_LOSS_CAP`
   - Plain-English Explanation: `"Rejected: Realized + Unrealized Daily Loss (-₹15,420 / -1.54%) breached hard daily loss limit (-1.50%). System transitioned to REDUCE_ONLY lockout."`
4. **Outcome:** Owner confirms the Risk Engine protected capital exactly as designed without silent errors or guesswork.

---

## Journey 4: Activating Emergency Stop / Kill Switch
1. **Trigger:** Unexpected broker latency spikes (`> 2,000 ms`), abnormal market news shock, or reconciliation mismatch alert (`CRITICAL`).
2. **Action:** Owner clicks persistent red `[ STOP TRADING ]` button in the Top Command Bar from *any* screen.
3. **Confirmation Modal:** Modal forces explicit choice (never ambiguous!):
   - `[Tier 1]` **`LOCKOUT_NEW_ENTRIES` (`REDUCE_ONLY`)** *(Recommended default — keeps broker SL/GTT stops active)*
   - `[Tier 2]` **`CANCEL_PENDING_ENTRIES`** *(Blocks new + cancels open entry orders)*
   - `[Tier 3]` **Pause Pausable Strategy Evaluators** *(Never liquidates open positions)*
   - `[Tier 4]` **`FLATTEN_ALL`** *(Explicitly marked `Disabled in Release 1` per `SYSTEM_ARCHITECTURE.md` §6)*
4. **Verification:** Owner enters `reason`, clicks Confirm -> `P3` writes `OPERATOR_COMMAND` (`AUDIT`) to `control.db`, `P2` validates and updates Risk lockout state (`<= 2s`), and UI displays itemized outcome.

---

## Journey 5: Validating & Promoting a Strategy (`Research -> Paper -> Live`)
1. **Trigger:** Owner finishes Walk-Forward & Purged CPCV backtesting on MacBook Air M4 for `VolBreakout_Daily_v2.0`.
2. **Action (Module F — Strategy Laboratory):**
   - Inspects validation scorecard: `WFE = 0.64 (>= 0.50)`, `DSR = 0.97 (>= 0.95)`, `PBO = 0.14 (<= 0.25)`, `Holdout Net Expectancy > 0` after 2026 CNC costs (`29.33 bps` + slippage).
   - Promotes `RESEARCH -> PAPER` (`SET_MODE_PAPER`). (`LIVE` promotion stays disabled in UI per `ADR-0003` — `SET_MODE_LIVE` is never callable from the frontend.)
3. **Later Gate:** After 4+ weeks of clean Paper reconciliation in Module F & D, the owner inspects the read-only readiness checklist in Module K and activates `LIVE` via the explicit offline host/CLI procedure (`ADR-0003`).

---

## Journey 6: Surviving WebSocket / Groww API Disconnection
1. **Trigger:** Home ISP briefly drops packets for `28 seconds` during live paper/shadow session.
2. **UI Behavior:**
   - Within `15 seconds` of missing ticks: Top Bar flips `Market Feed` to amber `STALE (18s ago)`, `UI Stream` flips to `POLLING FALLBACK`, and all Module E charts overlay a non-intrusive `"STALE MARKET DATA — NEW ENTRIES SUSPENDED"` banner (charts **freeze** at last real timestamp—never fake-tick!).
   - Trading Core autonomously reconnects `GrowwFeed`, backfills missed 1m candles via `/v1/historical/candles`, reconciles `/order/list` & `/positions`, and clears `STALE` only after `10s` of verified ticks.
3. **Outcome:** UI reconnects via `/ws/stream?after_event_id=<last_ulid>`, verifies `stream_seq` continuity (backfilling gaps if needed), deduplicates by `event_id` (ULID), orders events by `(occurred_at, source, sequence)`, and displays a concise recovery notice in Module C & I.

---

## Journey 7: Post-Close Financial & Tax Reconciliation (`15:45 – 16:30 IST`)
1. **Trigger:** NSE normal session closes (`15:30 IST`); Reconciliation & Analytics complete EOD run (`15:45 IST`).
2. **Action (Module D + Module J):**
   - Owner reviews **Daily Net P&L Waterfall** (`Gross ₹4,820 − Brokerage ₹160 − STT ₹285 − Exchange/SEBI/Stamp/GST ₹74 − Realized Slippage ₹190 = Net ₹4,111`).
   - Checks **Broker Reconciliation Status**: `MATCHED (0 diffs vs Groww /positions & /holdings)`.
   - Verifies automated SQLite `VACUUM INTO` backup status in Module I (`Backup OK, integrity_check=ok`).
   - Exports monthly/quarterly trade ledger tagged cleanly by Indian tax classification (`MIS Speculative` vs `F&O Non-Speculative` vs `CNC Capital Gains`).
