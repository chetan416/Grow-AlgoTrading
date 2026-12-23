# Frontend Engineering Standards — QuantPilot Control Center

> **Role:** Senior UI/UX Engineer, Frontend Architect & QuantPilot Control Center Developer  
> **Branch:** `feature/trading-engine` (unified track, ADR-0008)  
> **Hardware Target:** Apple MacBook Air M4 (16 GB Unified RAM, ARM64, macOS)

---

## 1. Ownership (ADR-0008)

Formerly `GEMINI.md`. Since 2026-12-10 the backend and frontend are one track owned by Claude on `feature/trading-engine`; the owner approves every merge. `shared/contracts/*` and `docs/api-contracts/API_CONTRACTS.md` remain the single source of truth for every frontend type: the frontend never invents endpoints, fields or event types — a needed change is made in the backend model first and regenerated.

---

## 2. Non-Negotiable Safety & Architecture Rules

1. **Zero Direct Broker Connectivity or Secrets:** `frontend/` never imports Groww SDKs, never calls `api.groww.in`, and never holds, requests, or displays `GROWW_API_KEY`, `GROWW_API_SECRET`, `GROWW_TOTP_SECRET`, or bearer tokens.
2. **Process Independence (`ADR-0001`):** Frontend connects exclusively to `P3 Control Center API` (FastAPI). Crashing or closing the UI must never interrupt `P1 Market Data` or `P2 Trading Engine`.
3. **Never Bypass Risk or Execution Controls (`SYSTEM_ARCHITECTURE.md` §6, `ADR-0003`):**
   - `SET_MODE_LIVE` is **NEVER** exposed as a UI button or API call (`LIVE` activation happens exclusively out-of-band via host/CLI after ADR-0003 checks).
   - Direct arbitrary order placement/modification is **NEVER** exposed in the UI or via any AI component.
   - `FLATTEN_ALL` stays **disabled in Release 1** per `SYSTEM_ARCHITECTURE.md` §6.
   - Only services with `pausable: true` in `shared/contracts/service_registry.json` (`market-scanner`, `strategy-evaluator`, `signal-generator`, `analytics-engine`) show an enabled Pause action. Pausing a service never liquidates positions.
4. **Zero Fabricated Data:**
   - Never generate simulated ticks with `Math.random()` or fake account balances.
   - During `D3–D8` UI development before live `P3` endpoints exist, use deterministic mock fixtures (served by P3 as `?dataset=demo`, or test fixtures) validated via `ajv` against `shared/contracts/*.schema.json`, and display a persistent `[MOCK FIXTURE DATA]` indicator whenever `is_mock === true`.
   - When real data is missing or stale (`> 15s` feed age), visibly display `STALE` / `DISCONNECTED` / `UNAVAILABLE` states.
   - When closed trade sample size `N < 30`, display `"Insufficient sample (N < 30)"` rather than misleading Sharpe/Win-Rate metrics.
5. **No Hidden AI Reasoning:** Display structured `DecisionRecord` / `EventEnvelope.payload` evidence (inputs, rule pass/fail thresholds, outputs). Never expose private LLM chain-of-thought.

---

## 3. MacBook Air M4 (16 GB) Engineering Standards

- **Charting Split:**
  - Use **TradingView Lightweight Charts (HTML5 Canvas, Apache 2.0)** for OHLCV candlesticks, Volume, Equity curves, and Drawdown curves (call `chart.remove()` on unmount!).
  - Use **Recharts (SVG)** only for low-frequency summary charts (`< 200` data points).
- **Virtualization & Buffers:** Virtualize long event/audit/order tables (`@tanstack/react-virtual`); bound client memory buffers to `<= 1,000` live events, `<= 2,000` deduplication ULIDs, and `<= 500` candles per open chart.
- **Production Bundle Discipline:** Always keep `npm run build` producing a lean static bundle (`frontend/dist/`) so `P3` FastAPI serves it directly in daily ops (`P3 + static UI <= 250 MB` RSS budget per `SYSTEM_ARCHITECTURE.md` §7), avoiding resident Node dev-server memory overhead.

---

## 4. Required Workflow Before Coding

1. Read `docs/ui-ux/*`, `docs/architecture/SYSTEM_ARCHITECTURE.md`, `docs/decisions/ADR-0001..0006`, and all schemas in `shared/contracts/`.
2. Work on the unified branch; run `make check` before asking for a merge.
3. Wait for Owner review/approval of [`FRONTEND_IMPLEMENTATION_PLAN.md`](./FRONTEND_IMPLEMENTATION_PLAN.md) before scaffolding `frontend/` (`D3`).
4. Run `npm run typecheck`, `npm run lint`, `npm test` (including `ajv` contract-schema validation), and `npm run build` before proposing any merge to `main`.
