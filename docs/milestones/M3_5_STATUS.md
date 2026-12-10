# M3.5 — Control Center vertical slice (D3–D4)

> **Status:** Built — awaiting owner browser walkthrough and approval · **Branch:** `feature/trading-engine` · **Decisions:** ADR-0008 (Accepted), ADR-0009 (Proposed)

## 1. Objective

Give the owner a working, browser-testable Control Center now: a P3 service with real data from what exists today (M1 preflight, M2 contracts and registry, M3 settings), and a React UI that will grow with each milestone. No invented numbers; anything the engine has not built yet is shown as unknown or "available from Mx".

## 2. What was built

| Area | Files | Notes |
|---|---|---|
| P3 service | `src/growalgo/controlcenter/app.py`, `__main__.py` | FastAPI on 127.0.0.1; serves `frontend/dist`; `quantpilot` console script |
| Local security | `controlcenter/security.py` | Host allowlist, per-run token, Origin check, CSP (ADR-0009) |
| Response contracts | `controlcenter/schemas.py`, `contract_export.py`, `shared/contracts/api/*.schema.json` | 13 schemas; drift test |
| Audit store | `src/growalgo/storage/control_db.py` | WAL, 0600, append-only triggers, persistent `stream_seq` |
| Telemetry | `controlcenter/telemetry.py`, `session.py` | sysctl memory pressure, swap, disk, RSS vs budgets; NSE session phase (no holiday calendar yet) |
| Demo dataset | `controlcenter/demo.py` | 14 labelled events: one approved and one risk-rejected trace for fictional `DEMO_STOCK` |
| Contract change | `observability/events.py` | `ErrorInfo.retryable` (decision A) |
| LIVE readiness | `config/settings.py::live_readiness` | Read-only checklist; LIVE still only via host config (ADR-0003) |
| Frontend | `frontend/` | React 19, TypeScript 6.0 strict, Vite 8, Tailwind 4, Radix dialogs, TanStack Query/Virtual |
| UI pages | B Agents, C Traces & Events (+ trace view), I System Health, K Settings | A, D–H, J show "available from Mx" |
| Shell | Top bar (mode, IST clock, session, lockout, process pills, RAM pressure, STOP TRADING), nav rail A–K (`[` collapses) | |
| Emergency stop | `EmergencyStopModal.tsx` | Tiers 1–3 record commands with a reason; tier 4 (flatten all) shown disabled (R8) |
| Tooling | `Makefile`, `tools/smoke_p3.py`, `.github/workflows/ci.yml` | CI file written, not pushed (decision C) |

## 3. Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | `make run` opens a working UI at http://127.0.0.1:8000 | smoke test; headless Chrome render of all pages |
| 2 | Health page shows real Mac measurements | `/health/metrics` from sysctl/ps/preflight |
| 3 | No LIVE activation, order placement or flatten-all anywhere | backend route tests + UI guardrail tests + contract enum |
| 4 | Writes need the session token and a same-site Origin; nothing recorded otherwise | `test_controlcenter.py` |
| 5 | Every command is audited atomically in an append-only store | ControlDB tests |
| 6 | Demo data is labelled at every layer and never mixed with live | API tests; UI banner; `is_mock` contract tests |
| 7 | UI rejects responses that do not match the contract | `client.test.ts`, `contracts.test.ts` |
| 8 | Live event stream resumes without loss or duplicates | `merge.test.ts`; WebSocket tests; manual check |
| 9 | `make check` green | see §4 |

## 4. Test results (2026-12-10)

- ruff: clean. mypy (strict): no issues in 67 files.
- pytest: 281 passed. Of these, 53 are Control Center tests.
- vitest: 45 passed (contracts, runtime helpers vs ajv, stream merge, API client, UI, guardrails).
- ESLint (zero warnings), `tsc` strict, Vite build: about 651 kB JS (about 156 kB gzipped) and 20 kB CSS.
- Secret scan over all tracked and unignored files: clean.
- Smoke test: real process serves the UI under CSP; an unauthenticated write returns 403.

## 5. Limitations (honest list)

- P1/P2 do not exist yet, so components, heartbeats, lockout and credentials show `NOT_RUNNING` / `UNKNOWN`. Recorded commands wait for P2 (M10).
- The session phase ignores NSE holidays (calendar arrives with M4).
- The WebSocket reconnects with backoff, but the silence-timeout polling fallback is not built (D11).
- The bundle is larger than needed because of precompiled validators. This is fine on localhost and can be optimised later.
- CI has not run on GitHub: there is no remote yet.
- Node 20.19 is the floor. vitest 5 and jsdom 30+ need Node 22, so the project is pinned to vitest 4.1 and jsdom 29. Upgrading Node to 22 LTS would allow the newer versions.

## 6. Next

On approval: mark ADR-0009 Accepted and start **M4 (market data ingestion) + D5**. P1 then emits real heartbeats and `DATA_FETCHED` events, so the Agents and Traces pages fill with live engine data.
