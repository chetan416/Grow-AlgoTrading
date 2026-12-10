# Master Research Prompt: Build a Personal Groww-Powered Algorithmic Trading Engine

> Saved verbatim from the original project research specification.
> Date Captured: 2026-12-10

---

# MASTER RESEARCH PROMPT: BUILD A PERSONAL GROWW-POWERED ALGORITHMIC TRADING ENGINE

## Your Role

Act as a multidisciplinary institutional quantitative research team consisting of:

1. Senior Quantitative Researcher
2. High-Frequency Trading Systems Architect
3. Algorithmic Trading Engineer
4. Indian Stock Market Microstructure Specialist
5. SEBI and NSE Regulatory Research Analyst
6. Python Quantitative Developer
7. Risk Management Specialist

We are researching and designing a personal algorithmic trading system using Groww Trading APIs.

Our development environment:
- Mac computer (local development).
- Python as the primary programming language.
- Groww Trading API and Python SDK.
- Claude Code and Claude Pro for implementation.
- Gemini Deep Research for technical, quantitative and regulatory research.

## Our Objective

Design a sophisticated personal algorithmic trading platform that:

- Discovers potential trading opportunities.
- Analyses live and historical market data.
- Generates mathematically justified trading signals.
- Evaluates opportunities using quantitative models.
- Executes approved trades through Groww APIs.
- Manages risk automatically.
- Monitors portfolio performance.
- Continuously evaluates strategy effectiveness.

We want to investigate the maximum practical level of low-latency algorithmic trading achievable through retail broker APIs and our available Mac hardware.

Do not assume institutional HFT capabilities are achievable.

## RESEARCH MODULE 1: GROWW API CAPABILITIES

Investigate the complete official Groww API documentation.

Identify:
- Authentication and token lifecycle.
- Market data endpoints.
- Live market data and streaming capabilities.
- Historical OHLC availability and limitations.
- Order book depth availability.
- Order placement and execution.
- Order modification and cancellation.
- Smart orders and OCO.
- Holdings, positions and portfolio APIs.
- Margin APIs.
- WebSocket capabilities, if available.
- API rate limits.
- API latency characteristics.
- Subscription pricing.
- Static IP requirements.
- Deployment options.
- API restrictions and failure scenarios.

Create a capability matrix distinguishing:
1. Supported.
2. Partially supported.
3. Not supported.
4. Requires broker confirmation.

Never infer capabilities from third-party tutorials.

Official starting point:
https://groww.in/trade-api/docs

## RESEARCH MODULE 2: INDIAN REGULATORY REQUIREMENTS

Research the latest applicable SEBI, NSE and BSE retail algorithmic trading regulations as of December 2026.

Investigate:
- Retail API-based algorithmic trading framework.
- Client Direct API requirements.
- Static IP requirements.
- Algo registration and tagging.
- Order-per-second thresholds.
- Broker permissions.
- Self-developed algorithms.
- Tech-savvy investor provisions.
- Hosting requirements.
- Audit trails.
- Algo modifications.
- Applicable exchange circulars.
- Requirements specific to Groww users.

Distinguish clearly between requirements for a personal self-developed algorithm and requirements for third-party algo providers.

Provide official source links, circular numbers, publication dates and implementation dates.

Flag every compliance question requiring written confirmation from Groww.

## RESEARCH MODULE 3: HFT FEASIBILITY

Explain institutional HFT architecture and compare it against our available infrastructure.

Investigate:
- Colocation.
- Kernel bypass.
- FPGA acceleration.
- Direct market access.
- Order book processing.
- Market data feed latency.
- Network latency.
- Exchange matching engine latency.
- Execution queue priority.
- Market-making economics.

Create a realistic comparison between:
A. Institutional HFT.
B. Professional low-latency algorithmic trading.
C. Retail API-based algorithmic trading.

Identify which technologies are genuinely useful for our project and which would be unnecessary.

Do not call a system HFT merely because it executes automated orders quickly.

## RESEARCH MODULE 4: QUANTITATIVE STRATEGIES

Investigate at least these strategy families:

1. Intraday momentum.
2. Opening range breakout.
3. Volume breakout.
4. VWAP-based strategies.
5. Mean reversion.
6. Pairs trading.
7. Statistical arbitrage.
8. Trend following.
9. Volatility breakout.
10. Market microstructure and order-book imbalance.

For every strategy explain:

