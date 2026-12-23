# Groww Personal Algorithmic Trading Engine & QuantPilot Control Center

> **Research & Specification Date:** December 10, 2026  
> **Target Environment:** MacBook Air M4 (16 GB Unified RAM, Apple Silicon ARM64, macOS) + Python 3.12 + Groww Trading APIs + QuantPilot Control Center (FastAPI + React/TypeScript).

---

## Run the Control Center

```bash
make run      # builds the UI if needed, then serves http://127.0.0.1:8000
make dev      # backend + hot-reloading UI on http://127.0.0.1:5173
make check    # every gate: lint, types, tests, secret scan, UI build, smoke test
```

Needs `uv` and Node ≥ 20.19. RESEARCH mode by default. LIVE can never be switched on from the UI (ADR-0003, ADR-0009).

---

## Repository Structure

### 1. Saved Research & Operational Prompts (`prompts/`)
- [`prompts/master_research_prompt.md`](./prompts/master_research_prompt.md) — Verbatim master quantitative, systems, and regulatory research specification.
- [`prompts/macbook_air_m4_infrastructure_prompt.md`](./prompts/macbook_air_m4_infrastructure_prompt.md) — Verbatim hardware-specific research prompt for Apple MacBook Air M4 (16 GB ARM64).
- [`prompts/quantpilot_control_center_prompt.md`](./prompts/quantpilot_control_center_prompt.md) — Verbatim UI/UX, agent observability, and QuantPilot Control Center master requirement.
- [`prompts/module_prompts.md`](./prompts/module_prompts.md) — Reusable modular prompts for API drift audits, regulatory watch, hypothesis formulation, backtest audits, and air-gapped post-trade diagnostics.

### 2. Primary Research Deliverables (`research/gemini/` & `deliverables/`)
1. [`research/gemini/01_executive_feasibility_report.md`](./research/gemini/01_executive_feasibility_report.md) — **Executive Feasibility Report**
2. [`research/gemini/02_groww_api_capability_matrix.md`](./research/gemini/02_groww_api_capability_matrix.md) — **Groww API Capability Matrix** (Module 1)
3. [`research/gemini/03_indian_regulatory_compliance_report.md`](./research/gemini/03_indian_regulatory_compliance_report.md) — **Indian Regulatory Compliance Report** (Module 2 — SEBI/NSE/BSE through Dec 2026)
4. [`research/gemini/04_hft_feasibility_assessment.md`](./research/gemini/04_hft_feasibility_assessment.md) — **HFT Feasibility Assessment** (Module 3)
5. [`research/gemini/05_strategy_research_comparison.md`](./research/gemini/05_strategy_research_comparison.md) — **Strategy Research Comparison** (Module 4)
6. [`research/gemini/06_mathematical_strategy_specifications.md`](./research/gemini/06_mathematical_strategy_specifications.md) — **Mathematical Strategy Specifications** (Module 4)
7. [`research/gemini/07_recommended_python_technology_stack.md`](./research/gemini/07_recommended_python_technology_stack.md) — **Recommended Python Technology Stack** (Module 8)
8. [`research/gemini/08_complete_system_architecture.md`](./research/gemini/08_complete_system_architecture.md) — **Complete System Architecture** (Module 6)
9. [`research/gemini/09_risk_management_specification.md`](./research/gemini/09_risk_management_specification.md) — **Risk Management Specification** (Module 7)
10. [`research/gemini/10_backtesting_and_validation_specification.md`](./research/gemini/10_backtesting_and_validation_specification.md) — **Backtesting & Validation Specification** (Module 5)
11. [`research/gemini/11_development_roadmap.md`](./research/gemini/11_development_roadmap.md) — **Development Roadmap**
12. [`research/gemini/12_infrastructure_and_operational_cost_estimate.md`](./research/gemini/12_infrastructure_and_operational_cost_estimate.md) — **Infrastructure & Operational Cost Estimate** (Module 9)
13. [`research/gemini/13_key_technical_and_financial_risks.md`](./research/gemini/13_key_technical_and_financial_risks.md) — **Key Technical & Financial Risks**
14. [`research/gemini/14_unanswered_questions_for_groww.md`](./research/gemini/14_unanswered_questions_for_groww.md) — **Unanswered Questions Requiring Groww Confirmation**
15. [`research/gemini/15_macbook_air_m4_infrastructure_optimization.md`](./research/gemini/15_macbook_air_m4_infrastructure_optimization.md) — **Apple MacBook Air M4 (16 GB ARM64) Infrastructure Optimization**
16. [`deliverables/16_quantpilot_control_center_architecture.md`](./deliverables/16_quantpilot_control_center_architecture.md) — **QuantPilot Control Center: System, Observability & Dashboard Architecture**

