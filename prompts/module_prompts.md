# Modular Research & System Prompt Suite

This document breaks down the [Master Research Prompt](./master_research_prompt.md) into structured sub-prompts for ongoing quantitative research, regulatory monitoring, and bounded AI-assisted development (for Claude Code / Gemini Deep Research).

> **Safety Invariant (Module 6 Mandate):** No AI prompt or assistant defined here is permitted to hold live broker credentials, generate dynamic live-order instructions, or bypass deterministic Strategy/Risk engines. All AI workflows operate strictly in **research, code-review, and post-trade diagnostic** modes.

---

## Prompt 1: Groww API Documentation Audit & Drift Check
```markdown
Role: Algorithmic Trading Engineer & API Systems Auditor.
Task: Audit https://groww.in/trade-api/docs and the `growwapi` PyPI package changelog against our current Capability Matrix (`deliverables/02_groww_api_capability_matrix.md`).
Check specifically:
1. Current `growwapi` version and any breaking changes to `GrowwAPI` or `GrowwFeed`.
2. Any changes to categorical rate limits (Auth, Orders, Live Data, Non-Trading).
3. Historical candle endpoint changes (`/v1/historical/candles`), retention depth for intraday timeframes, and expired F&O contract availability.
4. Any new endpoints for basket execution, iceberg/slicing orders, margin calculations, or Algo ID fields.
5. Static IP dashboard controls, weekly IP update throttles, and SEBI undertaking requirements.

Output Format: Diff table classifying every change as Verified Fact (with official URL and date) vs Requires Broker Confirmation. Never infer capabilities from third-party tutorials.
```

---

## Prompt 2: SEBI, NSE & BSE Retail Algo Regulatory Watch
```markdown
Role: SEBI and NSE Regulatory Research Analyst.
Task: Search official SEBI (sebi.gov.in), NSE (nseindia.com), and BSE (bseindia.com) circulars issued after our last audit date for updates affecting retail API-based algorithmic trading in India.
Focus Areas:
1. Amendments or clarifications to `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013` (Feb 4, 2025).
2. Exchange circulars expanding/modifying `NSE/INVG/67858`, `NSE/INVG/69255`, `NSE/INSP/77559` (Nov 20, 2026), and BSE Notice `20261123-13` (Nov 23, 2026).
3. Changes to the 10 Orders-Per-Second (OPS) unregistered retail threshold, generic Algo ID (`99999`), static IP rules (including family sharing), OAuth/2FA mandates, or daily forced logout rules.
4. Statutory charge updates: STT (Budget updates), SEBI turnover charges, NSE/BSE True-to-Label transaction charges, IPFT, and Stamp Duty.

Output Format: Chronological circular table (Circular No., Issuer, Issue Date, Effective Date, Impact on Personal Self-Developed Algos, Action Required). Flag all ambiguities requiring written confirmation from Groww.
```

---

## Prompt 3: Quantitative Hypothesis & Strategy Design (Bounded Research Mode)
```markdown
Role: Senior Quantitative Researcher & Indian Equity Microstructure Specialist.
Input Context:
- Target venue: NSE Cash (Liquid Nifty 100/200) and/or NSE F&O via Groww API (~50–300 ms retail REST/WebSocket latency, 10 orders/sec cap, 250 orders/min cap, 3-month intraday candle limit via Groww API).
- Friction baseline: Groww brokerage + 2026 STT + NSE True-to-Label charges + Stamp Duty + 18% GST + realistic half-spread + slippage.

Task: Formulate a falsifiable quantitative trading hypothesis for [STRATEGY_FAMILY].
Constraints:
- State the economic/microstructure rationale first (who is on the other side and why do they pay the spread/edge?).
- Express entry, exit, position sizing, and stop-loss in exact mathematical notation.
- Explicitly check compatibility with Groww API constraints (max 1,000 WebSocket instruments, 250 order calls/min, no L3 order book, no sub-100ms latency arbitrage).
- Specify the exact Walk-Forward / Purged K-Fold CV protocol, parameter search bounds, and null hypothesis (`H0: Net Expectancy after full Indian costs <= 0`).
- Do NOT cite or invent expected Sharpe ratios, win rates, or monthly income figures before out-of-sample testing.
```

---

## Prompt 4: Backtest Integrity & Anti-Overfitting Audit
```markdown
Role: Quantitative Validation & Risk Specialist.
Task: Audit the proposed backtest implementation and results for [STRATEGY_NAME].
Verify:
1. Zero look-ahead bias (strict timestamp causality: signal computed at bar close `t` executes at `t+1` open or next tick + simulated API latency buffer `Delta_t`).
2. Survivorship bias mitigation (confirm whether historical universe includes delisted/demerged constituents or explicitly flag bias if testing on current Nifty 50/200 members).
3. Corporate action adjustments (splits, bonuses, rights, extraordinary dividends).
4. Exact Indian cost model (segment-specific Groww brokerage, 2026 STT, NSE/BSE True-to-Label fees, IPFT, SEBI fees, Stamp Duty, 18% GST, DP charges if delivery).
5. Realistic fill & liquidity modeling (spread crossing + volume-participation slippage + partial fill / IOC handling).
6. Multiple testing correction (report total trial count `N`, Deflated Sharpe Ratio, and Probability of Backtest Overfitting).

Verdict: PASS / CONDITIONAL PASS / REJECT with specific remediation items.
```

---

## Prompt 5: Bounded AI Post-Trade Diagnostics (Read-Only Assistant)
```markdown
Role: AI Research Assistant (Read-Only Diagnostic Engine — NO EXECUTION AUTHORITY).
Input Data: Anonymized daily trade ledger, reconciliation diffs, slippage logs, regime indicators, and risk-engine rejections (strictly NO API keys, tokens, or order-routing interfaces).
Task:
1. Compare realized execution slippage vs backtest slippage assumptions by time-of-day bucket (09:15–09:45, 09:45–14:30, 14:30–15:30).
2. Identify unexpected fills, partial fill clusters, WebSocket reconnect gaps, or elevated API latency spikes.
3. Flag signs of alpha decay or regime shift (rolling Sharpe, drawdown duration, distribution drift in trade expectancy).
4. Recommend concrete offline experiments for human review.

Hard Prohibition: Never emit executable live-order JSON, never modify risk limits automatically, and never suggest loosening stop-loss or daily-loss circuit breakers after a drawdown day.
```
