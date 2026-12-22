# Research-to-Implementation Traceability Matrix

> **Milestone:** M0 · **Prepared:** 2026-12-10 · **Status:** Draft for owner review
> **How to use:** Each row links one research finding to the component that implements it, the milestone that delivers it, how it is validated, and when it counts as done. Update the **Status** column at the end of every milestone.
> **Sources:** G01–G15 = `research/gemini/` files (see [RESEARCH_INVENTORY.md](./RESEARCH_INVENTORY.md)); CR §n = [CONSOLIDATED_RESEARCH.md](./CONSOLIDATED_RESEARCH.md) section; C-nn = contradiction ID.
> **Status values:** `Not started` · `In progress` · `Done` · `Blocked` · `Superseded`

**Milestone key:** M1 Mac env · M2 architecture & scaffolding · M3 Groww integration · M4 market data · M5 historical storage · M6 features · M7 first strategy · M8 backtesting · M9 risk · M10 paper · M11 dashboard · M12 execution reliability · M13 regulatory readiness · M14 controlled live · M15 continuous evaluation

---

## 1. Environment and Infrastructure

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-01 | Disk is 99% full (2.3 GiB free) | CR §8; C-13 | Mac host | ≥ 40 GB free on Data volume before any install | M1 | `df -h /System/Volumes/Data` | ≥ 40 GB free recorded in M1 report | **Done** — 46 GiB free after owner-approved clean-up (2026-12-10) |
| T-01a | Free Groww tier has no market data | C-18 | Historical data / Market data | Free official daily data source (NSE bhavcopy + corporate actions) for research and paper trading; Groww data adapters gated behind subscription flag | M4 / M5 | Source review incl. NSE terms of use; sample load | Daily OHLCV for universe loaded from free source with documented provenance | Not started |
| T-02 | Native arm64 Python; avoid universal2 3.12.1 | G15 §2.1; CR §9 | Runtime | uv-managed CPython 3.12.x arm64 in project `.venv`; startup assertion `platform.machine()=="arm64"` | M1 | `file .venv/bin/python`; unit test for assertion | Binary is arm64-only; assertion test passes | **Done** (M1) — CPython 3.12.16 arm64-only; preflight test passes |
| T-03 | Reproducible dependencies | G07 §5; CLAUDE.md | Build | `pyproject.toml` + committed `uv.lock` | M1 | `uv sync --locked` on clean checkout | Succeeds with no resolution changes | **Done** (M1) — `uv sync --locked` passes |
| T-04 | Git with secret protection | CLAUDE.md §11 | Repo | `git init`; `.gitignore` covering `.env*`, `*.db`, `data/`, `logs/`, `secrets/`, keychain exports; pre-commit secret scan | M1 | Attempt to stage a dummy `.env` | Rejected / ignored | **Done** — `.gitignore` (M1); `.githooks/pre-commit` secret scan blocks staged `.env*`/keys/tokens, verified end-to-end (M2) |
| T-05 | NumPy uses Apple Accelerate; BLAS threads pinned in worker pools | G15 §2.3 | Runtime / backtest | Verify BLAS backend; set `VECLIB_MAXIMUM_THREADS=1` in pool initialiser | M1 / M8 | Print `numpy.show_config()`; pool test checks env | Accelerate reported; workers see thread var = 1 | **Partly done** — Accelerate confirmed (M1); worker env pinning used in benchmark, pool helper in M8 |
| T-06 | Memory headroom is small (8.5 GB swap in use) | CR §8; C-12 | Ops / storage | Documented memory budget; DuckDB `memory_limit` default 2 GB; memory-pressure + swap probe | M1 / M5 / M11 | Run reference backtest while sampling RSS & swap | Peak engine RSS ≤ 600 MB; research job ≤ configured cap; no swap growth > 1 GB during job | **In progress** — swap/disk preflight checks implemented (M1); budgets & DuckDB cap in M5/M11 |
| T-07 | Fanless thermal throttling | G15 §2.13 | Backtest runner | `max_workers ≤ 4`; batch chunking | M1 / M8 | 15-min sustained benchmark, record throughput over time | Throttle profile measured and documented in MAC_INFRASTRUCTURE.md | **In progress** — 60 s benchmark: no throttling seen; long run deferred to M8 |
| T-08 | Sleep / auto-update / lid-close hazards | G15 §2.11 | Ops | Runbook: AC power, `caffeinate -i -s` wrapper, auto-install updates off (owner), lid open | M1 / M10 | Overnight + full-session dry run | No sleep/restart events in `pmset -g log` during session | Not started |
| T-09 | No Docker Desktop, Redis, Kafka, K8s, local LLMs | G07; G15 §2.6–2.7; CLAUDE.md | Architecture | None of these in dependencies or runbooks | M2 | Review `pyproject.toml` and docs | Absent | Not started |
| T-10 | Process supervision via launchd | G15 §2.10 | Ops | LaunchAgents for P1/P2/P3 with `KeepAlive`, `ThrottleInterval` | M10 | Kill process with SIGKILL | Restarts within 15 s; P2 runs boot reconciliation before accepting signals | Not started |
| T-11 | Safe SQLite backups | G15 §2.16 | Storage | `VACUUM INTO` / backup API + `PRAGMA integrity_check`; never `cp` a live WAL DB | M5 | Restore drill | Restored DB passes integrity check; engine boots from it | Not started |

