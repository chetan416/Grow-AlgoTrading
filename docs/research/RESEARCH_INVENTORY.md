# Research Inventory

> **Milestone:** M0 — Research Discovery and Consolidation
> **Prepared:** 2026-12-10
> **Method:** Full-repository file discovery (`find`, all extensions), followed by a complete read of every Markdown file. No PDFs, notebooks, or other documentation formats exist in the repository.
> **Companion documents:** [CONSOLIDATED_RESEARCH.md](./CONSOLIDATED_RESEARCH.md) · [RESEARCH_TO_IMPLEMENTATION_MATRIX.md](./RESEARCH_TO_IMPLEMENTATION_MATRIX.md)

---

## 1. Discovery Results

### 1.1 Repository state at discovery time

| Item | Finding |
| :--- | :--- |
| Total repository size | 272 KB |
| Version control | **Not a Git repository** (no `.git`). CLAUDE.md requires Git; this is an M1 action. |
| Source code | None. No `src/`, no `pyproject.toml`, no tests. |
| `docs/` tree | Did not exist before M0 (created by this milestone). |
| Research documents | 15 Gemini Deep Research Markdown files in `research/gemini/` |
| Prompt documents | 3 Markdown files in `prompts/` |
| Other docs | `README.md`, `CLAUDE.md` |

### 1.2 Path discrepancy (documentation defect)

`README.md` and the cross-references inside the Gemini files themselves (e.g. `01`, `05`, `07`, `11`) link to `deliverables/NN_*.md`. **No `deliverables/` directory exists.** The files live in `research/gemini/`. Every such link is broken. The original Gemini files have been left unmodified to preserve provenance; the README links should be corrected in M2 (scaffolding).

### 1.3 Complete file list

| # | Path | Lines | Type |
| :-- | :--- | --: | :--- |
| G01 | `research/gemini/01_executive_feasibility_report.md` | 73 | Gemini research |
| G02 | `research/gemini/02_groww_api_capability_matrix.md` | 150 | Gemini research |
| G03 | `research/gemini/03_indian_regulatory_compliance_report.md` | 99 | Gemini research |
| G04 | `research/gemini/04_hft_feasibility_assessment.md` | 79 | Gemini research |
| G05 | `research/gemini/05_strategy_research_comparison.md` | 63 | Gemini research |
| G06 | `research/gemini/06_mathematical_strategy_specifications.md` | 251 | Gemini research |
| G07 | `research/gemini/07_recommended_python_technology_stack.md` | 90 | Gemini research |
| G08 | `research/gemini/08_complete_system_architecture.md` | 222 | Gemini research |
| G09 | `research/gemini/09_risk_management_specification.md` | 66 | Gemini research |
| G10 | `research/gemini/10_backtesting_and_validation_specification.md` | 136 | Gemini research |
| G11 | `research/gemini/11_development_roadmap.md` | 80 | Gemini research |
| G12 | `research/gemini/12_infrastructure_and_operational_cost_estimate.md` | 91 | Gemini research |
| G13 | `research/gemini/13_key_technical_and_financial_risks.md` | 22 | Gemini research |
| G14 | `research/gemini/14_unanswered_questions_for_groww.md` | 50 | Gemini research |
| G15 | `research/gemini/15_macbook_air_m4_infrastructure_optimization.md` | 255 | Gemini research (hardware) |
| P1 | `prompts/master_research_prompt.md` | 317 | Prompt that produced G01–G14 |
| P2 | `prompts/macbook_air_m4_infrastructure_prompt.md` | 50 | Prompt that produced G15 |
| P3 | `prompts/module_prompts.md` | 86 | Reusable follow-up research prompts |
| — | `README.md` | 38 | Index + verdict summary (broken links) |
| — | `CLAUDE.md` | — | Project operating instructions (not research) |

The identifiers **G01–G15** and **P1–P3** are used throughout the M0 documents for traceability.

---

