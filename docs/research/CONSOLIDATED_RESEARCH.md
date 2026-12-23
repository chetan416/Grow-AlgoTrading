# Consolidated Research Foundation

> **Milestone:** M0 — Research Discovery and Consolidation
> **Prepared:** 2026-12-10 · **Status:** Draft for owner review
> **Purpose:** The project's central technical reference. Every important conclusion traces to a Gemini source document (G01–G15, see [RESEARCH_INVENTORY.md](./RESEARCH_INVENTORY.md)) and carries an evidence classification.
> **Rule:** Where this document and a Gemini file disagree, this document records the disagreement and its resolution (§11). Gemini files are never edited.

---

## 1. Method and Evidence Classification

### 1.1 What was done in M0

1. Read all 15 Gemini research files and 3 prompts in full.
2. Spot-checked the claims with the most effect on the design against primary sources on 2026-12-10:
   - Groww Trade API docs: `groww.in/trade-api/docs/curl`, `/curl/backtesting`, `/curl/historical-data`, `/curl/annexures`, `/python-sdk`, `/python-sdk/changelog`.
   - NSE circular `NSE/INSP/77559` (exchange PDF) and press coverage of it.
   - Budget 2026 STT changes (multiple broker bulletins and financial press).
3. Recomputed every arithmetic table in G10 and G12.
4. Inspected the actual MacBook Air with read-only commands (§8).
5. Checked internal consistency across G01–G15 and against `CLAUDE.md`.

**Not done in M0 (deliberately):** a full line-by-line verification of every SEBI/NSE/BSE circular number in G03, the NSE/BSE fee schedules in G12, or any authenticated Groww API call. These are assigned to later milestones in the traceability matrix.

### 1.2 Classification labels

| Tag | Meaning in this project |
| :--- | :--- |
| **[VF]** VERIFIED FACT | Confirmed by Claude on 2026-12-10 against an official/primary source or by direct measurement on our Mac. |
| **[RB]** RESEARCH-BACKED CONCLUSION | Supported by credible literature or several consistent secondary sources; not checked against the primary source. |
| **[ER]** ENGINEERING RECOMMENDATION | A design choice. Defensible, but a choice, not a fact. |
| **[EST]** ESTIMATE | A number that must be measured or re-derived before it is relied on. |
| **[UA]** UNVERIFIED ASSUMPTION | Stated by Gemini without adequate support; do not build on it without checking. |
| **[RBC]** REQUIRES BROKER CONFIRMATION | Only Groww can answer authoritatively; needs a written reply. |
| **[RCR]** REGULATORY CLARIFICATION REQUIRED | Needs the primary regulatory text, Groww compliance, or a Chartered Accountant. |

---

## 2. Groww API Capabilities

| # | Capability | Finding | Class | Source |
| :-- | :--- | :--- | :---: | :--- |
| A1 | Rate limits | Orders (create/modify/cancel) **10/s, 250/min**; Live data **10/s, 300/min**; Non-trading **20/s, 500/min**; Auth **5/s, 30/min**, token endpoint **150/24h**. Limits are shared within each category. | [VF] | G02 §2; Groww docs intro |
| A2 | Token lifecycle | Access token **expires daily at 06:00** (IST). | [VF] | G02 §2.1; Groww docs |
| A3 | Auth flows | Three flows documented: dashboard token, API key + secret with checksum ("requires daily approval"), API key + TOTP. **Groww's own pages conflict** on TOTP: curl page says "requires daily approval", Python SDK page says "No Expiry". | [VF] conflict / [RBC] | G02 §2.1; C-14 |
| A4 | Live feed | NATS over WebSocket (`GrowwFeed`), **up to 1,000 subscriptions at a time**; market data + order updates + F&O position updates. | [VF] (cap) / [RB] (protocol details) | G02 §2.3 |
| A5 | Feed cadence / depth levels | Tick-by-tick vs throttled snapshots, and 5 vs 20 depth levels, are **not documented**. | [RBC] | G02 §2.3, §2.5; G14 Q9 |
| A6 | Historical candles (new endpoint) | `GET /v1/historical/candles`. Intervals 1m…1month. Max span per request: 1–5 min **30 days**, 10–30 min **90 days**, 1h–1month **180 days**. "Data of Equities, Indices and FNO instruments are available from 2020." **No 3-month limit is stated on this endpoint.** CASH and FNO only. | [VF] | Groww `/curl/backtesting`; C-01 |
| A7 | Historical candles (deprecated endpoint) | `/v1/historical/candle/range` — intraday limited to **last 3 months**; marked "will NOT work in the future". | [VF] | Groww `/curl/historical-data` |
| A8 | Actual intraday history depth on new endpoint | Unknown whether 1m data really reaches back to 2020. **Must be measured** with a paid subscription. | [EST] → measure in M4 | C-01 |
| A9 | Corporate-action adjustment, expired F&O, delisted symbols | Not documented. | [RBC] | G14 Q7–Q8 |
| A10 | Order types | Exchanges NSE/BSE; segments CASH/FNO; products CNC/MIS/NRML; LIMIT/MARKET/SL/SL_M; DAY/IOC. Smart orders GTT and OCO. No bracket/cover orders via API. | [RB] (G02, consistent with docs annexures) | G02 §2.6 |
| A11 | MCX / commodities | **Groww docs contradict themselves**: curl intro and annexures say MCX is not available; Python SDK intro says "NSE, BSE, and MCX". Treat as **not supported**; out of scope anyway. | [VF] conflict | C-02 |
| A12 | `order_reference_id` | **8–20 character alphanumeric** user reference; error **GA007 "Duplicate order reference id"** exists, implying server-side duplicate rejection. Exact dedup window not documented. | [VF] (constraint) / [RBC] (window) | Groww Python SDK; C-07 |
| A13 | Pricing | ₹499/month + GST for live + historical data (₹588.82 incl. 18% GST). Stated on Groww marketing pages, **not on the API docs pages**. | [RB] | G02 §2.8 |
| A14 | Static IP | Mandatory static IP whitelisting for order APIs; change limited to once per 7 days. **Not stated on the Groww doc pages read**; derives from exchange implementation standards. | [RB] / [RBC] | G02 §2.8; G03; C-15 **Update 2026-12-11:** Groww's in-app notice (seen by owner on the API-keys page) confirms a static IP is mandatory for **order placement**, with a primary + optional secondary IP whitelisted at groww.in/trade-api/api-keys. Read-only APIs and paper trading are not affected. |
| A15 | Sandbox / paper environment | None documented. | [VF] (absence) / [RBC] | G14 Q11 |
| A16 | SDK version | Changelog's newest entry is **v1.5.0 (3 Dec 2025, "Smart order doc enhancements")**. Changelog may be stale; PyPI must be checked in M3. | [VF] as of page / [EST] currency | G02 header |
| A17 | Latency | No SLA. Estimated 40–250 ms from a Mumbai VPS, 80–400 ms from home. | [EST] → measure in M3 | G02 §2.8; G04 §4 |

