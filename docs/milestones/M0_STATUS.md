# M0 — Research Discovery and Consolidation: Status

> **Date:** 2026-12-10 · **Status:** Deliverables drafted — **awaiting owner review and approval**
> **Next milestone:** M1 (Mac environment inspection and development setup) — **not started; requires explicit approval.**

## 1. What M0 Did

- Discovered all research: 15 Gemini reports (`research/gemini/`), 3 prompts (`prompts/`), README, CLAUDE.md. No PDFs or other formats exist. No code exists.
- Read every document in full; recomputed every arithmetic table in G10 and G12.
- Spot-checked key claims against official Groww docs, the NSE circular NSE/INSP/77559, and Budget 2026 STT sources.
- Inspected the MacBook Air with read-only commands.
- Wrote five documents (below).

**Not done (by design):** no dependencies installed, no system settings changed, no files deleted, no broker connection, no orders, no Git initialisation, no edits to Gemini files.

## 2. Deliverables

| Document | Purpose |
| :--- | :--- |
| [docs/research/RESEARCH_INVENTORY.md](../research/RESEARCH_INVENTORY.md) | Per-document inventory (G01–G15, P1–P3) |
| [docs/research/CONSOLIDATED_RESEARCH.md](../research/CONSOLIDATED_RESEARCH.md) | Classified findings, 17 contradictions with resolutions, added risks, open questions |
| [docs/research/RESEARCH_TO_IMPLEMENTATION_MATRIX.md](../research/RESEARCH_TO_IMPLEMENTATION_MATRIX.md) | 62 traced items: finding → component → milestone → validation → acceptance |
| [docs/architecture/MAC_INFRASTRUCTURE.md](../architecture/MAC_INFRASTRUCTURE.md) | Proposed three-process architecture and resource budgets for the M4 Air |
| this file | Status, decisions needed, acceptance checklist |

## 3. Decisions Needed From the Owner

| # | Decision | Recommendation |
| :-- | :--- | :--- |
| D1 | Approve three-process architecture with SQLite WAL hand-off (C-03) | Approve |
| D2 | Dataframe policy (C-04) | NumPy for numerical kernels; pandas allowed; Polars + DuckDB + Parquet for the historical data lake |
| D3 | Free ≥ 40 GB of disk before M1 (C-13) | Required — M1 is blocked until this is done |
| D4 | Background services (Redis, Ollama, Docker Desktop) | Stop during trading/research sessions at minimum |
| D5 | Turn off automatic macOS update installs | Yes |
| D6 | Python runtime | uv-managed CPython 3.12 (latest patch, arm64) |
| D7 | First strategy family for M7 | Tier 1A daily trend following or volatility breakout |
| D8 | Capital range, max acceptable loss, segments in scope | Owner input; CNC-only for the first live strategy |
| D9 | Send Groww questions Q1–Q21 now (in parallel with M1–M3) | Yes — answers are needed long before M13 |

### 3.1 Owner responses (2026-12-10)

| # | Response |
| :-- | :--- |
| D1, D2, D6, D7 | Accepted as recommended ("okay proceed"). |
| D3 | **Done.** Freed ~44 GB: Docker Desktop VM disk (20 GB), Ollama models (13.9 GB), npm cache (4.5 GB), pip cache (3.3 GB), Apple Python bytecode cache (1.1 GB), Notion updater/node-gyp caches, Homebrew cleanup. **Data volume now 46 GiB free.** Browser and AI-app caches (Chrome, Brave, Gemini, ChatGPT/Codex/Atlas, Claude, Antigravity), npx, Playwright and Puppeteer caches were deliberately kept. |
| Horizon | **≥ 15-minute bars or longer**; multi-day holds acceptable. HFT ruled out. |
| Groww tier | **Stay on the free Groww API tier** until the prototype proves itself; subscribe to the paid data plan later. |
| Rollout | Research/backtest → **paper trading** → real-money live, strictly in that order. |
| D4, D5, D8, D9 | Still open (see M1 status). |

**Consequence of the free tier (new constraint, see CONSOLIDATED_RESEARCH C-18):** the free tier provides order, portfolio and margin APIs but **no live quotes and no historical candles**. Until the owner subscribes, all market data must come from free official sources (e.g. NSE end-of-day bhavcopy archives), and the first strategy must work on **daily bars**. Intraday (15-minute) paper trading and the intraday-depth probe (T-22) wait for the paid plan.

## 4. M0 Acceptance Checklist

| # | Criterion | Status |
| :-- | :--- | :---: |
| 1 | All research files discovered without assuming names or paths | ✅ |
| 2 | Every Gemini document read in full | ✅ |
| 3 | `RESEARCH_INVENTORY.md` records location, topic, conclusions, recommendations, assumptions, regulatory points, open questions, implications for each document | ✅ |
| 4 | Conclusions classified with the seven CLAUDE.md labels | ✅ |
| 5 | Key claims checked against official Groww/NSE sources | ✅ (spot-check; full circular verification assigned to M13) |
| 6 | Contradictions identified, both positions explained, evidence examined, resolution recommended, residual uncertainty documented | ✅ (C-01 … C-17) |
| 7 | No conflicting research silently discarded | ✅ |
| 8 | `CONSOLIDATED_RESEARCH.md` covers API, regulation, HFT limits, strategy, backtesting, risk, hardware, stack, finance, open questions, with source traceability | ✅ |
| 9 | `RESEARCH_TO_IMPLEMENTATION_MATRIX.md` maps findings to component, requirement, milestone, validation, acceptance, source, status | ✅ |
| 10 | Mac inspected (CPU, RAM, disk, Python, uv, power, thermal, security) | ✅ |
| 11 | Realistic Mac architecture proposed | ✅ |
| 12 | Unresolved technical and regulatory questions listed | ✅ (Groww Q1–Q21, owner, CA) |
| 13 | No installs, setting changes, broker connections or orders | ✅ |
| 14 | **Owner has reviewed and approved the M0 deliverables** | ✅ 2026-12-10 ("okay proceed") |
| 15 | **Owner decisions D1–D9 recorded** | ✅ partially (D1–D3, D6, D7 + horizon, tier, rollout); D4, D5, D8, D9 open |

## 5. Known Limitations of M0

- Circular numbers in G03 other than NSE/INSP/77559 were not individually verified.
- NSE/BSE fee rates and Groww brokerage/DP rates in G12 were not verified against the primary schedules (assigned to M8, T-34).
- No authenticated Groww calls were made, so intraday depth (C-01), feed cadence and latency remain unmeasured.
- Tax section references need a Chartered Accountant (C-10).
- The README and Gemini cross-links point to a non-existent `deliverables/` folder; to be fixed in M2.