## 2. Per-Document Inventory

Status labels in the "Claude spot-check" rows refer to the M0 verification pass described in [CONSOLIDATED_RESEARCH.md §1](./CONSOLIDATED_RESEARCH.md).

### G01 — Executive Feasibility Report

| Field | Content |
| :--- | :--- |
| Topic | Overall go/no-go synthesis of G02–G14 |
| Main conclusions | **Conditional GO** for a medium-frequency / swing / daily systematic platform. HFT is a firm NO-GO. Capital of ₹10L–₹25L recommended to absorb fixed costs and friction. |
| Technical recommendations | Hybrid topology (Mac for R&D, Mumbai VPS for live). Deterministic core with an offline-only AI assistant. HMAC-signed risk approvals. 100% broker-side stops. Validation gate: WFE ≥ 0.50, DSR ≥ 0.95, PBO ≤ 0.25. |
| Important assumptions | Groww intraday history is capped at 3 months. Groww API price ₹499 + GST. Unattended TOTP login works. |
| Regulatory considerations | SEBI 2025 framework live since 1 Apr 2026; NSE/BSE Nov 2026 "tech-savvy" circulars; no RA registration needed for own-capital trading. |
| Unresolved questions | Deferred to G14. |
| Implementation implications | Strategy tiering drives M7 order; validation gate drives M8; capital adequacy is an owner decision. |
| Claude spot-check | **The 3-month intraday premise is contradicted by current Groww docs** (see C-01). Capital threshold is an estimate, not a fact. |

### G02 — Groww API Capability Matrix

| Field | Content |
| :--- | :--- |
| Topic | Groww Trade API endpoints, SDK, limits, pricing, static IP, latency |
| Main conclusions | REST + NATS-over-WebSocket API covering NSE/BSE CASH and FNO. Orders 10/s & 250/min. Token expires 06:00 IST. Max 1,000 feed subscriptions. GTT/OCO supported; no bracket/cover orders. |
| Technical recommendations | Use `order_reference_id` for idempotency. Plan for 429s and NATS silent drops. External intraday data required. |
| Important assumptions | Intraday candles limited to the last 3 months; static IP editable once per 7 days; depth level count unknown. |
| Regulatory considerations | OAuth + 2FA compliance of TOTP flow unconfirmed; Algo ID tagging unconfirmed. |
| Unresolved questions | Feed cadence; depth levels; subscription scope; corporate-action adjustment; expired F&O history; sandbox. |
| Implementation implications | Defines the broker adapter contract (M3), rate limiter (M3/M9), market data ingestion (M4). |
| Claude spot-check | Rate limits, token expiry, 1,000-subscription cap, endpoint paths **verified** against groww.in docs. 3-month intraday limit is **only on the deprecated endpoint**. MCX status is **internally inconsistent in Groww's own docs**. `order_reference_id` is constrained to 8–20 alphanumeric characters with a duplicate-ID error code (GA007), which G02/G08 do not mention. TOTP flow is described differently on two Groww pages. |

### G03 — Indian Regulatory Compliance Report

| Field | Content |
| :--- | :--- |
| Topic | SEBI/NSE/BSE retail algo framework, personal vs vendor obligations |
| Main conclusions | Personal self-coded algo on own capital is permitted ≤ 10 OPS with static IP, OAuth + 2FA, daily logout, and the Nov 2026 tech-savvy undertaking. No empanelment or RA registration needed if signals are never shared. |
| Technical recommendations | Client-side cap of 5 orders/s and 150/min. Append-only audit log with Git SHA, input hash, risk decision, IDs, IP, latency. |
| Important assumptions | Generic Algo ID `99999`; static IP change limit of once per week; OTR penalty slabs; specific circular numbers and dates through Nov 2026. |
| Regulatory considerations | Central — this is the compliance source document. |
| Unresolved questions | Six items (undertaking workflow, Algo ID, TOTP vs OAuth, modification rules, mock trading, OTR caps). |
| Implementation implications | Drives M13 (regulatory readiness), audit log schema (M5/M12), rate limiter (M9). |
| Claude spot-check | `NSE/INSP/77559` (20 Nov 2026, Circular 58/2026) **verified to exist** with the described content (exchange PDF + multiple press reports). BSE parallel notice reported in press, number not independently verified. Most other circular numbers and the `99999` Algo ID **not independently verified** in M0. |

