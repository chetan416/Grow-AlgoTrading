# Frontend Implementation Plan: QuantPilot Control Center (`frontend/`)

> **Reconciled 2026-12-10 (ADR-0008):** imported into the unified repository and aligned with `API_CONTRACTS.md` R1–R10, the M3 domain types and `shared/contracts/*`. Where this document and those disagree, those win.
> **Superseded details:** the separate `VITE_DATA_SOURCE=mock` adapter is replaced by the real P3 server plus its labelled demo dataset (ADR-0009); fixtures exist only in tests.

> **Milestone Alignment:** D1–D2 Complete (`docs/ui-ux/*`) • Ready for D3–D4 upon Owner Review  
> **Track Owner:** Claude — unified backend + frontend track on `feature/trading-engine` (ADR-0008)  
> **Upstream Dependencies Audited:** `ADR-0001..0006`, `SYSTEM_ARCHITECTURE.md` §5–§7, `shared/contracts/event_envelope.schema.json`, `event_catalogue.json`, `service_descriptor.schema.json`, `service_registry.json`.

---

## 1. Repository & Ownership Alignment

Per [`ADR-0008`](../decisions/ADR-0008-unified-ownership.md), the Python core, `P3` FastAPI (`src/growalgo/controlcenter/`) and the React/TypeScript frontend (`frontend/`) are one track on `feature/trading-engine`; `ADR-0005`'s directory layout still applies.

### Planned `frontend/` Directory Layout (Do Not Scaffold Until D3 Approval)
```text
frontend/
├── package.json                  # React 18+, TS, Vite, Tailwind, shadcn/ui, TanStack Query, lightweight-charts, Recharts
├── tsconfig.json                 # strict: true, noUncheckedIndexedAccess: true
├── vite.config.ts                # Builds static dist/ bundle served by P3 FastAPI in ops; proxies /api & /ws in dev
├── index.html
├── src/
│   ├── contracts/                # Generated / strictly typed mirrors of shared/contracts/*.schema.json
│   │   ├── eventEnvelope.ts      # EventEnvelope, EntityRefs, ErrorInfo, EventType (35), Outcome, TradingMode
│   │   └── serviceRegistry.ts    # ServiceDescriptor, ServiceKind, ServiceStatus (8)
│   ├── adapters/
│   │   ├── client.ts             # Transport interface (REST + WebSocket + polling fallback)
│   │   └── api.ts                # P3 client; validates responses with ajv; demo data comes from P3 (?dataset=demo, is_mock: true)
│   ├── telemetry/
│   │   ├── streamProvider.tsx    # Single WS /ws/stream manager, ULID event_id deduplication, (occurred_at, source, sequence) sort
│   │   └── queryClient.ts        # TanStack Query v5 with polling fallback on WS drop
│   ├── components/
│   │   ├── shell/                # TopCommandBar, LeftNavigationRail, GlobalTraceDrawer, CommandPalette (⌘K), EmergencyStopModal
│   │   └── shared/               # MoneyValue, PnLBreakdownCard, FreshnessBadge, AgentStatusBadge, TraceLink, LightweightEquityChart, LightweightCandleChart, RechartsSummaryChart
│   ├── pages/                    # Modules A through K (lazy-loaded route chunks)
│   │   ├── OverviewPage.tsx      # Module A
│   │   ├── AgentsPage.tsx        # Module B
│   │   ├── TracesPage.tsx        # Module C (+ TraceExplorer view)
│   │   ├── AnalyticsPage.tsx     # Module D
│   │   ├── MarketsPage.tsx       # Module E
│   │   ├── StrategiesPage.tsx    # Module F
│   │   ├── RiskPage.tsx          # Module G
│   │   ├── OrdersPage.tsx        # Module H
│   │   ├── HealthPage.tsx        # Module I
│   │   ├── AuditPage.tsx         # Module J
│   │   └── SettingsPage.tsx      # Module K
│   └── main.tsx
└── tests/
    ├── unit/                     # Deduplication, (occurred_at, source, sequence) ordering, MoneyValue INR math, N<30 guards
    ├── integration/              # Mock-vs-contract schema validation (Ajv against shared/contracts/*.schema.json)
    └── e2e/                      # Playwright smoke & AC-01..AC-14 acceptance suite
```

---

## 2. Contract Consumption & Zero-Drift Rules