- Mathematical foundation.
- Market inefficiency being exploited.
- Required market data.
- Signal generation.
- Entry conditions.
- Exit conditions.
- Position sizing.
- Stop-loss logic.
- Trading frequency.
- Expected holding period.
- Transaction cost sensitivity.
- Slippage sensitivity.
- Failure modes.
- Market regimes where it may fail.
- Backtesting methodology.

Do not fabricate profitability statistics.

## RESEARCH MODULE 5: QUANTITATIVE VALIDATION

Design a rigorous strategy validation framework.

Investigate:
- Historical backtesting.
- Walk-forward validation.
- Out-of-sample testing.
- Time-series cross-validation.
- Look-ahead bias.
- Survivorship bias.
- Overfitting.
- Multiple hypothesis testing.
- Transaction costs.
- Market impact.
- Slippage.
- Partial fills.
- Liquidity constraints.
- Regime changes.

Define suitable performance metrics:

- Net returns.
- CAGR.
- Sharpe ratio.
- Sortino ratio.
- Maximum drawdown.
- Calmar ratio.
- Profit factor.
- Win rate.
- Average trade expectancy.
- Turnover.
- Exposure.
- Risk of ruin.

Explain why a high win rate alone does not indicate a profitable strategy.

## RESEARCH MODULE 6: SYSTEM ARCHITECTURE

Design a modular Python-based system containing:

1. Market Data Engine.
2. Instrument Universe Manager.
3. Data Storage Engine.
4. Feature Engineering Engine.
5. Strategy Engine.
6. Signal Validation Engine.
7. Independent Risk Engine.
8. Portfolio Manager.
9. Order Execution Engine.
10. Order Reconciliation Engine.
11. Monitoring and Alerting Engine.
12. Performance Analytics Engine.
13. AI Research Assistant.

Specify responsibilities, interfaces, data flows and failure handling.

The AI assistant must not have unrestricted authority to trade. Deterministic strategy and risk controls must govern execution.

## RESEARCH MODULE 7: RISK MANAGEMENT

Design institutional-quality safeguards appropriate for a retail account.

Cover:
- Maximum capital allocation.
- Maximum position exposure.
- Maximum daily loss.
- Maximum drawdown.
- Stop-loss handling.
- Maximum open positions.
- Order frequency limits.
- Duplicate order prevention.
- Stale data detection.
- API disconnection handling.
- Partial execution handling.
- Unexpected position detection.
- Emergency kill switch.
- Broker reconciliation.
- Credential security.

Explain how the system should behave during network failures, market halts, API outages and abnormal price movements.

## RESEARCH MODULE 8: MAC HARDWARE AND PERFORMANCE

Evaluate what is achievable on a Mac.

Investigate:
- CPU-bound versus I/O-bound workloads.
- Python asynchronous execution.
- Multiprocessing.
- Memory requirements.
- Local databases.
- Redis.
- Network reliability.
- Power interruptions.
- UPS requirements.
- Local versus cloud deployment.

Recommend a practical stack without unnecessary enterprise infrastructure.

## RESEARCH MODULE 9: ECONOMICS AND PROFITABILITY

Build a realistic framework for determining whether a strategy has an actual economic edge.

Account for:
- Brokerage.
- STT.
- GST.
- Exchange transaction charges.
- SEBI charges.
- Stamp duty.
- DP charges where applicable.
- Bid-ask spreads.
- Slippage.
- Market impact.
- Subscription costs.
- Infrastructure costs.
- Taxes and applicable trading treatment.

Explain the difference between gross profit, net trading profit and post-tax profit.

Do not promise returns or invent a target monthly income.

## REQUIRED FINAL DELIVERABLES

Produce:

1. Executive feasibility report.
2. Groww API capability matrix.
3. Indian regulatory compliance report.
4. HFT feasibility assessment.
5. Strategy research comparison.
6. Mathematical strategy specifications.
7. Recommended Python technology stack.
8. Complete system architecture.
9. Risk management specification.
10. Backtesting and validation specification.
11. Development roadmap.
12. Infrastructure and operational cost estimate.
13. Key technical and financial risks.
14. Unanswered questions requiring Groww confirmation.

For every important conclusion, provide supporting sources.

Prioritize official Groww, SEBI, NSE and BSE documentation, peer-reviewed research and credible quantitative finance literature.

Separate verified facts, reasoned estimates and hypotheses.

Our priority is not building the most complicated system. It is discovering whether we can build a technically reliable, compliant and economically viable trading system with a measurable statistical edge.

save prompts as markdown files and also all your analysis.