### 3. QuantPilot Control Center UI/UX & Contract Specs (`docs/ui-ux/`)
- [`docs/ui-ux/PRODUCT_REQUIREMENTS.md`](./docs/ui-ux/PRODUCT_REQUIREMENTS.md) — Product Requirements & 14 Acceptance Criteria (`AC-01..AC-14`)
- [`docs/ui-ux/INFORMATION_ARCHITECTURE.md`](./docs/ui-ux/INFORMATION_ARCHITECTURE.md) — Navigation Architecture & Page Specs (Modules A–K)
- [`docs/ui-ux/USER_JOURNEYS.md`](./docs/ui-ux/USER_JOURNEYS.md) — End-to-End Operational & Failure Recovery Journeys
- [`docs/ui-ux/WIREFRAMES.md`](./docs/ui-ux/WIREFRAMES.md) — MacBook Air M4 (`1280×800 / 1440×900`) Wireframes & Modals
- [`docs/ui-ux/DESIGN_SYSTEM.md`](./docs/ui-ux/DESIGN_SYSTEM.md) — Dark-Mode Tokens, Typography, Charting & Accessibility Standards
- [`docs/ui-ux/COMPONENT_SPECIFICATION.md`](./docs/ui-ux/COMPONENT_SPECIFICATION.md) — React/TypeScript Hierarchy & Memory Hygiene
- [`docs/ui-ux/DASHBOARD_API_CONTRACTS.md`](./docs/ui-ux/DASHBOARD_API_CONTRACTS.md) — FastAPI REST/WebSocket Contracts & 15 Observability Entities
- [`docs/ui-ux/INTERACTION_SPECIFICATION.md`](./docs/ui-ux/INTERACTION_SPECIFICATION.md) — Confirmation Tiers, Emergency Stop 4-Tier Semantics & Live Gate

### 4. Engineering Consolidation, ADRs & Milestones (`docs/`)
- [`docs/research/CONSOLIDATED_RESEARCH.md`](./docs/research/CONSOLIDATED_RESEARCH.md) · [`docs/research/RESEARCH_INVENTORY.md`](./docs/research/RESEARCH_INVENTORY.md) · [`docs/research/RESEARCH_TO_IMPLEMENTATION_MATRIX.md`](./docs/research/RESEARCH_TO_IMPLEMENTATION_MATRIX.md)
- [`docs/architecture/SYSTEM_ARCHITECTURE.md`](./docs/architecture/SYSTEM_ARCHITECTURE.md) · [`docs/architecture/DATA_FLOW.md`](./docs/architecture/DATA_FLOW.md) · [`docs/architecture/MAC_INFRASTRUCTURE.md`](./docs/architecture/MAC_INFRASTRUCTURE.md)
- [`docs/decisions/ADR-0001-process-topology.md`](./docs/decisions/ADR-0001-process-topology.md) through [`docs/decisions/ADR-0006-numerical-stack.md`](./docs/decisions/ADR-0006-numerical-stack.md)
- [`docs/milestones/M0_STATUS.md`](./docs/milestones/M0_STATUS.md) · [`docs/milestones/M1_STATUS.md`](./docs/milestones/M1_STATUS.md) · [`docs/milestones/M2_STATUS.md`](./docs/milestones/M2_STATUS.md)