**Design consequence:** the broker adapter must (a) enforce category-specific client-side token buckets below A1, (b) treat the access token as expiring at 06:00 IST, (c) generate compliant 8–20 char alphanumeric reference IDs, (d) never assume undocumented behaviour (A5, A9, A12 window).

---

## 3. Regulatory Requirements

| # | Requirement | Finding | Class | Source |
| :-- | :--- | :--- | :---: | :--- |
| R1 | Framework | SEBI retail algo framework (Feb 2025 circular, cited as `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013`) fully enforced from **1 Apr 2026** after glide-path extensions. | [RB] | G03 §1 |
| R2 | Tech-savvy restriction | **`NSE/INSP/77559` (20 Nov 2026, Circular 58/2026)** restricts static-IP API access to "tech-savvy" retail investors who build their own algos; brokers must take an undertaking confirming eligibility and **waiving recourse to the exchange grievance mechanism for losses from own algo logic**; effective immediately. | [VF] | G03 §3.2; NSE PDF |
| R3 | BSE parallel notice | BSE reported to have issued a parallel notice (cited as `20261123-13`). Number not independently verified. | [RB] | G03 |
| R4 | OPS threshold | Self-developed algos ≤ 10 orders/second per exchange/segment run without strategy registration; above that, registration and a unique Algo ID. | [RB] / [RCR] | G03 §2, §3.1 |
| R5 | Algo ID tagging | Generic Algo ID (cited as `99999`) applied by broker for ≤ 10 OPS. | [RBC] | G03; G14 Q3 |
| R6 | Static IP | Mandatory; primary + optional secondary; family sharing only with formal request; change limit once per week. | [RB] / [RBC] | G03 §2 |
| R7 | Auth | OAuth + 2FA and daily logout. Whether Groww's TOTP flow satisfies this is unconfirmed. | [RCR] / [RBC] | G03; G14 Q2 |
| R8 | Hosting | Self-developed algo may run on own machine or own VPS (client side). Vendors must use broker-hosted infra. | [RB] | G03 §2 |
| R9 | No signal distribution | Sharing signals, copy-trading or offering the system to others triggers RA/IA/vendor rules. **This system is strictly single-user, own capital.** | [RB] | G03 §2 |
| R10 | Audit trail | Broker keeps 5 years; we keep a parallel append-only local log (Git SHA, input hash, signal, risk decision, IDs, latency). | [RB] (broker) / [ER] (ours) | G03 §3.4 |
| R11 | OTR | NSE order-to-trade ratio surveillance and penalties above thresholds. Exact slabs **not verified**. Irrelevant at our design volume if we self-cap OTR. | [UA] (slabs) / [ER] (self-cap) | G03 §3.3 |
| R12 | Market-wide circuit breakers | 10% / 15% / 20% index thresholds. | [RB] | G09 Scenario B |

