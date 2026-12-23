# System Architecture

> **Milestone:** M2 · **Prepared:** 2026-12-10 · **Status:** Proposed — owner approval pending
> **Decisions:** [ADR-0001](../decisions/ADR-0001-process-topology.md) … [ADR-0006](../decisions/ADR-0006-numerical-stack.md)
> **Related:** [DATA_FLOW.md](./DATA_FLOW.md) · [API_CONTRACTS.md](../api-contracts/API_CONTRACTS.md) · [SECURITY_REQUIREMENTS.md](./SECURITY_REQUIREMENTS.md) · [MAC_INFRASTRUCTURE.md](./MAC_INFRASTRUCTURE.md) · [PARALLEL_DEVELOPMENT_PROTOCOL.md](./PARALLEL_DEVELOPMENT_PROTOCOL.md)

---

## 1. Architectural Style

A **modular monolith**: one Python package (`growalgo`), one environment, several OS processes (ADR-0001). Modules talk through typed contracts (Pydantic models and Python `Protocol`s), never through each other's internals. The design optimises, in order: capital protection, correctness, compliance, data integrity, execution reliability, reproducibility (CLAUDE.md, final principle).

Three rules hold everywhere:
1. **Strategy proposes, risk authorises, execution obeys.** No path from a strategy or the UI to the broker bypasses the risk engine.
2. **Fail closed.** Missing, stale or contradictory information blocks new exposure.
3. **Everything important leaves evidence.** Each step emits an immutable, correlated event (ADR-0002).

---

## 2. Module Map

Modules 1–19 are from CLAUDE.md §5. "Process" says where the module runs (P1 market data, P2 trading engine, P3 Control Center API, B batch, — offline).

| # | Module | Package | Process | Milestone | Depends on |
| :-- | :--- | :--- | :---: | :---: | :--- |
| 1 | Configuration & Secrets | `growalgo.config`, `growalgo.security` | all | M2 | — |
| 2 | Groww Broker Integration | `growalgo.broker` (`port`, `groww`, `fake`) | P1, P2 | M3 | 1 |
| 3 | Instrument Universe Manager | `growalgo.universe` | P1, B | M4 | 1, 4, 5 |
| 4 | Market Data Engine | `growalgo.marketdata` | P1 | M4 | 1, 2, 6 |
| 5 | Historical Data Storage | `growalgo.storage` | all | M5 | 1 |
| 6 | Data Validation | `growalgo.validation` | P1, B | M4 | — |
| 7 | Feature Engineering | `growalgo.features` | P2, B | M6 | — (NumPy only) |
| 8 | Quantitative Strategy Framework (TF-1, VB-1; [ADR-0012](../decisions/ADR-0012-multi-strategy-allocation.md)) | `growalgo.strategies` | P2, B | M7 | 7 |
| 9 | Signal Generation | `growalgo.strategies` (output: `Signal`) | P2, B | M7 | 8 |
| 10 | Signal Validation | `growalgo.signals` | P2, B | M7 | 7 |
| 11 | Portfolio Management (shared allocation in M7, ADR-0012; rest M9) | `growalgo.portfolio` | P2, B | M7 / M9 | 8 |
| 12 | Independent Risk Management | `growalgo.risk` | P2, B | M9 | 11 |
| 13 | Order Execution | `growalgo.execution` | P2 | M12 | 2, 12 |
| 14 | Order Reconciliation | `growalgo.reconciliation` | P2 | M12 | 2, 5 |
| 15 | Backtesting Engine | `growalgo.backtest` | B | M8 | 7–12, 5 |
| 16 | Paper Trading Simulator | `growalgo.paper` | P2 | M10 | 2 (`fake`), 13 |
| 17 | Monitoring & Alerting | `growalgo.monitoring` + `growalgo.controlcenter` | P3 | M11 | 5 |
| 18 | Performance Analytics | `growalgo.analytics` | B, P3 | M8 / M11 | 5 |
| 19 | AI Research Assistant | *(no package — offline process only)* | — | — | read-only exports |
| 20 | IPO Intelligence & Listing Opportunity Analyzer *(future)* | `growalgo.ipo` *(planned)* | B | M16 | 5; research only, no execution path ([IPO_INTELLIGENCE.md](./IPO_INTELLIGENCE.md)) |
| — | Observability (events, IDs) | `growalgo.observability` | all | M2 | — |
| — | Host checks | `growalgo.system` | all | M1 | — |

The research's 13 engines (G08) map onto this table; modules 1, 2, 5, 6, 9, 15 and 16 make explicit what G08 left implicit.

---

## 3. Dependency Layers

```
 Layer 4  entrypoints:   services (P1/P2/P3 main), tools, controlcenter API
 Layer 3  adapters:      broker.groww, broker.fake, storage, marketdata, paper, execution, reconciliation
 Layer 2  domain logic:  features, strategies, signals, portfolio, risk, backtest, analytics
 Layer 1  foundations:   domain (types), observability, config, security, system
```

