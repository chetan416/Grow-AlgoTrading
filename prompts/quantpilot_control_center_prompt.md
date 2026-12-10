# Additional Master Requirement: QuantPilot Control Center Prompt

> Saved verbatim from the QuantPilot Control Center UI/UX, Observability & Dashboard specification.
> Date Captured: 2026-12-10

---

# ADDITIONAL MASTER REQUIREMENT: QUANTPILOT CONTROL CENTER
## Complete Dashboard, Agent Observability, Trading Analytics and UI/UX Architecture

This section extends the existing Personal Quantitative Trading Engine project instructions.

You are additionally responsible for designing and developing the complete user-facing application that provides centralized visibility, operational control, financial analytics and observability for the entire trading system.

The dashboard is not an optional visualization.

It is a core system component.

Its purpose is to allow the project owner to understand what the system is doing, why it is doing it, what actions its agents and services are performing, whether trading operations are safe, and how the portfolio is performing financially.

# 1. PRODUCT VISION

Build a professional personal algorithmic trading operations platform named:

QUANTPILOT CONTROL CENTER

The application should combine:

- Institutional-style trading dashboard.
- AI agent operations console.
- Agent action traceability.
- Portfolio and profitability analytics.
- Quantitative strategy laboratory.
- Risk management console.
- Groww order execution monitoring.
- Infrastructure health monitoring.
- Compliance and audit management.
- Research and reporting workspace.

The interface must prioritize clarity, usability, observability and operational safety.

# 2. UI/UX DESIGN PRINCIPLES

Design a premium financial technology application.

Preferred visual direction:

- Professional dark-mode interface.
- Clean and compact financial dashboard.
- Consistent spacing and typography.
- Clear information hierarchy.
- Restrained use of colors.
- Green for positive financial values.
- Red for negative financial values and critical alerts.
- Amber for warnings.
- Neutral colors for normal information.
- Consistent icons.
- Accessible contrast.
- Responsive layouts.
- Useful loading, empty, error and disconnected states.

Avoid:

- Excessive gradients.
- Decorative animations.
- Overcrowded dashboards.
- Unnecessary cards.
- Fake real-time information.
- Misleading profitability indicators.
- Excessive charts without analytical value.

Financial values must distinguish clearly between gross P&L, realized P&L, unrealized P&L, transaction costs and net P&L.

Every chart must identify its time period, units and data freshness.

# 3. COMPLETE NAVIGATION ARCHITECTURE

Design the application with the following sections.

## MODULE A: EXECUTIVE OVERVIEW

Display:

- Portfolio value.
- Available capital.
- Invested capital.
- Realized P&L.
- Unrealized P&L.
- Net P&L after modeled trading costs.
- Daily returns.
- Cumulative returns.
- Maximum drawdown.
- Open positions.
- Pending orders.
- Active strategies.
- Active agents.
- Overall system health.
- Risk utilization.
- Recent critical events.

Include:

- Equity curve.
- Daily performance chart.
- Portfolio allocation.
- Strategy contribution.
- Recent trades.
- Agent activity summary.
- Important alerts.

Never display fabricated or simulated numbers as real account data.

Clearly distinguish paper trading, live trading and historical backtesting.

## MODULE B: AGENT OPERATIONS CENTER

Create an agent registry.

Each agent or deterministic service must have:

- Unique identifier.
- Name.
- Responsibility.
- Execution type.
- Current status.
- Current task.
- Last heartbeat.
- Last successful execution.
- Last failure.
- Execution duration.
- Tasks completed.
- Tasks failed.
- Retry count.
- Resource consumption.
- Relevant version information.

Support statuses:

- IDLE.
- RUNNING.
- WAITING.
- COMPLETED.
- FAILED.
- PAUSED.
- DISCONNECTED.
- DISABLED.

Proposed logical agents/services:

1. Market Scanner.
2. Market Data Validator.
3. Strategy Evaluator.
4. Signal Generator.
5. Risk Manager.
6. Execution Manager.
7. Portfolio Reconciler.
8. Analytics Engine.
9. Supervisor.

Do not create unnecessary independent AI agents.

Use deterministic Python services for tasks that do not require LLM intelligence.

The dashboard must distinguish AI agents from ordinary background services.