**Design consequence:** compliance is a gate, not a feature. LIVE mode must refuse to start unless a compliance record (undertaking completed, static IP registered, Groww written answers archived) exists in configuration (M13).

---

## 4. HFT Feasibility Boundaries

| Finding | Class | Source |
| :--- | :--- | :--- |
| Institutional HFT (colocation, TBT L3, kernel bypass, FPGA) operates in microseconds; Groww retail API operates in tens to hundreds of milliseconds — 3–4 orders of magnitude slower. | [RB] (magnitudes) / [EST] (exact numbers) | G04 §1–2 |
| HFT, market making, latency arbitrage and order-book-imbalance alpha are **not viable** for this project. | [RB] | G04 §3; G05 #10 |
| **Design rule:** no strategy whose edge depends on price stability within < 5 seconds; model ≥ 1–2 ticks of adverse slippage on aggressive orders. | [ER] | G04 §4 |
| Python execution time (~ms) is negligible against network/broker latency; do not optimise for microseconds. | [RB] | G04 §3 |
| Order-book depth may be used only as an **execution guard** (reject wide/thin books), never as alpha. | [ER] | G05 §3.2; G06 #10 |

"Low latency" in this project therefore means **reliable, predictable, measured** latency at the 100 ms scale, not speed.

---

## 5. Strategy Research Findings

| Tier | Strategies | Reason | Class |
| :--- | :--- | :--- | :---: |
| **1A** | Trend following / cross-sectional momentum (daily-weekly, CNC); Volatility breakout; Volume breakout; Daily long-only mean reversion | Latency-immune, low turnover, testable on daily data | [RB] |
| **1B** | Opening range breakout (MIS, liquid stocks) | Low order count; needs multi-year intraday data | [RB] |
| **2** | Intraday momentum; VWAP pullback; Pairs (MIS or stock futures) | Capital, data or legging constraints | [RB] |
| **3 (reject)** | Multi-factor stat-arb; Order-book imbalance scalping | No overnight cash shorting, rate limits, costs, latency | [RB] |

