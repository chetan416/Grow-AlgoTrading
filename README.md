# Groww Personal Algorithmic Trading Engine — Quantitative Research & System Architecture

> **Research Date:** December 10, 2026  
> **Scope:** Institutional-grade feasibility research, regulatory analysis (SEBI/NSE/BSE as of Dec 2026), microstructure/HFT assessment, quantitative strategy & validation specification, Python/Mac system architecture, risk management, and economic modeling for a personal trading system powered by Groww Trading APIs.

---

## Repository Structure

### 1. Saved Research & Operational Prompts (`prompts/`)
- [`prompts/master_research_prompt.md`](./prompts/master_research_prompt.md) — Verbatim master quantitative, systems, and regulatory research specification.
- [`prompts/macbook_air_m4_infrastructure_prompt.md`](./prompts/macbook_air_m4_infrastructure_prompt.md) — Verbatim hardware-specific research prompt for Apple MacBook Air M4 (16 GB ARM64).
- [`prompts/module_prompts.md`](./prompts/module_prompts.md) — Reusable modular prompts for API drift audits, regulatory monitoring, falsifiable strategy hypothesis formulation, anti-overfitting backtest audits, and air-gapped read-only AI post-trade diagnostics.

### 2. Required Final Deliverables (`deliverables/`)
1. [`deliverables/01_executive_feasibility_report.md`](./deliverables/01_executive_feasibility_report.md) — **Executive Feasibility Report** (Synthesized Verdict, Viability Tiers & Immediate Action Plan)
2. [`deliverables/02_groww_api_capability_matrix.md`](./deliverables/02_groww_api_capability_matrix.md) — **Groww API Capability Matrix** (Module 1: Endpoints, `growwapi` v1.5.0, NATS WebSockets, Rate Limits, 4-State Capability Matrix)
3. [`deliverables/03_indian_regulatory_compliance_report.md`](./deliverables/03_indian_regulatory_compliance_report.md) — **Indian Regulatory Compliance Report** (Module 2: SEBI `CIR/2025/0000013` through Nov 2026 `NSE/INSP/77559` & `BSE 20261123-13`, Personal vs. Vendor Matrix)
4. [`deliverables/04_hft_feasibility_assessment.md`](./deliverables/04_hft_feasibility_assessment.md) — **HFT Feasibility Assessment** (Module 3: NSE Colocation vs. Pro vs. Retail API Latency Budget & Keep/Discard Tech Triage)
5. [`deliverables/05_strategy_research_comparison.md`](./deliverables/05_strategy_research_comparison.md) — **Strategy Research Comparison** (Module 4: Screening & Priority Tiering Across All 10 Strategy Families)
6. [`deliverables/06_mathematical_strategy_specifications.md`](./deliverables/06_mathematical_strategy_specifications.md) — **Mathematical Strategy Specifications** (Module 4: Complete 15-Dimension Specs for All 10 Strategies)
7. [`deliverables/07_recommended_python_technology_stack.md`](./deliverables/07_recommended_python_technology_stack.md) — **Recommended Python Technology Stack** (Module 8: Mac Hardware, `asyncio`/`uvloop`, `spawn` vs `fork`, DuckDB/SQLite WAL/Redis, UPS, Local vs Mumbai VPS)
8. [`deliverables/08_complete_system_architecture.md`](./deliverables/08_complete_system_architecture.md) — **Complete System Architecture** (Module 6: All 13 Modular Engines, Sequence/Flow Diagrams & Air-Gapped AI Guardrails)
9. [`deliverables/09_risk_management_specification.md`](./deliverables/09_risk_management_specification.md) — **Risk Management Specification** (Module 7: 15 Institutional Retail Safeguards & Outage/Halt/Shock Incident Playbooks)
10. [`deliverables/10_backtesting_and_validation_specification.md`](./deliverables/10_backtesting_and_validation_specification.md) — **Backtesting & Validation Specification** (Module 5: WFA, Purged CPCV, DSR, PBO, Bias Mitigation, 12 Metrics & Win-Rate Fallacy Proof)
11. [`deliverables/11_development_roadmap.md`](./deliverables/11_development_roadmap.md) — **Development Roadmap** (Gated Phase 0 -> Phase 5 Rollout Plan)
12. [`deliverables/12_infrastructure_and_operational_cost_estimate.md`](./deliverables/12_infrastructure_and_operational_cost_estimate.md) — **Infrastructure & Operational Cost Estimate** (Module 9: 2026 Budget STT, Groww Brokerage, True-to-Label Fees, Taxes & Break-Even Economics)
13. [`deliverables/13_key_technical_and_financial_risks.md`](./deliverables/13_key_technical_and_financial_risks.md) — **Key Technical & Financial Risks** (12-Item Ranked Risk Register)
14. [`deliverables/14_unanswered_questions_for_groww.md`](./deliverables/14_unanswered_questions_for_groww.md) — **Unanswered Questions Requiring Groww Confirmation** (16 Pre-Deployment Compliance & Technical Questions)
15. [`deliverables/15_macbook_air_m4_infrastructure_optimization.md`](./deliverables/15_macbook_air_m4_infrastructure_optimization.md) — **Apple MacBook Air M4 (16 GB ARM64) Infrastructure Optimization** (Native ARM64, Apple Accelerate, 16 GB RAM Budget, Thermal/Power/Sleep, `launchd`, Keychain & WAL Backups)

---

## Core Verdict Summary

- **Viable Horizon:** Multi-minute intraday (`ORB`, `>= 15m` horizon with external historical data) and multi-day/weekly systematic equity & derivatives (`Trend Following`, `Volatility Breakout`, `Volume Breakout`, `Survivorship-Free Daily Mean Reversion`).
- **Unviable Horizon:** Sub-second scalping, latency arbitrage, and order-book market making (`~40–300+ ms` retail API RTT + 2026 STT + ₹20/order fees guarantee adverse selection and negative net expectancy).
- **Mandatory Next Gate:** Obtain written Groww answers to [`deliverables/14_unanswered_questions_for_groww.md`](./deliverables/14_unanswered_questions_for_groww.md) and acquire survivorship-free external historical NSE data before writing production trading logic.