## 2. Configuration, Secrets, Modes

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-12 | Credentials only in Keychain; never in Git, logs, or AI context | G09 #15; G15 §2.15; CLAUDE.md §11 | Config & Secrets | `keyring` loader; log redaction filter; settings via `pydantic-settings` | M2 / M3 | Unit test: redaction of token-like strings; grep repo for secrets | Zero secrets in repo; redaction test passes | **Partly done (M2)** — Keychain/env providers, redaction filter, no `.env` auto-load, tests; token lifecycle in M3 |
| T-13 | Three strictly separated modes; LIVE never default | CLAUDE.md §9 | Config | `mode` enum default `RESEARCH`; LIVE requires explicit flag + compliance record + operator confirmation | M2 / M13 | Tests: start without config → not LIVE; LIVE without compliance record → refuse | Both tests pass | **Done (M2)** — default RESEARCH; LIVE refused without phrase + compliance record (tests); UI has no LIVE path |
| T-14 | Strategy code never imports the broker SDK | G08 Engine 5; CLAUDE.md §5 | Architecture | Import-boundary rule (e.g. `import-linter` or test) | M2 | Automated import-boundary test | Fails build if `strategies/` imports broker package | **Done (M2)** — AST import-boundary test `tests/test_architecture.py` |

## 3. Broker Integration (Groww)

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-15 | Category rate limits (orders 10/s & 250/min, data 10/s & 300/min, non-trading 20/s & 500/min, auth 150/day) | G02 §2; CR A1 | Broker adapter | Per-category token buckets set **below** limits (orders ≤ 5/s, ≤ 150/min) | M3 | Property tests on the limiter; replay burst | Never exceeds configured rates; 429 handling tested | **Done (M3)** — `SlidingWindowLimiter` at 80 % per category incl. 120/24 h token budget; burst tests |
| T-16 | Token expires 06:00 IST; TOTP behaviour unclear | G02 §2.1; C-14 | Auth | Token-expiry awareness; pre-market auth check; supports a human-approval path | M3 | Simulated clock tests across 06:00 | No request sent with expired token; alert raised | **Done (M3)** — expiry = next 06:00 IST (or earlier Groww `expiry`), 5-min margin; manual-token and daily-approval flows; TOTP not built (Q18) |
| T-17 | `order_reference_id` must be 8–20 alphanumeric; GA007 duplicate error | CR A12; C-07 | Broker adapter / Execution | Deterministic hash-derived ID, base32, ≤ 20 chars | M3 / M12 | Property test: length, charset, determinism, no collisions on 10⁶ samples | All properties hold | **Done (M3)** — 20-char base32 SHA-256 of intent key; GA007 → `DuplicateOrderRefError`; lookup by reference |
| T-18 | Broker isolation: adapter interface independent of Groww SDK | CLAUDE.md §5 | Broker abstraction | `BrokerPort` protocol; Groww adapter + fake adapter | M3 | Contract tests run against both adapters | Same test suite passes on fake; Groww adapter passes read-only subset | **Done (M3)** — `BrokerPort`; `GrowwBroker` (read-only) + `FakeBroker`; runtime protocol tests |
| T-19 | Docs are inconsistent; responses must be validated | C-02, C-07, C-14; R-17 | Broker adapter | `pydantic` models for every response; unknown fields logged | M3 | Recorded-response fixtures (redacted) | Parsing tests pass; schema drift alert works | **Done (M3)** — pydantic wire models, `Decimal` JSON, unknown field names logged; invalid payloads → `BrokerProtocolError` |
| T-20 | Latency is unmeasured | G04 §4; CR A17 | Broker adapter / Monitoring | Record per-call latency histograms | M3 | 1-day read-only measurement | p50/p95/p99 RTT documented | **Partly (M3)** — per-call duration logged; 1-day measurement needs an owner run of `tools/groww_readonly_check.py` |
| T-21 | SDK version currency | CR A16 | Dependencies | Pin `growwapi` version after PyPI check; read SDK source | M3 | Changelog + PyPI review | Version pinned with rationale | **Done (M3)** — SDK 1.5.0 source reviewed; not adopted (ADR-0007) |