## MODULE C: AGENT ACTION TRACEABILITY

This is a mandatory high-priority requirement.

Every important system action must generate a structured, timestamped event.

Capture:

- Agent or service ID.
- Task ID.
- Trace ID.
- Parent event ID.
- Event type.
- Event timestamp.
- Task status.
- Input references.
- Output summary.
- Tool calls.
- API calls.
- Duration.
- Retry count.
- Error details.
- Related strategy ID.
- Related signal ID.
- Related risk decision.
- Related broker order ID.
- Related trade ID.

Build a complete chronological activity timeline.

Support filtering by:

- Agent.
- Task.
- Trace ID.
- Instrument.
- Strategy.
- Date range.
- Event type.
- Status.
- Order ID.
- Error category.

Allow the user to open an event and inspect its detailed execution information.

Build a trace explorer that can reconstruct an entire workflow from initial market-data observation to final order reconciliation.

Display decision summaries, relevant inputs, rule evaluations and outputs.

Do not expose private LLM chain-of-thought.

Store structured decision evidence rather than hidden model reasoning.

## MODULE D: PORTFOLIO AND PROFITABILITY ANALYTICS

Build a comprehensive financial analytics workspace.

Display:

- Total portfolio value.
- Available cash.
- Invested capital.
- Realized P&L.
- Unrealized P&L.
- Gross P&L.
- Brokerage and applicable transaction charges.
- Net P&L.
- Return percentage.
- Daily P&L.
- Weekly P&L.
- Monthly P&L.
- Cumulative equity curve.
- Drawdown curve.
- Strategy-wise profitability.
- Instrument-wise profitability.
- Trade-wise performance.

Performance metrics:

- Win rate.
- Profit factor.
- Average winning trade.
- Average losing trade.
- Trade expectancy.
- Sharpe ratio.
- Sortino ratio.
- Maximum drawdown.
- Calmar ratio.
- Turnover.
- Exposure.

Display metrics only when sufficient reliable data exists.

Clearly document calculation methodology and distinguish realized from mark-to-market performance.

Account for applicable trading costs and avoid presenting gross returns as net profits.

## MODULE E: MARKET INTELLIGENCE

Include:

- Market overview.
- Instrument watchlists.
- Live market data when available.
- Price charts.
- OHLC data.
- Volume.
- Volatility.
- Technical features.
- Market data freshness.
- Feed connection status.
- Instrument eligibility.

Only display market information actually supported by the broker's APIs or other approved data sources.

## MODULE F: STRATEGY LABORATORY

Display:

- Available strategies.
- Strategy descriptions.
- Strategy versions.
- Strategy configurations.
- Strategy activation status.
- Historical signal history.
- Entry and exit conditions.
- Backtest reports.
- Out-of-sample results.
- Walk-forward results.
- Paper-trading results.
- Strategy degradation indicators.

Include comparison tools.

Allow configuration changes to be versioned and audited.

Do not allow unvalidated strategies to enter live execution.

## MODULE G: RISK MANAGEMENT CENTER

Display:

- Daily loss limit.
- Current daily loss.
- Maximum drawdown threshold.
- Current drawdown.
- Capital allocation.
- Open exposure.
- Position concentration.
- Maximum position limits.
- Risk authorization history.
- Rejected trade history.
- Current lockout status.
- Emergency kill switch.

Every rejected signal must show an understandable explanation of which risk rule rejected it.

The risk engine must remain independent of the frontend.

Dashboard controls must never bypass risk authorization.

Implement an explicit emergency stop control with confirmation and clear operational status.

Define and test the distinction between:

1. Blocking new orders.
2. Cancelling eligible pending orders.
3. Managing existing positions.
4. Emergency position liquidation, if explicitly authorized and legally supported.

Do not automatically liquidate positions merely because a user pauses an agent.

## MODULE H: ORDER AND EXECUTION MONITOR

Display:

- Order history.
- Pending orders.
- Open orders.
- Completed orders.
- Rejected orders.
- Cancelled orders.
- Partial fills.
- Average execution price.
- Slippage.
- Execution duration.
- Broker response.
- Order reconciliation status.

Every order must link to:

- Originating strategy.
- Originating signal.
- Risk decision.
- Execution task.
- Complete trace ID.