Key points:
- The academic evidence cited in G06 is real and correctly attributed, but it is **mostly US-market evidence**. Whether each effect exists on NSE after 2026 costs is the hypothesis our backtests must test. **[UA]** until tested.
- **Survivorship-free, corporate-action-adjusted daily data is non-negotiable** for long-only mean reversion and cross-sectional momentum (G06 #5, #8; G10 §3.1). Groww's instrument master contains only currently listed instruments. **[RB]**
- Recommended first strategy for M7: **Tier 1A daily trend following or volatility breakout**, because it needs only daily data, has the lowest cost sensitivity and the fewest orders. **[ER]** (owner decision).
- Every strategy specification must contain the 15 dimensions in G06 and ≤ 3–4 free parameters (G10 §3.1). **[ER]**

---

## 6. Backtesting Requirements

| Requirement | Detail | Class | Source |
| :--- | :--- | :---: | :--- |
| Two-stage simulation | Stage A vectorised screen (fast rejection); Stage B event-driven simulator that **shares feature, strategy and risk code with the live engine**. | [ER] | G10 §1 |
| Causality | Signal at bar *t* close executes no earlier than *t+1* open (or *t* + modelled latency). Automated "future mutation" tests prove invariance. | [RB] | G10 §3.1 |
| Data partition | ~50% discovery / ~30% walk-forward / ~20% locked holdout, touched once. | [ER] | G10 §2 |
| Cross-validation | Purged and embargoed k-fold; CPCV for a distribution of OOS Sharpe. | [RB] (López de Prado 2018) | G10 §2 |
| Multiple testing | Record trial count N. Deflated Sharpe Ratio, PBO, Harvey-Liu-Zhu t > 3. | [RB] | G10 §3.2 |
| Gate thresholds | WFE ≥ 0.50, DSR ≥ 0.95, PBO ≤ 0.25 | [ER] — conventions, not literature mandates | G10; G11 |
| DSR formula | Use **raw kurtosis** (normal = 3) in the (γ₄ − 1)/4 term, and per-period (non-annualised) Sharpe with T observations. G10's "excess kurtosis" wording is a defect. | [VF] (Bailey & López de Prado 2014) | C-08 |
| Costs | Exact per-leg Indian cost stack (§10) + half-spread + ticks of slippage + square-root impact; 1.5× cost stress test. | [RB]/[ER] | G10 §3.3; G12 |
| Fills | Limit fill only on strict trade-through; participation ≤ 1% of bar volume; partial fills modelled. | [ER] | G10 §3.3 |
| Regimes | Report metrics across ≥ 4 regimes (Nifty vs 200-DMA × India VIX level). | [ER] | G10 §3.3 |
| Metrics | Net return, CAGR, Sharpe, Sortino, MDD + duration, Calmar, PF, win rate **with** payoff ratio, expectancy, turnover, exposure, risk of ruin (block bootstrap). | [RB] — formulas verified | G10 §4 |
| Win-rate fallacy | High win rate is meaningless without payoff ratio and costs (worked examples verified: 90% win → −₹200/trade, PF 0.82; 35% win → +₹470/trade, PF 1.72). | [VF] (arithmetic) | G10 §5 |

---

## 7. Risk Management Principles

All items are **[ER]** unless stated; numeric limits are defaults for the owner to confirm in M9.

1. **Strategy proposes, risk engine authorises.** The execution module accepts only an approval object bound to the exact order intent and an expiry (G08 Engine 7; C-09).
2. **Fail closed.** Missing data, stale feed (> 15 s in market hours), unknown order state, reconciliation mismatch (2 consecutive polls), token failure → block new entries (`REDUCE_ONLY`) (G09 #9–12).
3. **Never blind-retry an order.** Timeout or 5xx → `UNKNOWN_PENDING_RECON`; resolve via order list/detail lookup by reference ID before any further action (G08 Engine 9; G09 Scenario C). **[RB]** — standard OMS practice.
4. **Persist intent before sending.** Write the order intent with its reference ID to SQLite (UNIQUE constraint) before the HTTP call.
5. **Every position has a protective stop** matched to *reconciled filled quantity*; if stop placement fails, flatten (G09 #5, #11).
6. Default limits (G09): ≥ 20% cash buffer; ≤ 10% per stock; ≤ 25% per sector; daily loss −1.5% to −2.0%; drawdown throttle −8%, halt −12% to −15%; ≤ 6–8 intraday / 10–12 CNC positions; ≤ 5 orders/s, ≤ 150/min, ≤ 50/day/strategy; 15 s same-symbol cooldown.
7. **Kill switch** from three independent triggers (risk breach, operator command, dead-man heartbeat) (G09 #13).
8. **Never auto-flatten manually held demat holdings**; isolate system-owned positions by tag (G09 #12).
9. Prefer SL-limit with a volatility buffer over SL-M; escalate if the stop is gapped through (G09 Scenario D).
10. **LIVE is never the default mode** and requires explicit configuration, compliance record and operator activation (CLAUDE.md §9).

---

## 8. Hardware Limitations (measured 2026-12-10)

### 8.1 Verified machine profile

| Item | Measured value | Class |
| :--- | :--- | :---: |
| Model | MacBook Air, Mac16,13, Apple M4 | [VF] |
| CPU | 10 cores: 4 performance + 6 efficiency; `arm64` native shell; Rosetta not active | [VF] |
| Memory | 16 GB unified | [VF] |
| macOS | 27.2 (build 26B123); **27.2.1 pending, requires restart, 3.2 GB download** | [VF] |
| Disk (Data volume) | 228 GiB total, **182 GiB used, 2.3 GiB free (99% full)** | [VF] |
| Swap | **8.48 GB used of 9.22 GB**; ~1.4 M swap-ins; 40% "free" by `memory_pressure` | [VF] |
| Largest RAM users | Google Chrome ~4.7 GB, VS Code ~1.3 GB, Codex ~0.75 GB, Brave ~0.73 GB, Notion, Antigravity, Claude | [VF] |
| Largest disk users | Docker Desktop VM data ~20 GB, `~/Library/Caches` ~15 GB, Homebrew ~15 GB, Ollama models ~13 GB, npm cache ~5 GB, `~/.gemini` ~3.8 GB | [VF] |
| Background services | Homebrew **Redis** running (127.0.0.1:6379); **Ollama** server running; Docker helper loaded | [VF] |
| Python | `python3` → python.org **3.12.1 universal2** (contains x86_64 slice; a `python3.12-intel64` launcher exists). Homebrew 3.13.11 and 3.9; system 3.9.6; conda present | [VF] |
| Python's SQLite | **3.43.1** (CLI `sqlite3` is 3.54.0) | [VF] |
| uv | 0.13.10, aarch64 | [VF] |
| Git | 2.54.0 (project folder is not a repo) | [VF] |
| Power | On battery 36% at inspection. **Low Power Mode enabled on both AC and battery.** System sleep disabled on AC (`sleep 0`), enabled on battery. | [VF] |
| Updates | `AutomaticallyInstallMacOSUpdates = 1` | [VF] |
| Security | FileVault **on**; application firewall **on** | [VF] |
| Network | Wi-Fi (en0) behind a home router (192.168.1.0/24 NAT); no global IPv6 observed. Public IP type (static/dynamic/CGNAT) **unknown**. | [VF] / unknown |
| Clock | Offset vs time.apple.com ≈ +2 ms | [VF] |

### 8.2 Implications

- **Disk is the M1 blocker.** A Python scientific environment needs roughly 1–2 GB; a data lake 2–8 GB (G07 estimate); SQLite returns `SQLITE_FULL` and macOS cannot grow swap on a full disk — both lead to crashes. **Target ≥ 40 GB free before M1.** Candidate space (owner's decision): Docker Desktop VM (unused by this project), Ollama models (CLAUDE.md discourages large local LLMs), caches, npm cache.
- **Memory headroom is much smaller than G15 assumed.** G15 budgets ~4.5 GB of safety headroom; the machine is already deep into swap with the current app mix. DuckDB's default cap must be **2 GB**, rising to 4 GB only in a deliberate "research session" with browsers closed. The engine needs a memory-pressure monitor.
- **Thermal:** fanless; sustained all-core loads throttle **[EST 15–25%, G15]** — measure in M1. Live/paper load is light; batch backtests use ≤ 4 workers.
- **Operational hazards:** automatic macOS update restarts, battery sleep, lid-close sleep, Wi-Fi drops and unknown public IP type make this laptop **unsuitable as an unattended live-money host** (consistent with G07/G15).

---

## 9. Technology Stack Decisions (proposed for owner approval)

| Layer | Proposal | Class | Notes / resolution |
| :--- | :--- | :---: | :--- |
| Runtime | **uv-managed CPython 3.12.x (latest patch, arm64-only build)**, project-local `.venv` | [ER] | Avoid the universal2 python.org 3.12.1 (Rosetta risk, 3 years of patches missing). 3.13 is an alternative once all wheels are confirmed. |
| Env / deps | `uv` with `uv.lock` | [ER] | Matches CLAUDE.md. |
| Numerics | **NumPy** for kernels; **pandas** permitted (CLAUDE.md baseline, statsmodels interop) | [ER] | C-04 |
| Historical storage | **Parquet + DuckDB** (lazy, out-of-core) for bars; optionally **Polars** for research scans | [ER] | C-04 — owner decision |
| Operational DB | **SQLite WAL**, one writer per database file, `synchronous=FULL` for order/risk tables | [ER] | Postgres only if a real need appears (CLAUDE.md). |
| HTTP | **HTTPX** (async), wrapped behind our broker adapter; official `growwapi` SDK evaluated in M3 for feed/auth | [ER] | Decide SDK-vs-raw-HTTP after reading SDK source in M3. |
| Concurrency | **asyncio** in each process; `ProcessPoolExecutor` only for offline backtests with BLAS threads pinned to 1 | [ER]/[VF] (`spawn` default on macOS) | `uvloop` optional, add only if measured benefit (C-17). |
| Validation | `pydantic` v2 for all external payloads and config | [ER] | |
| Secrets | macOS Keychain via `keyring`; nothing in Git; redacted logging | [ER] | |
| Monitoring | **Streamlit**, read-only on SQLite (CLAUDE.md); Telegram/push alerts as a later add-on | [ER] | |
| Quality | pytest (+ pytest-asyncio, hypothesis), Ruff, mypy (strict on core packages) | [ER] | |
| Logging | Structured JSON logs (`structlog` or stdlib `logging` + JSON formatter) | [ER] | |
| Process supervision | `launchd` LaunchAgents (user scope, Keychain access) | [VF] behaviour / [ER] choice | |
| Explicitly not used | Docker Desktop (locally), Redis, Kafka, Kubernetes, Postgres server, local LLMs, microservices | [ER] | Per CLAUDE.md and G07/G15. |

---

## 10. Financial Assumptions

### 10.1 Cost rates (from G12; re-verify in M8 against Groww pricing page and NSE schedule)

| Component | CNC | MIS | Futures | Options (premium) | Class |
| :--- | :--- | :--- | :--- | :--- | :---: |
| Brokerage | min(₹20, 0.1%), min ₹5 / order | same | ₹20 / order | ₹20 / order | [RB] |
| STT | 0.1% buy + 0.1% sell | 0.025% sell | **0.05% sell** | **0.15% sell** | [VF] F&O rates from 1 Apr 2026; [RB] cash |
| Exchange + IPFT (NSE) | 0.00307% | 0.00307% | 0.00183% | 0.03553% | [RB] |
| SEBI fee | 0.0001% | 0.0001% | 0.0001% | 0.0001% | [RB] |
| Stamp (buy) | 0.015% | 0.003% | 0.002% | 0.003% | [RB] |
| GST | 18% on brokerage + exchange + SEBI (+ DP) | | | | [RB] |
| DP (sell) | ₹20 + GST per scrip per day | — | — | — | [RB] / [RBC] |

### 10.2 Recomputed round-trip explicit costs (NSE)

All six G12 rows were recomputed and match: CNC ₹1L **29.33 bps**; CNC ₹25k **50.67 bps**; MIS ₹1L **8.27 bps**; MIS ₹25k **22.43 bps**; Futures ₹18L **5.92 bps**; Options ₹15k premium **54.54 bps**. **[VF] arithmetic, given the rates.**

### 10.3 Economic conclusions

- Flat ₹20 brokerage makes small tickets uneconomic: minimum order notional **≥ ₹50k** is a sensible default. [RB]
- Fixed costs of roughly ₹22k–₹37k/year mean small capital bases carry a large fixed drag (₹2L → ~18%/yr). [EST]
- Required capital is an **owner decision**; the research does not justify any return expectation.
- **Profit hierarchy:** gross → net of explicit and implicit costs → minus fixed infra → minus tax. Strategies are judged on net, post-cost metrics only. [RB]
- **Tax:** intraday equity = speculative business income; F&O = non-speculative business income; delivery = capital gains (STCG 20%, LTCG 12.5% above ₹1.25L); STT not deductible for capital gains. G12 cites Income Tax Act 1961 sections; the **Income-tax Act 2025 is understood to apply from 1 Apr 2026**, so section numbers likely changed. **[RCR] — confirm with a Chartered Accountant.**

---

## 11. Contradictions and Resolutions

| ID | Topic | Position A | Position B | Evidence | Recommended resolution | Residual uncertainty |
| :-- | :--- | :--- | :--- | :--- | :--- | :--- |
| **C-01** | Intraday history depth | G01, G02, G05, G13: Groww intraday is **last 3 months only**; external vendor mandatory | Groww docs: 3-month limit is on the **deprecated** endpoint; new endpoint "available from 2020" | Groww `/curl/backtesting` and `/curl/historical-data` pages | **Measure in M4**: request 1m/5m candles for 2021–2024 on a few liquid symbols. If multi-year intraday exists, ORB/intraday R&D may use Groww data (still survivorship-limited). Keep an external vendor as contingency. | Whether the "from 2020" statement holds for 1m data; whether expired/delisted instruments are included. |
| **C-02** | MCX support | G02: not supported | Groww SDK intro: "NSE, BSE, and MCX" | Groww curl intro and annexures say MCX not available | Treat as **not supported**; commodities out of scope. | Low impact. |
| **C-03** | Process model | G07/G08/G15: **single-process** asyncio core | CLAUDE.md: **three processes** (market data, trading engine, monitoring) | Both are viable at our scale | **Adopt three processes**, with SQLite WAL as the boundary (see MAC_INFRASTRUCTURE.md §3). Gains: dashboard crash isolation (CLAUDE.md requirement), independent restart of the feed. Cost: ~100 ms–1 s hand-off latency, irrelevant at ≥ 15-minute horizons. Engine treats a stale market-data heartbeat as "fail closed". | Feed-to-engine hand-off design to be validated in M4/M10. |
| **C-04** | Dataframe library | G07/G15: **Polars** primary, pandas secondary | CLAUDE.md: **NumPy + Pandas** | Both work on arm64; Polars is generally faster/leaner for large scans **[RB]**, pandas has wider library interop | Core numerical code on **NumPy arrays** (library-neutral); pandas allowed; **Polars/DuckDB for the historical data lake**. Owner to confirm. | Owner preference / learning goals. |
| **C-05** | Roadmap | G11: Phase 0–5 | CLAUDE.md: M0–M15 | — | Use **M0–M15** as the plan; G11 gates are mapped into the traceability matrix. | None. |
| **C-06** | CNC round-trip cost | G06: ~22–25 bps / ~24 bps | G12: 29.33 bps; G01: 34–42 bps all-in | Definitions differ: G06 omits brokerage; G12 = explicit incl. brokerage + DP at ₹1L; G01 adds spread/slippage | Not a real contradiction. **Cost engine computes per trade**; no hard-coded bps constants. | None. |
| **C-07** | Reference ID format | G08: `"{strat}-{symbol}-{bar_epoch}-{seq}"` | Groww: 8–20 **alphanumeric** chars | Typical G08 IDs exceed 20 chars and contain hyphens | Derive a deterministic hash of the intent key, encoded as **base32/alphanumeric, ≤ 20 chars**; store the full intent key locally. | Whether hyphens are accepted (Groww example contains them — doc inconsistency). Use strictly alphanumeric. |
| **C-08** | DSR formula | G10 labels γ₄ "excess kurtosis" | Bailey & López de Prado (2014) use raw kurtosis in (γ₄ − 1)/4 | Published formula | Use **raw kurtosis**; test against a reference implementation in M8. | None. |
| **C-09** | Risk approval token | G08/G09: HMAC-signed token, 2 s TTL | Simpler: typed approval object bound to intent hash + expiry, persisted | In one process, HMAC defends against little; persistence and binding are what matter | Implement an **intent-bound approval with expiry, persisted in SQLite**; add HMAC only if risk and execution ever separate into different processes. | None. |
| **C-10** | Tax law references | G12: Income Tax Act 1961 sections | Income-tax Act 2025 in force from 1 Apr 2026 (Claude's understanding) | Not verified against the Act text in M0 | Keep tax rules out of code until a CA confirms; analytics module tags trades by category only. | **[RCR]** |
| **C-11** | SQLite version | G15: "SQLite 3.54.0 verified" | Python's `sqlite3` links **3.43.1** | Local measurement | Base requirements on 3.43 features (WAL, `VACUUM INTO`, `UPSERT`, `RETURNING` are all available). Re-check with the uv-managed Python in M1. | **Resolved in M1:** uv-managed CPython 3.12.16 links SQLite 3.54.1. |
| **C-12** | Memory budget | G15: ~4.5 GB headroom; DuckDB 4 GB cap | Observed: 8.5 GB swap in use | Local measurement | DuckDB default **2 GB**; research sessions with browsers closed; memory-pressure monitor. | Owner's working habits. |
| **C-13** | Disk capacity | G07/G15 assume space for 2–8 GB lake + env | Observed: **2.3 GiB free** | Local measurement | **Free ≥ 40 GB before M1** (owner action). | — |
| **C-14** | TOTP flow | G02: unattended TOTP "Supported" | Groww curl: TOTP "requires daily approval"; Groww SDK page: "No Expiry" | Groww's own pages conflict | Design auth so a **human approval step is possible every morning**; treat unattended TOTP as a convenience that may be withdrawn. Ask Groww. **Update 2026-12-10 (M3):** the current curl docs say both API-key flows (secret and TOTP) "Requires daily approval"; "No Expiry" no longer appears on the pages read. ADR-0007 implements manual-token and daily-approval flows only. | **[RBC]** |
| **C-15** | Static IP rules | G02/G03: once-per-7-days change limit, on Groww dashboard | Not stated on Groww API doc pages read | Likely exchange standards | Plan as if true; ask Groww. | **[RBC]** **Update 2026-12-11:** requirement for orders confirmed by Groww's own notice; change-frequency limit still unconfirmed. |
| **C-16** | Where paper trading runs | G15: local Mac for paper/shadow | G07: hybrid, VPS for production | Paper trading sends no orders; static IP may not be required for data-only APIs | Run paper locally if data APIs work without a whitelisted IP; otherwise decide VPS earlier. | **[RBC]** **Update 2026-12-11 [VF]:** owner's read-only check (profile, funds, positions, holdings, orders) succeeded from the home connection, which has no whitelisted static IP, on the free tier. Read APIs therefore do not need a static IP; paper trading can run locally. |
| **C-17** | uvloop | G04/G07: "essential" | Network/broker latency dominates; SDK may run its own threads | — | Optional; add only after measurement. | None. |

| **C-18** | Data source during prototype (added 2026-12-10 after owner decision) | G02/G11 assume the paid Groww plan (₹499 + GST) for live and historical data from Phase 0 | Owner: stay on **free tier** until the prototype proves itself | G02 §2.8 and Groww's API blog: free tier excludes live quotes, LTP, OHLC, Greeks, historical candles **[RB]** | First strategy uses **daily bars** from free official sources (NSE end-of-day bhavcopy + corporate-action data). Broker adapter design stays the same; Groww data adapters are built but only switched on after subscription. Intraday paper trading waits for the paid plan. | Whether NSE's terms permit automated archive downloads (check in M4/M5); exact free-tier API list ([RBC]). **Update 2026-12-11 [VF]:** free tier allows account read APIs (verified by owner). Market-data endpoints on the free tier still unverified. **Update 2026-12-11 [VF]:** NSE's website terms of use prohibit "any systematic or automated data collection activities (including scraping, data mining, data extraction and data harvesting)", and NSE's data portal terms forbid it without express written consent (nseindia.com/static/nse-terms-of-use). **Automated bhavcopy download is therefore not allowed.** Compliant options: (a) the owner downloads files manually in a browser and the engine ingests them from a local folder; (b) licensed data (Groww paid plan or an NSE data subscription). Decision pending (M4). |

---

## 12. Additional Risks Not in G13

| ID | Risk | Likelihood | Severity | Mitigation |
| :-- | :--- | :---: | :---: | :--- |
| R-13 | Local disk exhaustion → SQLite write failure, swap failure, crash | **High (now)** | Critical | Free space before M1; disk-space check at startup; refuse to trade below threshold. |
| R-14 | Memory pressure / swap thrash on 16 GB with current app mix | High | High | Memory budget; DuckDB caps; monitor `memory_pressure` and swap. |
| R-15 | macOS automatic update restart during market hours | Medium | High | Disable automatic install of macOS updates; update on weekends. |
| R-16 | Rosetta/x86 interpreter used accidentally (universal2 python.org build) | Low | Medium | uv-managed arm64 Python; assert `platform.machine() == "arm64"` at startup. |
| R-17 | Groww documentation inconsistencies (C-02, C-07, C-14) lead to wrong assumptions | Medium | High | Treat docs as hypotheses; contract tests against real responses in M3; archive written Groww answers. |
| R-18 | Background services (Redis, Ollama, Docker helper) consume RAM/CPU during trading | Medium | Low | Stop them during sessions or uninstall (owner decision). |
| R-19 | Indian applicability of US-derived strategy evidence | High | High | Every strategy is a hypothesis; validation gates in M8. |

---

## 13. Outstanding Research Questions

### 13.1 For Groww (written confirmation) — G14 Q1–Q16, plus:

- **Q17.** On `/v1/historical/candles`, how far back are 1-minute and 5-minute candles available in practice for CASH equities? Are delisted/suspended symbols queryable? (C-01)
- **Q18.** Which TOTP behaviour is correct: "requires daily approval" or "No Expiry"? Does it satisfy SEBI OAuth + 2FA? (C-14)
- **Q19.** Is a whitelisted static IP required for **data-only** APIs (live data, historical candles, portfolio reads), or only for order APIs? (C-16)
- **Q20.** Exact format rules for `order_reference_id` (hyphens allowed?) and the scope/window of GA007 duplicate detection. (C-07; refines Q16)
- **Q21.** Is MCX available via the API? (C-02 — low priority)
- **Q20 update (M3):** the order-create docs state "8 to 20 length alphanumeric string with atmost two hypens (-)"; our references use no hyphens. The GA007 duplicate window remains unknown.
- **Q22.** What timezone are naive timestamps in (`created_at`, `exchange_time`, token `expiry`)? We assume IST [UA]. (M3)
- **Q23.** Order status semantics: is `OPEN` (used in examples) a real status? Does `EXECUTED` ever mean partially executed? We map unrecognised or contradictory combinations to `UNKNOWN`. (M3)
- **Q24.** Token request `timestamp`: string (docs) or integer (SDK)? We send an integer, as the SDK does. (M3)
- **Q25.** Static IP: must the whitelisted IP be registered in the account holder's name, or is a cloud server's IP (or a VPN exit on one) acceptable? (M13)
- **Q26.** DDPI is not enabled on the owner's account (verified 2026-12-11). Can API sell orders for delivery holdings work without DDPI (eDIS/TPIN), or must DDPI be enabled? (M12/M14)

### 13.2 For the owner

- Intended trading capital range and maximum acceptable loss (drives sizing defaults and whether F&O is ever in scope).
- Segments in scope for the first live strategy (CNC only is recommended).
- Pandas vs Polars preference (C-04).
- Willingness to pay for a VPS and/or an external data vendor.
- Whether disk/memory clean-up (Docker VM, Ollama models, caches) is acceptable.
- Home ISP: static IP available? CGNAT? Wired Ethernet possible?

### 13.3 For a Chartered Accountant

- Tax classification and current section references under the Income-tax Act 2025 (C-10).

### 13.4 For later milestones (measurement, not questions)

- Real REST and feed latency from home network (M3).
- Feed cadence and depth levels observed (M4).
- Sustained thermal throttling profile (M1).
- Contract-note reconciliation of the cost model within ₹1 (M8).

---

## 14. Sources

**Original research (this repository):** G01–G15 in `research/gemini/`, P1–P3 in `prompts/`.

**Primary sources checked in M0 (2026-12-10):**
- Groww Trade API docs — https://groww.in/trade-api/docs/curl · https://groww.in/trade-api/docs/curl/backtesting · https://groww.in/trade-api/docs/curl/historical-data · https://groww.in/trade-api/docs/curl/annexures · https://groww.in/trade-api/docs/python-sdk · https://groww.in/trade-api/docs/python-sdk/changelog
- NSE circular NSE/INSP/77559 — https://nsearchives.nseindia.com/content/circulars/INSP77559.pdf
- Press coverage of NSE/BSE Nov 2026 static-IP restriction — https://www.medianama.com/2026/11/223-nse-bse-algorithmic-trading-tech-savvy-traders-static-ip-address/ · https://www.business-standard.com/markets/news/street-signs-nse-tightens-algo-access-sat-s-new-jurisdiction-and-more-126112200416_1.html
- Budget 2026 STT revision — https://zerodha.com/marketintel/bulletin/445377/revision-in-stt-securities-transaction-tax-from-1st-april-2026 · https://www.business-standard.com/markets/news/markets-fm-hikes-stt-on-fo-trades-surprise-move-126020100888_1.html · https://www.icicidirect.com/ilearn/futures-and-options/articles/stt-changes-in-budget-2026-what-f-o-traders-should-know
- Python `multiprocessing` start methods — https://docs.python.org/3/library/multiprocessing.html
- Bailey, D. H. & López de Prado, M. (2014). The Deflated Sharpe Ratio. *Journal of Portfolio Management* 40(5).

**Local measurements:** `sysctl`, `system_profiler`, `df`, `vm_stat`, `sysctl vm.swapusage`, `memory_pressure`, `pmset`, `ps`, `du`, `fdesetup`, `socketfilterfw`, `softwareupdate -l`, `uv python list`, `file` on the Python binary — all read-only, run 2026-12-10.