## 4. Market Data, Universe, Storage, Validation

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-22 | Intraday history depth disputed | C-01; Q17 | Historical data | Probe script requesting 1m/5m for 2021–2024 on 5 liquid symbols | M4 | Run probe (paid plan) | Depth documented; C-01 closed; external-vendor decision made | **Deferred** — needs paid plan (C-18) |
| T-23 | Feed ≤ 1,000 subscriptions; cadence & depth unknown | G02 §2.3; Q9 | Market Data Service (P1) | Subscription budget; record inter-arrival times and depth levels | M4 | 1-session capture | Cadence & depth documented | Not started |
| T-24 | Silent feed stalls; stale data must block entries | G08 Engine 1; G09 #9; G13 R-10 | P1 + P2 | 15 s staleness watchdog; heartbeat table; reconnect with backoff; gap backfill | M4 / M10 | Fault injection: freeze feed | Entries blocked within 15 s; unblocked only after clean data + backfill | Not started |
| T-25 | Bars aligned to IST session boundaries | G08 Engine 1 | Bar builder | Deterministic aggregation from 09:15:00 IST; VWAP anchored at open | M4 | Golden-file tests vs Groww historical candles | Bars match within tolerance | Not started |
| T-26 | Reject bad data (NaN, ≤ 0 price, timestamp regression) | G08 Engine 4 | Data Validation | Validation rules + quarantine table | M4 | Property tests with corrupted inputs | Bad rows quarantined, alert emitted | Not started |
| T-27 | Instrument master daily; refuse abnormal drops | G08 Engine 2 | Universe Manager | Download, diff, refuse to overwrite on > 20% row drop | M4 | Test with truncated CSV | Previous snapshot retained; alert | Not started |
| T-28 | Parquet + DuckDB for history; SQLite WAL for operational state | G07 §3; G15 §2.5 | Storage | Partitioned Parquet; DuckDB caps; separate SQLite files per writer | M5 | Load 10 yrs daily for universe; measure RSS | Queries within memory cap; one writer per DB | Not started |
| T-29 | Survivorship-free, corporate-action-adjusted data | G06 #5, #8; G10 §3.1; G13 R-02 | Historical data | Source decision; adjustment factors table; delisted symbols included | M5 | Spot-check known splits/bonuses and delisted names | Documented source; adjustment tests pass | **Partly done (M6)**: split/bonus/consolidation adjustment from NSE CA CSV, review queue, overrides, mismatch checks (ADR-0011). Survivorship (delisted history) waits for the paid-data decision before M8 |