### G04 — HFT Feasibility Assessment

| Field | Content |
| :--- | :--- |
| Topic | Institutional HFT vs pro vs retail infrastructure; latency budget |
| Main conclusions | HFT and market-making are impossible on Groww retail API. Viable horizon is ≥ 15 minutes intraday and multi-day. Estimated tick-to-ack 70–290 ms (home) / 38–165 ms (Mumbai VPS). |
| Technical recommendations | Keep asyncio, vectorised data, SQLite WAL, client rate limiter, idempotency. Discard C++, kernel bypass, FPGA, Kafka/K8s. Design rule: no edge depending on < 5 s price stability; model 1–2 tick slippage. |
| Important assumptions | All latency figures are reasoned estimates; no Groww SLA exists. |
| Regulatory considerations | OTR penalties; 10 OPS ceiling. |
| Unresolved questions | Actual measured RTT from our network. |
| Implementation implications | Sets the strategy horizon floor and the "do not optimise microseconds" principle. |
| Claude spot-check | Qualitative conclusion is **well-supported** (orders-of-magnitude gap is robust even if each number is off by 2×). Latency numbers are **estimates to be measured in M3**. |

### G05 — Strategy Research Comparison

| Field | Content |
| :--- | :--- |
| Topic | Screening of 10 strategy families against latency, data, cost, shorting, compliance gates |
| Main conclusions | Tier 1A: Trend following, Volatility breakout, Volume breakout, Daily mean reversion (CNC long-only). Tier 1B: ORB (needs multi-year intraday data). Tier 2: Intraday momentum, VWAP, Pairs. Tier 3 (reject): Stat-arb, OBI/microstructure. |
| Technical recommendations | Use order-book depth only as an execution guard, never as alpha. Minimum order notional ₹50k–₹1L. |
| Important assumptions | No overnight cash shorting via Groww API; SLBM not supported via API. |
| Regulatory considerations | OTR and 10 OPS limit high-turnover strategies. |
| Unresolved questions | — |
| Implementation implications | Determines which strategy is built first in M7. |
| Claude spot-check | Tiering logic is **sound and consistent with the cost arithmetic in G12**. ORB tier may move up if Groww's new endpoint really provides multi-year intraday history (C-01). |

### G06 — Mathematical Strategy Specifications

| Field | Content |
| :--- | :--- |
| Topic | 15-dimension specification of all 10 strategy families |
| Main conclusions | Each strategy formalised with formulas, entry/exit, sizing, stop, costs, failure modes and backtest method. No performance numbers invented. |
| Technical recommendations | Common volatility-normalised sizing with notional cap; volatility floor for breakout sizing; wide catastrophe stops for mean reversion; rolling out-of-sample cointegration for pairs. |
| Important assumptions | Literature effects (mostly US-market evidence) carry over to NSE; thresholds (e.g. RVOL ≥ 2.0, RSI2 < 10) are illustrative. |
| Regulatory considerations | MIS square-off timing; F&O lot sizes. |
| Unresolved questions | Indian-market evidence for each effect; parameter choices. |
| Implementation implications | Source of strategy specs for M7; parameter counts must respect G10's ≤ 3–4 parameter rule. |
| Claude spot-check | Literature citations are **real, correctly attributed papers** (Moskowitz-Ooi-Pedersen 2012, Gao-Han-Li-Zhou 2018, Avellaneda-Lee 2010, Gatev et al. 2006, etc.). Evidence base is predominantly **US data** — Indian applicability is an **unverified assumption**. Per-strategy cost figures (22–25 bps CNC) differ slightly from G12 (29.33 bps) — see C-06. |

