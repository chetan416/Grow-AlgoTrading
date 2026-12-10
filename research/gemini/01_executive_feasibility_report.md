# Deliverable 1: Executive Feasibility Report

> **Assessment Date:** December 10, 2026  
> **Target Environment:** Local Mac (Development/Research) + Python 3.12 + Groww Trading APIs (`growwapi` v1.5.0)  
> **Overall Verdict:** **CONDITIONAL GO** — Building a legally compliant, operationally reliable, and mathematically grounded **medium-frequency / swing / daily systematic trading platform** using Groww APIs is **technically and economically feasible**, **PROVIDED** the project explicitly abandons HFT/sub-minute scalping, solves Groww's 3-month intraday data gap externally, respects SEBI's active April/November 2026 Static IP & Tech-Savvy mandates, and deploys sufficient capital (`>= ₹10L–₹25L` recommended) to absorb 2026 Indian statutory friction.

---

## 1. Epistemic Summary: Verified Reality vs. Hard Constraints

| Dimension | Verdict | Key Verified Evidence (`Dec 2026`) | Strategic Consequence |
| :--- | :---: | :--- | :--- |
| **Groww API Suitability** | **Conditional Go** | Paid API costs **₹499/mo + 18% GST** (`₹588.82/mo`); supports `CASH`/`FNO` on `NSE`/`BSE`, `GTT`/`OCO`, Option Chain/Greeks, and NATS WebSocket `GrowwFeed` (`<= 1,000` instruments). Orders capped at `10/s, 250/min`; `MCX` unsupported; intraday candles capped at **3 months** (`Deliverable 2`). | Viable for tactical intraday (`>=15m`), ORB, and daily/swing strategies. Unusable alone for deep intraday backtesting or multi-hundred-leg rapid sweeps. |
| **SEBI / NSE / BSE Compliance** | **Go (With Strict Controls)** | `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013` fully live since **Apr 1, 2026**; `NSE/INSP/77559` (Nov 20, 2026) & `BSE 20261123-13` (Nov 23, 2026) restrict Static IP APIs strictly to **"tech-savvy retail investors"** writing self-developed code (`<= 10 OPS`, generic Algo ID `99999`, OAuth+2FA, daily 6 AM token reset, mandatory grievance waiver) (`Deliverable 3`). | Personal self-coded trading for own capital is permitted **without RA registration or exchange empanelment**, provided we never redistribute signals/copy-trade and obtain written Groww undertaking confirmation. |
| **HFT Feasibility** | **NO-GO (Impossible)** | NSE Colo runs at `1–30 µs` over TBT L3 multicast & FPGA/kernel bypass; Groww REST/NATS retail API runs at **~40–300+ ms** (`3–4 orders of magnitude slower`) with aggregated depth & OTR penalties (`>= 50`) (`Deliverable 4`). | Strictly ban sub-5s scalping, latency arbitrage, and market making. Focus exclusively on horizons where `50–300 ms` latency has negligible decay. |
| **Mac Hardware & Tech Stack** | **Go (Hybrid Topology Best)** | Single-process Python `3.12 + asyncio/uvloop + Polars + DuckDB + SQLite WAL` handles 1,000 symbols in `< 600 MB` RAM on any modern Mac (`Deliverable 7`). Home ISP dynamic IP/CGNAT & Groww's **7-day Static IP lock** create live risk. | Use Mac for R&D, CPCV backtests, and monitoring; deploy production execution daemon on a **Mumbai Cloud VPS (`ap-south-1`, ~₹1.2k–2.5k/mo)** with Elastic Static IP + secondary failover IP. |
| **2026 Indian Cost Economics** | **Tight Hurdle** | Budget 2026 hiked Futures STT (`0.05%` sell) & Options STT (`0.15%` sell premium) effective Apr 1, 2026. Explicit round-trip cost is **29.33 bps** (`CNC` ₹1L), **8.27 bps** (`MIS` ₹1L), **22.43 bps** (`MIS` ₹25k), **5.92 bps** (`Futures` notional), **54.54 bps** (`Options` prem.) before spread/slippage (`Deliverable 12`). | Enforce `>= ₹50k–₹1L` minimum equity order size so ₹40 round-trip flat brokerage doesn't crush edge; reject high-turnover options/stat-arb churn. |

---

## 2. Where Real Edge Is Plausible vs. Structurally Doomed (`Hypothesis` & `Reasoned Estimate`)

We **do not** fabricate win rates or promise returns. Based on microstructure constraints and peer-reviewed literature (`Deliverable 5` & `Deliverable 6`), candidate strategies separate cleanly into three tiers:

1. **Highest Structural Feasibility (`Tier 1A/1B — Prioritize First`):**
   - **Daily/Weekly Trend Following & Cross-Sectional Momentum (`CNC` + Cash/Liquid ETF risk-off):** Latency-immune, absorbs `~34–42 bps` all-in `CNC` friction over multi-week swings, validates over 10+ years of daily data.
   - **Volatility Breakout & Volume Breakout (`CNC` Swing / Hourly):** Clear ATR risk budgeting, integrates cleanly with Groww `GTT`/`OCO`.
   - **Short-Horizon Liquid Equity Mean Reversion (`CNC` Long-Only Pullbacks):** Exploits short-term liquidity imbalances without overnight short borrow, *requiring strictly survivorship-free historical data* to validate truthfully.
   - **Opening Range Breakout (`MIS` Liquid Equities):** Low daily order count (`1–2/symbol/day`), *conditional on acquiring external 5+ year 1m/5m NSE data*.