## 5. Features, Strategy, Backtesting

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-30 | Identical feature code for backtest and live | G08 Engine 4 | Feature Engineering | Single feature library used by both paths | M6 | Test: same inputs → identical outputs both paths | Bit-identical (or tolerance-identical) results | **Done (M6)**: `features.specs.compute` is the single entry point; determinism and matrix-equals-column tests |
| T-31 | Causality: no look-ahead | G10 §3.1 | Features / Backtest | Future-mutation tests | M6 / M8 | Mutate bars > t, assert signal at t unchanged | Passes for every feature and strategy | **Features (M6) and strategies (M7) done**: future-mutation and truncation tests for TF-1 and VB-1 entries and exits; backtest part in M8; backtest engine (M8 step 3): scrambling every bar after t leaves equity up to t and the allocation decisions made by t unchanged (`tests/test_engine.py`) |
| T-32 | Strategy spec with 15 dimensions, ≤ 3–4 parameters, testable hypothesis | G06; G10 §3.1; CLAUDE.md §6 | Strategy framework | `STRATEGY_SPECIFICATIONS.md` entry before code | M7 | Review checklist | All 15 dimensions + H0 stated | **Done (M7)**: TF-1 and VB-1 approved 2026-12-11 |
| T-33 | First strategy from Tier 1A | G05; CR §5 | Strategy | Daily trend following or volatility breakout (owner decision) | M7 | — | Owner approves choice | **Done (M7)**: both TF-1 and VB-1, independent, shared allocation (ADR-0012) |
| T-34 | Exact Indian cost model | G12; CR §10 | Cost model | Per-leg cost engine (brokerage, STT, exch, IPFT, SEBI, stamp, GST, DP) with dated rate tables | M8 | Reproduce G12 tables; reconcile real contract notes | G12 tables reproduced exactly; contract notes within ₹1 | **In progress (M8)**: dated per-leg table and model (`backtest/costs.py`), 29.33 bps round trip at ₹1 lakh; contract-note reconciliation waits for the owner (M8 D3) |
| T-35 | Realistic fills | G10 §3.3 | Backtest engine | Half-spread + ticks slippage; √-impact; ≤ 1% participation; strict trade-through limit fills; partial fills | M8 | Unit tests per fill rule | Tests pass | **In progress (M8)**: next-open fills, slippage and stress, gap fills at the open, limits, locked opens, participation, weight-capped quantity (`backtest/fills.py`); simulated portfolio with split-aware share counts and gross/net P&L (`backtest/portfolio.py`). Square-root impact and spread not modelled (no spread data on daily bars). Daily engine (`backtest/engine.py`, step 3) wires strategies, shared allocator, fills and portfolio: exits before entries at each open, unfilled exits carry over, unfilled entries are cancelled, 10 % cap measured at the fill price; known biases and UNVERIFIED cost legs reported with every run |
| T-36 | Validation protocol | G10 §2–3; G11 Gate 2 | Validation | Walk-forward, purged/embargoed CV, CPCV, DSR (raw kurtosis, C-08), PBO, trial registry | M8 | Compare DSR/PBO to reference values | Matches reference within tolerance | **Done (M8 step 5)**: chronological 50/30/20 split, anchored walk-forward and WFE, DSR (raw kurtosis; published example reproduced: 0.9004 at N = 100, 0.9505 at N = 46), PBO by CSCV (constructed known-answer cases; no published numeric example found), append-only trial registry `data/experiments.db` with a permanent one-look holdout claim (`analytics/validation.py`, `backtest/protocol.py`, `backtest/trials.py`, `storage/experiments.py`). Purged/embargoed CV and CPCV not built: the daily strategies hold positions for days to weeks and the walk-forward runs are chronological, so no test row is ever trained on; revisit if a model with overlapping labels is added |
| T-37 | Gate: WFE ≥ 0.5, DSR ≥ 0.95, PBO ≤ 0.25, 1.5× cost stress, holdout once | G10; G11 Gate 2 | Validation | Gate report generated automatically | M8 | Run on first strategy | Report produced; **if no strategy passes, stop** | **Engine done (M8 step 6)**: `backtest/gates.py` runs the protocol and renders a Markdown gate report (verdict PASS / FAIL / INCOMPLETE; holdout spent only on request and only after DSR, PBO, WFE and 1.5x cost stress pass; benchmarks; known biases; unverified cost legs). **No real-data report yet**: needs the historical-data decision |
| T-38 | Metrics suite incl. payoff ratio and risk of ruin | G10 §4–5 | Analytics | All 12 metrics + payoff + tail loss + bootstrap RoR | M8 | Known-answer tests (G10 §5 examples) | Examples reproduce exactly | **Done (M8 step 4)**: `analytics/metrics.py` (G10 §4 definitions; G10 §5 worked examples reproduced; hand-computed Sharpe, Sortino, drawdown, CAGR, Calmar, turnover; analytical and block-bootstrap risk of ruin), `backtest/summary.py` (gross and net, per-strategy attribution that sums to equity every day, allocator decision and binding-cap counts, strategy correlation), `backtest/benchmarks.py` (equal-weight buy-and-hold; random entries with the same exits and costs) |

## 6. Risk, Execution, Reconciliation

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-39 | Independent risk authorisation | G08 Engine 7; CLAUDE.md §8 | Risk engine | Execution accepts only an intent-bound, expiring, persisted approval (C-09) | M9 | Tests: mismatched / expired / missing approval | Order refused in all three cases | Not started |
| T-40 | 15 risk controls with configurable limits | G09 §1 | Risk engine | Each control implemented and individually tested | M9 | One test per control at, below, above limit | All pass | Not started |
| T-41 | Kill switch (3 triggers) | G09 #13 | Risk / Ops | Risk breach, operator command, dead-man heartbeat | M9 / M12 | Trigger each in paper | Entries blocked + open entry orders cancelled < 2 s | Not started |
| T-42 | Persist intent before send; never blind-retry | G08 Engine 9; G09 Scen. C; G13 R-05 | Execution | Intent row with UNIQUE ref ID; `UNKNOWN_PENDING_RECON` state machine | M12 | Fault injection: timeout after send, before response | No duplicate order; state resolved via lookup | Not started |
| T-43 | Stops matched to filled qty; flatten if stop fails | G09 #5, #11; G13 R-06 | Execution / Recon | Stop arming on fill events | M12 | Simulated partial fills, rejected stop | Stop qty = filled qty; flatten path executed | Not started |
| T-44 | Three-way reconciliation; mismatch → REDUCE_ONLY | G08 Engine 10; G09 #12, #14 | Reconciliation | Event + polling reconciliation; boot reconciliation | M12 | Inject ghost position | REDUCE_ONLY within 2 polls; alert | Not started |
| T-45 | Exit/stop orders get rate-limit priority | G09 Scen. C | Execution | Reserved token budget for risk-reducing orders | M12 | Saturate entry budget; submit exit | Exit sent without delay | Not started |
| T-46 | MIS flatten before broker square-off | G08 Engine 9 | Execution | Scheduled flatten (time to be set after Groww answer Q14) | M12 | Paper session | Zero MIS positions after cutoff | Not started |