### G07 — Recommended Python Technology Stack

| Field | Content |
| :--- | :--- |
| Topic | Workload analysis, storage, Redis, network/power, stack table |
| Main conclusions | Single-process asyncio core + Polars/DuckDB/Parquet + SQLite WAL. No Redis, Kafka, K8s. Hybrid Mac-dev / VPS-prod topology. |
| Technical recommendations | `spawn`-aware multiprocessing for offline backtests only; `uvloop`, `httpx`, `tenacity`, `orjson`, `pydantic v2`, `polars`, `duckdb`, `keyring`, `structlog`, `hypothesis`. Telegram alerts. |
| Important assumptions | Live engine fits in 250–600 MB; Polars is 5–20× faster than pandas. |
| Regulatory considerations | Static IP drives VPS recommendation. |
| Unresolved questions | — |
| Implementation implications | M1 dependency set; M2 architecture. |
| Claude spot-check | Single-process design **conflicts with CLAUDE.md's three-process architecture** (C-03). Polars-first **conflicts with CLAUDE.md's NumPy/Pandas baseline** (C-04). macOS `spawn` default is **verified** (Python docs). |

### G08 — Complete System Architecture

| Field | Content |
| :--- | :--- |
| Topic | 13 engines, data flow, sequence diagram, daily IST lifecycle |
| Main conclusions | Event pipeline: market data → features → strategy → signal validation → portfolio → independent risk veto → execution → reconciliation. Strategy engine has no broker access. AI assistant is air-gapped. |
| Technical recommendations | 2-second HMAC `RiskApprovalToken`; `UNKNOWN_PENDING_RECON` state on timeout; 15 s stale-feed watchdog; reconnect backfill; 15:10 MIS flatten; daily schedule from 06:05 to 16:30. |
| Important assumptions | `order_reference_id` format `"{strat}-{symbol}-{bar_epoch}-{seq}"`. |
| Regulatory considerations | Audit trail; rate caps. |
| Unresolved questions | — |
| Implementation implications | Primary source for M2 module boundaries and M9/M12 state machines. |
| Claude spot-check | Proposed `order_reference_id` format **violates Groww's documented 8–20 alphanumeric constraint** (C-07). HMAC tokens are reasonable but heavier than needed inside one process (C-09). CLAUDE.md lists 19 modules (adds config/secrets, broker integration, historical storage, data validation, signal generation, backtesting engine, paper simulator); G08 covers 13. |

### G09 — Risk Management Specification

| Field | Content |
| :--- | :--- |
| Topic | 15 risk controls and incident playbooks |
| Main conclusions | Fail closed. ≥ 20% cash buffer; ≤ 10% per stock, ≤ 25% per sector; daily loss −1.5% to −2%; drawdown throttle −8%, halt −12% to −15%; every position has a stop; ≤ 5 orders/s, ≤ 150/min, ≤ 50/day/strategy; 15 s stale; `REDUCE_ONLY` mode; three kill-switch triggers. |
| Technical recommendations | SL-limit with volatility buffer rather than SL-M; never auto-flatten manual holdings; reserve rate budget for exits. |
| Important assumptions | Broker-side stops survive our process outage. |
| Regulatory considerations | Audit logging of every diff. |
| Unresolved questions | OCO behaviour under MIS square-off (G14 Q13). |
| Implementation implications | Direct source for `RISK_MANAGEMENT_SPECIFICATION.md` and M9. |
| Claude spot-check | Controls are **standard good practice**; numeric limits are **engineering recommendations the owner must set**, not facts. |

### G10 — Backtesting and Validation Specification