Never assume an order is executed simply because the submission API returned successfully.

## MODULE I: SYSTEM HEALTH AND INFRASTRUCTURE

Optimize monitoring for our MacBook Air M4 with 16 GB unified memory.

Display:

- CPU usage.
- Memory pressure.
- RAM consumption.
- Swap usage.
- Process health.
- Application uptime.
- Database health.
- API connectivity.
- Request latency.
- Request error rates.
- Data feed freshness.
- Background task status.
- Disk availability.
- Network connectivity.

Include system alerts for:

- Market feed disconnection.
- Groww API errors.
- Database failure.
- Stale market data.
- Trading engine crash.
- Unexpected order states.
- Memory pressure.
- Repeated task failures.

## MODULE J: AUDIT AND COMPLIANCE

Maintain an append-only audit event history.

Record:

- Configuration changes.
- Risk threshold changes.
- Strategy version changes.
- Agent activation or deactivation.
- Mode changes.
- Manual trading actions.
- Order authorization.
- Order submission.
- Order cancellation.
- Emergency stop actions.
- System startup and shutdown.

Support searchable audit records and exportable reports.

Protect audit integrity and restrict destructive operations.

## MODULE K: CONFIGURATION AND SETTINGS

Provide controlled configuration interfaces for:

- Trading mode.
- Strategy configuration.
- Risk thresholds.
- Agent permissions.
- Instrument watchlists.
- Alert settings.
- Broker connection health.
- Data retention.
- Dashboard preferences.

Configuration changes must be validated, versioned and audited.

Sensitive credentials must never be displayed.

# 4. FRONTEND AND BACKEND ARCHITECTURE

Evaluate the following preferred technology stack.

FRONTEND:

- React.
- TypeScript.
- Vite.
- Tailwind CSS.
- shadcn/ui.
- Recharts for financial analytics.
- TradingView Lightweight Charts for supported market charting.
- TanStack Query.
- WebSockets or Server-Sent Events for live updates.

BACKEND:

- FastAPI.
- Pydantic.
- Python services.
- REST endpoints.
- WebSocket endpoints.
- Structured event processing.

PERSISTENCE:

- SQLite initially.
- PostgreSQL when justified by scale and concurrent workloads.
- Structured logs.
- Persistent agent events.
- Persistent execution records.
- Append-only audit history.

The frontend must not communicate directly with Groww APIs or contain broker credentials.

All broker access must go through the backend trading infrastructure.

The dashboard must remain a separate application process from the execution engine.

A frontend failure must not cause an unsafe trading action or compromise trading-engine recovery.

# 5. AGENT OBSERVABILITY DATA MODEL

Design an explicit event schema.

At minimum, support these conceptual entities:

- Agent.
- Task.
- Workflow.
- Trace.
- Event.
- ToolCall.
- DecisionRecord.
- Strategy.
- Signal.
- RiskDecision.
- Order.
- Trade.
- PortfolioSnapshot.
- SystemMetric.
- AuditEvent.

Implement traceability using correlation identifiers.

A single trading workflow must be reconstructable using a shared trace ID.

Example workflow:

Market observation
    ↓
Market scanner event
    ↓
Strategy evaluation event
    ↓
Signal generation event
    ↓
Risk authorization event
    ↓
Execution request event
    ↓
Groww broker response event
    ↓
Order reconciliation event
    ↓
Trade record
    ↓
Portfolio and P&L update

Ensure event timestamps, ordering, persistence and duplicate-event handling are reliable.

# 6. USER INTERACTION AND CONTROL SAFETY

The UI must support appropriate operational actions.

Examples:

- View agent details.
- Inspect task traces.
- Pause eligible background jobs.
- Resume approved background jobs.
- Enable or disable research strategies.
- Switch to paper trading.
- Review risk decisions.
- Export reports.
- Activate an emergency trading lockout.

For sensitive actions:

- Require explicit confirmation.
- Show the impact.
- Record the operator action.
- Require appropriate authorization.
- Display the result of the backend action.

Live trading activation must not be a casual toggle.

Use explicit safeguards and separate backend authorization.

Never expose a direct unrestricted order-placement control to an AI agent or frontend component.