- A layer may import only from layers **below** it.
- **Layer 2 must not import Layer 3 or any network/credential library** (`httpx`, `growwapi`, `keyring`, `growalgo.broker.groww`). This makes strategy, risk and backtest code deterministic and identical in research, paper and live (no train/serve skew). Enforced by `tests/test_architecture.py`.
- `growalgo.risk` must not import `growalgo.strategies` (independence of risk from strategy logic, CLAUDE.md §8).
- `growalgo.controlcenter` (P3) must not import `growalgo.execution`, `growalgo.broker` or `growalgo.security.secrets` — the UI backend can neither trade nor read credentials.

---

## 4. Process Topology (ADR-0001)

```mermaid
flowchart LR
    subgraph P1["P1 Market Data Service"]
        MD["marketdata + validation + universe"]
    end
    subgraph P2["P2 Trading Engine"]
        F["features"] --> S["strategies"] --> SV["signals"] --> PM["portfolio"] --> R["risk"] --> X["execution (paper | live)"]
        RC["reconciliation"]
    end
    subgraph P3["P3 Control Center API (FastAPI)"]
        API["read models + operator commands"]
    end
    FE["Frontend (React, Gemini track)"]
    MDB[("market.db")]
    TDB[("trading.db")]
    CDB[("control.db")]
    PQ[("Parquet")]
    SRC["Free daily data (NSE EOD) now · Groww data after subscription"]
    BRK["Groww order/portfolio APIs (LIVE only)"]

    SRC --> MD --> MDB
    MD --> PQ
    MDB --> F
    PQ --> F
    CDB --> R
    X --> TDB
    RC --> TDB
    X -->|LIVE| BRK
    BRK --> RC
    MDB -.read-only.-> API
    TDB -.read-only.-> API
    API --> CDB
    FE <--> API
```

| Mode | P1 | P2 | P3 + frontend |
| :--- | :--- | :--- | :--- |
| RESEARCH | batch loaders only | not running (backtests run as batch jobs) | optional: shows backtest results |
| PAPER | running | paper execution via `broker.fake` + cost model | running |
| LIVE | running | Groww execution, only after the ADR-0003 guard | running |

---

## 5. Observability: Services Shown in the Control Center

The Control Center prompt proposes nine "agents". In this architecture **all nine are deterministic Python services**, not LLM agents; the registry marks them `kind = SERVICE`. The only AI component is the offline research assistant, which has no runtime presence and therefore no registry entry with execution rights.

| Service ID | Name (Control Center) | Module(s) | Process |
| :--- | :--- | :--- | :---: |
| `market-scanner` | Market Scanner | universe, marketdata | P1 |
| `data-validator` | Market Data Validator | validation | P1 |
| `strategy-evaluator` | Strategy Evaluator | features, strategies | P2 |
| `signal-generator` | Signal Generator | strategies → signals | P2 |
| `risk-manager` | Risk Manager | risk | P2 |
| `execution-manager` | Execution Manager | execution, paper | P2 |
| `portfolio-reconciler` | Portfolio Reconciler | reconciliation, portfolio | P2 |
| `analytics-engine` | Analytics Engine | analytics | B / P3 |
| `supervisor` | Supervisor | heartbeats, preflight, kill-switch watcher | P2 (+ launchd) |

Each service writes heartbeat and task events (ADR-0002). Statuses follow the Control Center list: `IDLE, RUNNING, WAITING, COMPLETED, FAILED, PAUSED, DISCONNECTED, DISABLED`.

---

## 6. Operator Commands (Control Center → engine)

Commands are **requests**, not actions. P3 validates and records them in `control.db` with an audit event; P2 reads them and decides.

| Command | Effect in P2 | Allowed from UI |
| :--- | :--- | :---: |
| `LOCKOUT_NEW_ENTRIES` | Block new orders (REDUCE_ONLY) | Yes (confirmation) |
| `CANCEL_PENDING_ENTRIES` | Cancel open entry orders; stops untouched | Yes (confirmation) |
| `RESUME` | Lift operator lockout; automatic risk lockouts still apply | Yes (confirmation) |
| `SET_MODE_PAPER` | Switch to PAPER at next safe point | Yes |
| `FLATTEN_ALL` | Emergency liquidation of **system-owned** positions | Not in the first release; requires explicit owner decision (Control Center prompt §G, G09 #12) |
| `SET_MODE_LIVE` | — | **Never** (ADR-0003) |
| Place / modify an arbitrary order | — | **Never** |

Pausing a service never liquidates positions.

---

## 7. Non-Functional Targets (MacBook Air M4, 16 GB)

| Item | Target |
| :--- | :--- |
| P1 RSS | ≤ 300 MB |
| P2 RSS | ≤ 1 GB peak per paper job, for seconds (ADR-0014 as amended 2026-12-23; was 600 MB for a resident P2) |
| P3 RSS (+ static frontend) | ≤ 250 MB |
| Batch job memory | ≤ configured cap (default 2 GB) |
| Feed staleness → entry block | ≤ 15 s in market hours |
| Kill switch → entries blocked | ≤ 2 s |
| Restart → trading resumes | only after boot reconciliation succeeds |
| Free disk to start PAPER/LIVE | ≥ 10 GiB (preflight) |