| Field | Content |
| :--- | :--- |
| Topic | Two-stage simulation, WFA, purged CPCV, bias controls, DSR, PBO, metrics, win-rate fallacy |
| Main conclusions | Backtest = null-hypothesis rejection engine. Stage A vectorised screen; Stage B event-driven simulator sharing live code. 50/30/20 IS/WFV/holdout split. Gates: WFE ≥ 0.5, DSR ≥ 0.95, PBO ≤ 0.25, t > 3.0. |
| Technical recommendations | Causal shift t → t+1; future-mutation unit tests; ≤ 3–4 parameters; square-root impact; ≤ 1% bar participation; strict trade-through for limit fills; 4-regime slicing. |
| Important assumptions | Gate thresholds are presented as standards. |
| Regulatory considerations | — |
| Unresolved questions | — |
| Implementation implications | Direct source for `BACKTESTING_METHODOLOGY.md` and M8. |
| Claude spot-check | Formulas for Sharpe, Sortino, MDD, Calmar, PF, expectancy, RoR, and the worked win-rate examples are **arithmetically correct**. **DSR formula defect:** the text calls γ₄ "excess kurtosis" but the formula term (γ₄ − 1)/4 requires *raw* kurtosis (normal = 3) — using excess kurtosis would overstate DSR (C-08). PBO ≤ 0.25 and WFE ≥ 0.5 are **practitioner conventions**, not literature-derived thresholds. |

### G11 — Development Roadmap

| Field | Content |
| :--- | :--- |
| Topic | Phase 0–5 gated rollout |
| Main conclusions | Phase 0 Groww/SEBI verification → Phase 1 data lake + backtester → Phase 2 research/validation → Phase 3 execution + paper (4–6 weeks) → Phase 4 micro-capital canary → Phase 5 scaling. |
| Technical recommendations | Contract-note reconciliation within ₹1 (Gate 1); 20 days of paper trading at 99.9% uptime (Gate 3); live slippage within 1.25× of model over ≥ 30 trades (Gate 4). |
| Important assumptions | Week-level durations. |
| Regulatory considerations | Groww written answers before Phase 0 closes. |
| Unresolved questions | — |
| Implementation implications | Must be reconciled with CLAUDE.md's M0–M15 milestones (C-05). |
| Claude spot-check | Gates are **sensible and adopted** into the traceability matrix; mapping to M0–M15 is in the matrix. |

### G12 — Infrastructure and Operational Cost Estimate

| Field | Content |
| :--- | :--- |
| Topic | 2026 statutory charges, Groww brokerage, round-trip costs, fixed costs, capital threshold, tax |
| Main conclusions | Explicit round-trip: CNC ₹1L 29.33 bps; MIS ₹1L 8.27 bps; MIS ₹25k 22.43 bps; Futures 5.92 bps; Options 54.54 bps of premium. Fixed ops ~₹22k–₹37k/yr. ₹2L capital → ~18% fixed drag. |
| Technical recommendations | Minimum order notional ₹50k–₹1L; 1.5× cost stress test. |
| Important assumptions | Fee rates as of Dec 2026; male-demat DP rate; Income Tax Act 1961 section numbers. |
| Regulatory considerations | Tax treatment of speculative / non-speculative / capital gains. |
| Unresolved questions | Exercise STT; stamp rounding. |
| Implementation implications | Source for the cost model (M8) and capital-adequacy decision. |
| Claude spot-check | **All six round-trip tables recomputed and arithmetically consistent** with the stated rates. Futures STT 0.05% and options STT 0.15% from 1 Apr 2026 **verified** via multiple broker/press sources. Underlying exchange/IPFT/DP rates **not yet verified** against NSE/Groww schedules. **Tax section numbers cite the Income Tax Act 1961; the Income-tax Act 2025 is understood to apply from 1 Apr 2026, so section references may be outdated** — requires CA confirmation (C-10). |

### G13 — Key Technical and Financial Risks

