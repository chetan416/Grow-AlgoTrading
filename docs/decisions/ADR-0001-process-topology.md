# ADR-0001: Modular Monolith with Four Runtime Processes

- **Status:** Accepted (M2, 2026-12-10; owner approval 2026-12-10)
- **Amended by:** [ADR-0014](ADR-0014-paper-cycle-and-p2-jobs.md): P2 runs as two scheduled jobs (evening, morning), not a resident process
- **Supersedes:** the Streamlit monitoring choice in `MAC_INFRASTRUCTURE.md` §3 and `CONSOLIDATED_RESEARCH.md` §9
- **Sources:** CLAUDE.md §4; G07, G08, G15; contradiction C-03; owner's QuantPilot parallel-development plan

## Context

CLAUDE.md proposes three processes (market data, trading engine, monitoring) and Streamlit for monitoring. Gemini's research proposes one asyncio process. The owner has since assigned the user interface to a separate track: the **QuantPilot Control Center**, a React/TypeScript frontend built by Gemini against backend contracts owned by Claude, with a FastAPI backend.

## Decision

One Python codebase (`src/growalgo`), one virtual environment, run as separate OS processes:

| Process | Role | Writes to | Reads from |
| :--- | :--- | :--- | :--- |
| **P1 Market Data Service** | Acquire, validate, normalise, persist market data | `market.db`, Parquet lake | — |
| **P2 Trading Engine** | Features → strategy → signal validation → portfolio → **risk** → execution → reconciliation | `trading.db` | `market.db`, Parquet, `control.db` |
| **P3 Control Center API** (FastAPI) | Read-only views for the frontend; accepts **operator commands** and records them | `control.db` only | `market.db`, `trading.db` (read-only connections) |
| **Frontend** (Gemini track) | React app served as static files by P3 in production; Vite dev server only during development | nothing | P3 HTTP/WebSocket API only |

Batch jobs (historical loads, backtests, backups) run on demand and are not resident.

## Consequences

- A frontend or P3 crash cannot block, corrupt or command the trading engine; P2 only *reads* operator commands from `control.db` and applies its own risk rules to them.
- The frontend never talks to Groww and never holds credentials; P3 holds none either.
- Streamlit is no longer planned. If the owner wants a quick internal view before the frontend exists, a tiny read-only CLI report is the fallback, not a second UI stack.
- Memory: P3 + static frontend ≈ 150–250 MB [EST]; the Vite dev server (Node) costs ~300–600 MB [EST] and runs only during frontend development.
- Hand-off P1 → P2 through SQLite adds ~0.1–1 s latency — irrelevant for ≥ 15-minute and daily strategies (owner decision).