1. **Automated Type & Fixture Validation:** Every mock fixture and API parser in `frontend/` validates against Claude's exported `shared/contracts/event_envelope.schema.json` and `service_descriptor.schema.json` using JSON Schema validation (`ajv`) in `Vitest` CI! If Claude bumps `schema_version` or adds an `EventType`, `npm test` immediately surfaces contract drift.
2. **Strict Demo Labeling:** Data not produced by the engine is served only by P3's demo dataset (`?dataset=demo`, `meta.is_mock: true`) or by test fixtures. Whenever `is_mock === true`, the `TopCommandBar` shows a persistent amber `DEMO DATA — NOT FROM THE ENGINE` pill so demo data can never be mistaken for live broker data.
3. **Prohibited UI Capabilities (`SYSTEM_ARCHITECTURE.md` §6 & `ADR-0003`):**
   - Zero UI controls or client calls for `SET_MODE_LIVE` (Settings shows read-only host/CLI instructions).
   - Zero UI endpoints or buttons for direct broker order placement.
   - `FLATTEN_ALL` rendered strictly as `Disabled in Release 1` inside Emergency Stop modal.
   - Pause disabled (`403`-aligned) for all `pausable: false` services in `service_registry.json`.

---

## 3. Staged Build Sequence (D3–D15)

| Step | Scope | Depends On | Verification Gate |
| :--- | :--- | :--- | :--- |
| **D3** | Scaffold `frontend/` (Vite + TS + Tailwind + shadcn/ui dark theme), `AppShell`, `TopCommandBar`, `NavRail`, shared primitives (`MoneyValue`, `FreshnessBadge`, `AgentStatusBadge`). | Owner review of `docs/ui-ux/*` | `tsc --noEmit`, build `dist/`, Storybook/Vitest component tests pass. |
| **D4** | Wire `api.ts` (ajv-validated) to the real `P3` endpoints: health, system status, services, settings, events, traces, WebSocket. | M3 + P3 slice (ADR-0009) | `ajv` validates every response against `shared/contracts/*.json`. |
| **D5–D6** | Build **Module B (`AgentsPage`)** & **Module C (`TracesPage` + `GlobalTraceDrawer`)** with `@tanstack/react-virtual` & `(occurred_at, source, sequence)` ordering. | `event_envelope` + `service_registry` | `10,000`-event virtual scroll at 60 FPS; full ULID trace reconstruction works (`AC-01..AC-03`). |
| **D7** | Build **Module A (`OverviewPage`)** & **Module D (`AnalyticsPage`)** using Canvas `lightweight-charts` & `RechartsSummaryChart`. | `P3` analytics read models | Gross/Costs/Net separated; `N < 30` statistical guard verified (`AC-05`, `AC-06`). |
| **D8** | Build **Module E (`MarketsPage`)** & **Module F (`StrategyLabPage`)**. | Claude M4 / M7–M8 | Stale feed banner triggers at `> 15s`; unvalidated strategies blocked (`AC-07`, `AC-11`). |
| **D9–D10** | Build **Module G (`RiskPage` + `EmergencyStopModal`)** & **Module H (`OrdersPage`)**. | Claude M9 / M10 / M12 | `order_ref` 8–20 alnum + full trace links + confirmed lockout tests (`AC-04`, `AC-12`). |
| **D11–D12** | Build **Module I (`HealthPage` M4)**, **Module J (`AuditPage`)**, **Module K (`SettingsPage`)**. | Claude M11 / M13 | Zero secrets or masked suffixes in DOM/network; boolean `configured` status only (`R7`), read-only until M11 (`R10`), `AC-10`/`AC-13` verified. |
| **D13–D15** | WebSocket ULID deduplication, polling fallback, `P3` static serving memory test (`<= 250 MB`), Playwright E2E acceptance (`AC-01..AC-14`). | Integrated `P1+P2+P3` | All 14 acceptance criteria green on MacBook Air M4. |

---

## 4. MacBook Air M4 (16 GB) Build & Runtime Rules

- **Production / Daily Ops Mode:** Run `npm run build` once -> copy/serve `frontend/dist/` directly via Claude's `P3` FastAPI static mount (`<= 250 MB` combined RSS, zero Node process running during market hours).
- **Canvas Memory Cleanup:** Every `lightweight-charts` React wrapper must invoke `chart.remove()` in its `useEffect` cleanup and cap visible candles (`<= 500`) and live WS events (`<= 1,000` in client memory, `2,000` ULIDs in dedup `Set`) to prevent Safari/Chrome tab bloat.
- **Dev Server Discipline:** Only run `vite dev` during active UI coding; shut down `node` cleanly before running multi-core CPCV backtests on the fanless M4 Air.