| Field | Content |
| :--- | :--- |
| Topic | 12-item ranked risk register (R-01 … R-12) |
| Main conclusions | Highest: intraday overfitting on short history, survivorship/corp-action bias, static IP lockout, token expiry, blind-retry duplicates, unprotected fills, adverse selection, cost erosion. |
| Technical recommendations | Mitigations mirror G08–G10. |
| Important assumptions | R-01 rests on the 3-month premise. |
| Regulatory considerations | R-03, R-04. |
| Unresolved questions | — |
| Implementation implications | Seed for a living risk register. |
| Claude spot-check | R-01's premise weakened (C-01) but the risk remains until history depth is measured. **Missing risks added in CONSOLIDATED_RESEARCH §9** (local disk exhaustion, memory pressure, macOS auto-update restarts, Groww doc inconsistencies). |

### G14 — Unanswered Questions for Groww

| Field | Content |
| :--- | :--- |
| Topic | 16 questions requiring written Groww confirmation |
| Main conclusions | Sections A (regulatory), B (data fidelity), C (execution/testing). |
| Technical recommendations | Obtain written replies before live capital. |
| Important assumptions | — |
| Regulatory considerations | Undertaking workflow, TOTP vs OAuth, Algo ID, OTR. |
| Unresolved questions | All 16. |
| Implementation implications | Gate for M13/M14. |
| Claude spot-check | Q16 (server-side `order_reference_id` dedup) is **partially answered** by Groww's GA007 "Duplicate order reference id" error code. **Questions added** in CONSOLIDATED_RESEARCH §10 (intraday depth on new endpoint, TOTP doc conflict, MCX doc conflict, static IP requirement for data-only use). |

### G15 — MacBook Air M4 Infrastructure Optimization

| Field | Content |
| :--- | :--- |
| Topic | 16 hardware-specific areas for the M4 Air 16 GB |
| Main conclusions | Native arm64 via `uv`; single asyncio process; Accelerate-linked NumPy; Polars/DuckDB lazy scans; SQLite WAL over Postgres; no Redis; no Docker Desktop; `launchd` LaunchAgent; `caffeinate -i -s`; thermal-bounded batch backtests; Keychain secrets; `VACUUM INTO` backups; live money on a Graviton VPS. |
| Technical recommendations | `VECLIB_MAXIMUM_THREADS=1` in worker pools; DuckDB `memory_limit=4GB`, 4 threads; `max_workers=4`; 16 GB memory budget table; disable auto-update restarts; Mini-UPS for router/ONT. |
| Important assumptions | macOS + IDE use ~6.5–9 GB leaving ~4.5 GB headroom; SQLite 3.54 available to Python; Python 3.12.1 is adequate. |
| Regulatory considerations | Static IP drives VPS for live. |
| Unresolved questions | — |
| Implementation implications | Source for `MAC_INFRASTRUCTURE.md` and M1. |
| Claude spot-check | Hardware facts (M4, 4P+6E, 16 GB, arm64) **verified locally**. **Python's linked SQLite is 3.43.1, not 3.54.0** (3.54 is the Homebrew/system CLI) (C-11). **Memory budget is optimistic versus the observed machine**: 8.5 GB of 9.2 GB swap in use, Chrome alone ~4.7 GB (C-12). **The document does not notice that the disk has only 2.3 GiB free** — a blocker for M1 (C-13). |

### P1 / P2 / P3 — Prompts

| File | Role | Notes |
| :--- | :--- | :--- |
| P1 `master_research_prompt.md` | Generated G01–G14 | Explicitly demanded official sources and separation of facts/estimates/hypotheses. Useful for judging whether G-docs met the brief. |
| P2 `macbook_air_m4_infrastructure_prompt.md` | Generated G15 | Asked for simplicity and measurable performance. |
| P3 `module_prompts.md` | Reusable audit prompts | Prompt 1 (API drift) and Prompt 2 (regulatory watch) should be re-run periodically (M13/M15). Links point to the non-existent `deliverables/` path. |