## 7. Paper, Monitoring, Compliance, Live

| ID | Research finding | Source | Component | Technical requirement | MS | Validation method | Acceptance criteria | Status |
| :-- | :--- | :--- | :--- | :--- | :-- | :--- | :--- | :--- |
| T-47 | Paper trading on live data, conservative fills | G11 Phase 3 | Paper simulator | Fills against live top-of-book with costs | M10 | 20+ consecutive trading days | ≥ 99.9% uptime in market hours; zero unhandled exceptions; zero stale-data entries | Not started |
| T-48 | Dashboard crash must not affect engine | CLAUDE.md §4 | Monitoring (P3) | Streamlit read-only DB connection; separate process | M11 | Kill dashboard during paper session | Engine unaffected; no write locks held by P3 | Not started |
| T-49 | Alerts tiered INFO/WARNING/CRITICAL | G08 Engine 11 | Monitoring | Alert channel (local notification first; Telegram optional) | M11 | Trigger each class | Delivered within 30 s | Not started |
| T-50 | Append-only audit log | G03 §3.4 | Storage / Audit | Git SHA, input hash, signal, risk decision, ref IDs, latency per order | M12 | Audit completeness query | Every order has a complete audit chain | Not started |
| T-51 | Written Groww answers (Q1–Q21) | G14; CR §13 | Compliance | Archived replies in `docs/compliance/` | M13 | Checklist | All live-blocking questions answered | Not started |
| T-52 | Tech-savvy undertaking + static IP | G03 §3.2; R2 | Compliance / Infra | Undertaking done; static IP strategy (ISP or VPS) decided | M13 | Evidence filed | Recorded in compliance checklist | Not started |
| T-53 | Live host decision (home Mac vs Mumbai VPS) | G07 §4; G15 §2.14; C-16 | Infrastructure | ADR with measured evidence | M13 | ADR review | Owner-approved ADR | Not started |
| T-54 | Micro-capital canary; slippage within 1.25× model over ≥ 30 trades | G11 Phase 4 | Live | One strategy, 10–20% of intended capital | M14 | Live vs model report | Gate 4 criteria met; zero risk breaches | Not started |
| T-55 | Tax classification | G12 §4; C-10 | Analytics | Category tagging only until CA confirms | M14 | CA review | Written CA confirmation | Not started |
| T-56 | Periodic API/regulatory drift audits | P3 Prompts 1–2 | Process | Quarterly re-run; update this matrix | M15 | Calendar + audit log | Audit performed each quarter | Not started |
| T-57 | AI assistant has no keys and no execution path | G08 Engine 13; G13 R-12 | Process / Security | No credential or order interface reachable from AI tooling; human review of all changes | M2 onwards | Review + secret scan | No violations | In progress — secret-scan hook + import rules (M2); `research-assistant` registered OFFLINE with no modules |

## 8. M0 Deliverables

| ID | Deliverable | Source | Status |
| :-- | :--- | :--- | :--- |
| T-58 | Research inventory | CLAUDE.md §3 Step 2 | **Done** — `docs/research/RESEARCH_INVENTORY.md` |
| T-59 | Consolidated research | CLAUDE.md §3 Step 4 | **Done (draft)** — `docs/research/CONSOLIDATED_RESEARCH.md` |
| T-60 | Traceability matrix | CLAUDE.md §3 Step 5 | **Done (draft)** — this file |
| T-61 | Mac infrastructure architecture | CLAUDE.md §16 Step 7 | **Done (draft)** — `docs/architecture/MAC_INFRASTRUCTURE.md` |
| T-62 | M0 status, questions, acceptance checklist | CLAUDE.md §16 Steps 6, 8 | **Done (draft)** — `docs/milestones/M0_STATUS.md` |