# 7. REAL-TIME BEHAVIOUR

Implement live dashboard updates using appropriate streaming mechanisms.

Requirements:

- WebSocket reconnection.
- Connection health indicators.
- Event deduplication.
- Event ordering.
- Last-update timestamps.
- Stale data warnings.
- Graceful fallback to polling.
- Dashboard recovery after disconnection.

Do not simulate live updates using random data.

When data is unavailable, show a clearly labeled unavailable or stale state.

# 8. UI/UX DESIGN DELIVERABLES

Before implementing the frontend, prepare:

1. Product Requirements Document.
2. User journey map.
3. Information architecture.
4. Navigation specification.
5. Dashboard wireframes.
6. Individual page specifications.
7. Component hierarchy.
8. Design system.
9. Color and typography specifications.
10. Responsive layout specifications.
11. Loading, empty and error states.
12. User interaction specifications.
13. Accessibility requirements.
14. Frontend/backend API contracts.

Create:

docs/ui-ux/
    PRODUCT_REQUIREMENTS.md
    INFORMATION_ARCHITECTURE.md
    USER_JOURNEYS.md
    WIREFRAMES.md
    DESIGN_SYSTEM.md
    COMPONENT_SPECIFICATION.md
    DASHBOARD_API_CONTRACTS.md
    INTERACTION_SPECIFICATION.md

# 9. DEVELOPMENT MILESTONES

Integrate dashboard development into the main project roadmap.

D1: Dashboard requirements and product design.

D2: Information architecture and wireframes.

D3: Frontend project foundation and design system.

D4: FastAPI dashboard backend.

D5: Agent registry and event observability.

D6: Agent activity timeline and trace explorer.

D7: Portfolio and P&L analytics.

D8: Market intelligence and strategy laboratory.

D9: Risk management interface.

D10: Order execution monitor.

D11: System health and infrastructure monitoring.

D12: Audit and compliance interface.

D13: Real-time updates and failure recovery.

D14: Security, integration and end-to-end testing.

D15: Operational acceptance.

Do not postpone all dashboard development until the entire trading engine is complete.

Build it incrementally alongside the corresponding backend services.

# 10. ACCEPTANCE CRITERIA

The dashboard is not complete merely because the pages render.

It must demonstrate:

1. Every registered agent/service has a visible operational status.
2. Every important task generates a persistent event.
3. A complete trading workflow can be reconstructed from its trace ID.
4. Orders can be traced to originating signals and risk decisions.
5. Portfolio P&L is reconciled against reliable broker/account data.
6. Gross and net performance are distinguished.
7. Stale data is visibly identified.
8. Agent and API failures are observable.
9. Dashboard disconnection does not interrupt safe trading-engine operation.
10. Sensitive configuration is protected.
11. Live trading cannot be enabled by bypassing risk controls.
12. Emergency lockout behaviour is tested.
13. All important operator actions are auditable.
14. The frontend performs acceptably on the MacBook Air M4 with 16 GB RAM.

Use realistic test fixtures and simulated broker responses for development.

Never fabricate live Groww data or profitability.

# 11. YOUR FIRST ACTION FOR THIS ADDENDUM

During M0 research consolidation, include the dashboard and agent observability requirements in the complete system architecture.

Produce:

- UI/UX product specification.
- Dashboard information architecture.
- Agent observability architecture.
- Event and trace data model.
- Dashboard backend architecture.
- Frontend technology evaluation.
- API contract plan.
- Dashboard milestone roadmap.
- MacBook Air M4 resource considerations.

Do not begin dashboard implementation before the relevant specifications and acceptance criteria are reviewed.

The dashboard must evolve alongside the trading engine, not become an isolated visualization project.

FINAL PRODUCT PRINCIPLE:

QuantPilot Control Center must provide complete operational visibility into the trading system.

At any moment, the project owner must be able to answer:

- What is the system doing?
- Which agent or service is doing it?
- Why did it take this action?
- What data and strategy produced the signal?
- Did the risk engine approve it?
- What did Groww do with the order?
- What is the actual financial outcome?
- Is the system healthy?
- Is the portfolio within risk limits?
- Can trading be safely stopped?

If the dashboard cannot answer these questions with reliable evidence, the observability implementation is incomplete.