2. **Moderate / Capital-Constrained (`Tier 2 — Defer Until Core Proven`):**
   - Intraday Momentum, VWAP Pullback, and Futures Pairs Trading (F&O lot sizes require ₹25L+ for clean hedge ratios; lack of atomic multi-leg basket API introduces legging risk; `0.05%` 2026 Futures STT raises friction).
3. **Structurally Unviable (`Tier 3 — Reject`):**
   - **Order-Book Imbalance / Microstructure Scalping** (guaranteed adverse selection against NSE Colo + prohibitive friction).
   - **High-Turnover Cross-Sectional Statistical Arbitrage** (no retail overnight cash shorting + Groww 250/min order cap + cost drag).

---

## 3. Architectural & Risk Non-Negotiables

To safely run automated capital without catastrophic software bugs (`Deliverable 8` & `Deliverable 9`):
- **Deterministic Core + Air-Gapped AI:** Claude Code / Gemini act strictly as **offline** research/engineering/post-trade audit assistants (`Engine 13`). They hold **zero live keys** and **zero execution or risk-override authority**.
- **Hard Independent Risk Veto (`Engine 7`):** Every `OrderIntent` requires a short-lived HMAC `RiskApprovalToken` enforcing `>= 20%` cash reserve, `<= 1.5%–2.0%` daily loss kill switch, `<= 12%–15%` max drawdown halt, `<= 5 req/s` client rate limit, and `SQLite WAL` idempotency (`order_reference_id`) to eliminate blind-retry duplicate orders.
- **100% Broker-Side Stop Protection:** Every live entry immediately attaches an exchange-side `SL` / `OCO` / `GTT` leg matched strictly to reconciled `filled_qty`, flattening immediately if stop attachment fails.
- **Anti-Overfitting Validation Gate (`Deliverable 10`):** No strategy goes live without clearing Walk-Forward Efficiency ($\ge 0.50$), Purged CPCV, Deflated Sharpe Ratio ($\ge 0.95$), Probability of Backtest Overfitting ($\le 0.25$), and untouched final holdout verification after full 2026 cost + market impact modeling.

---

## 4. Immediate Next Actions Before Writing Execution Code

1. **Send [`deliverables/14_unanswered_questions_for_groww.md`](./14_unanswered_questions_for_groww.md) to Groww Support/Compliance** (verify Nov 2026 undertaking flow, `99999` Algo ID tagging, unattended TOTP compliance, corporate-action candle adjustments, and mock/sandbox availability).
2. **Acquire External Survivorship-Free NSE Historical Data** (10+ years Daily + 5+ years 1m/5m if pursuing ORB) so validation never relies on Groww's 3-month intraday window.
3. **Follow the Gated Roadmap in [`deliverables/11_development_roadmap.md`](./11_development_roadmap.md)** starting with Phase 0 verification and Phase 1 causality-tested backtesting before deploying a single rupee.

---

## 5. Complete Deliverable Directory Index

| Deliverable | Document Path |
| :--- | :--- |
| **01. Executive Feasibility Report** | [`01_executive_feasibility_report.md`](./01_executive_feasibility_report.md) |
| **02. Groww API Capability Matrix** | [`02_groww_api_capability_matrix.md`](./02_groww_api_capability_matrix.md) |
| **03. Indian Regulatory Compliance Report** | [`03_indian_regulatory_compliance_report.md`](./03_indian_regulatory_compliance_report.md) |
| **04. HFT Feasibility Assessment** | [`04_hft_feasibility_assessment.md`](./04_hft_feasibility_assessment.md) |
| **05. Strategy Research Comparison** | [`05_strategy_research_comparison.md`](./05_strategy_research_comparison.md) |
| **06. Mathematical Strategy Specifications** | [`06_mathematical_strategy_specifications.md`](./06_mathematical_strategy_specifications.md) |
| **07. Recommended Python Technology Stack** | [`07_recommended_python_technology_stack.md`](./07_recommended_python_technology_stack.md) |
| **08. Complete System Architecture** | [`08_complete_system_architecture.md`](./08_complete_system_architecture.md) |
| **09. Risk Management Specification** | [`09_risk_management_specification.md`](./09_risk_management_specification.md) |
| **10. Backtesting & Validation Specification** | [`10_backtesting_and_validation_specification.md`](./10_backtesting_and_validation_specification.md) |
| **11. Development Roadmap** | [`11_development_roadmap.md`](./11_development_roadmap.md) |
| **12. Infrastructure & Operational Cost Estimate** | [`12_infrastructure_and_operational_cost_estimate.md`](./12_infrastructure_and_operational_cost_estimate.md) |
| **13. Key Technical & Financial Risks** | [`13_key_technical_and_financial_risks.md`](./13_key_technical_and_financial_risks.md) |
| **14. Unanswered Questions for Groww** | [`14_unanswered_questions_for_groww.md`](./14_unanswered_questions_for_groww.md) |
