# Data Flow

> **Milestone:** M2 · **Prepared:** 2026-12-10 · **Status:** Proposed
> **Context:** free Groww tier → daily bars from free official sources first (C-18); paper trading before live.

---

## 1. One Trading Workflow, One `trace_id`

A **trace** is one decision path from a market observation to its financial outcome. The first service that starts the path creates the `trace_id`; every later step copies it and sets `parent_event_id` to the event it reacted to.

```mermaid
sequenceDiagram
    participant P1 as P1 market-scanner / data-validator
    participant SE as P2 strategy-evaluator
    participant SG as P2 signal-generator
    participant RM as P2 risk-manager
    participant EX as P2 execution-manager
    participant BR as Broker (fake in PAPER, Groww in LIVE)
    participant RC as P2 portfolio-reconciler

    P1->>P1: BAR_CLOSED (validated daily bar) — new trace_id T
    P1-->>SE: bar visible in market.db
    SE->>SE: FEATURES_COMPUTED (T, parent=BAR_CLOSED)
    SE->>SG: STRATEGY_EVALUATED (T, rule results)
    SG->>RM: SIGNAL_GENERATED (T, signal_id)
    RM->>RM: SIGNAL_VALIDATED / SIGNAL_REJECTED
    RM->>EX: RISK_APPROVED (T, risk_decision_id) or RISK_REJECTED (rule, reason)
    EX->>EX: ORDER_INTENT_PERSISTED (T, order_ref) — before any network call
    EX->>BR: ORDER_SUBMITTED (T, order_ref)
    BR-->>EX: BROKER_RESPONSE (T, broker_order_id | error)
    BR-->>RC: order / fill updates
    RC->>RC: ORDER_RECONCILED (T, status, filled_qty)
    RC->>RC: TRADE_RECORDED (T, trade_id)
    RC->>RC: PORTFOLIO_UPDATED (T, snapshot ref)
```

A rejected signal ends the trace at `RISK_REJECTED` with the rule ID and a human-readable reason (Control Center Module G requirement).

**Rule:** `ORDER_SUBMITTED` without `BROKER_RESPONSE` within the timeout becomes `ORDER_UNKNOWN` → reconciliation by `order_ref` before anything else happens (never a blind retry; G08 Engine 9).

---

## 2. Event Types (initial catalogue)

| Category | Types |
| :--- | :--- |
| `MARKET_DATA` | `DATA_FETCHED`, `BAR_CLOSED`, `DATA_REJECTED`, `FEED_STALE`, `FEED_RECOVERED`, `UNIVERSE_REFRESHED` |
| `STRATEGY` | `FEATURES_COMPUTED`, `STRATEGY_EVALUATED`, `SIGNAL_GENERATED` |
| `RISK` | `SIGNAL_VALIDATED`, `SIGNAL_REJECTED`, `RISK_APPROVED`, `RISK_REJECTED`, `LOCKOUT_ENTERED`, `LOCKOUT_CLEARED` |
| `EXECUTION` | `ORDER_INTENT_PERSISTED`, `ORDER_SUBMITTED`, `BROKER_RESPONSE`, `ORDER_UNKNOWN`, `ORDER_CANCELLED` |
| `RECONCILIATION` | `ORDER_RECONCILED`, `TRADE_RECORDED`, `POSITION_MISMATCH`, `PORTFOLIO_UPDATED` |
| `SYSTEM` | `SERVICE_STARTED`, `SERVICE_STOPPED`, `HEARTBEAT`, `PREFLIGHT_FAILED`, `TASK_STARTED`, `TASK_COMPLETED`, `TASK_FAILED` |
| `AUDIT` | `OPERATOR_COMMAND`, `CONFIG_CHANGED`, `MODE_CHANGED`, `STRATEGY_VERSION_CHANGED` |

The catalogue is code (`growalgo.observability.events.EventType`) and is exported to the shared JSON Schema, so the frontend and backend cannot disagree on names.

---

## 3. Daily Lifecycle (daily-bar strategy, free tier, PAPER) — IST

| Time | Step | Service |
| :--- | :--- | :--- |
| 08:30 | Preflight (arch, disk, swap); load configuration; heartbeat starts | supervisor |
| 08:35 | Boot reconciliation of paper ledger (and broker state in LIVE) | portfolio-reconciler |
| 09:15–15:30 | No intraday data on the free tier; P2 idle except heartbeats; operator commands honoured | all |
| ~18:30–20:00 | End-of-day data published by the exchange → download, validate, store | market-scanner, data-validator |
| after load | Features → strategies → signals → risk → **paper orders queued for next session open** | P2 services |
| next 09:15 | Paper fills simulated at next-session open with full cost model | execution-manager (paper) |
| 16:00 | Backups (`VACUUM INTO` + integrity check) | supervisor (batch) |

Daily-bar signals therefore execute at the **next open**, which is exactly the causal rule required by G10 §3.1 (signal at *t* close → execution at *t+1*). The exact publication time and terms of use of the free data source are confirmed in M4/M5 (T-01a).

After the paid plan is active, intraday (≥ 15-minute) bars from Groww follow the same path; only P1's source changes.

---

## 4. Data Stores and Ownership

| Store | Writer | Contents |
| :--- | :--- | :--- |
| Parquet lake | batch loaders (P1 code) | Daily (later intraday) OHLCV, corporate actions, instrument history |
| `market.db` | P1 | Latest bars, universe snapshot, feed health, P1 events |
| `trading.db` | P2 | Signals, risk decisions, order intents, orders, fills, positions, paper ledger, P2 events, audit events from P2 |
| `control.db` | P3 | Operator commands, configuration change requests, P3 audit events |
| Logs (`logs/`) | each process | Redacted JSON logs; not a source of truth |
