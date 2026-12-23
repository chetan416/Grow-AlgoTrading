# API Contracts — Backend ↔ Control Center ↔ Frontend

> **Owner:** Claude (backend track) · **Status:** v0 draft, M2 · **Authority:** this file plus the machine-readable files in `shared/contracts/` are the single source of truth for every interface the frontend consumes.
> **Related:** ADR-0001 (process topology), ADR-0002 (persistence & events), ADR-0003 (modes & secrets), ADR-0005 (ownership), `docs/architecture/SYSTEM_ARCHITECTURE.md`, `docs/architecture/DATA_FLOW.md`, Gemini's `docs/ui-ux/DASHBOARD_API_CONTRACTS.md` (the consumer-side plan this file answers).

---

## 1. Contract layers

| Layer | What | Where defined | Status |
|---|---|---|---|
| L1 Event envelope | One record format for everything that happens in P1/P2/P3 | `src/growalgo/observability/events.py` → `shared/contracts/event_envelope.schema.json` | **Implemented (M2)** |
| L1 Rule evidence | Pass/fail per risk/validation rule, stored in `payload.rule_evaluations` | `RuleEvaluation` → `shared/contracts/rule_evaluation.schema.json` | **Implemented (M2)** |
| L1 Catalogue | Allowed event types, their categories, trading modes | `shared/contracts/event_catalogue.json` | **Implemented (M2)** |
| L1 Service registry | The nine deterministic services + one offline AI entry | `shared/contracts/service_registry.json`, `service_descriptor.schema.json` | **Implemented (M2)** |
| L2 Internal ports | `BrokerPort`, `MarketDataPort`, strategy → risk → execution contracts | Python Protocols in `src/growalgo/` | M3–M9 |
| L3 P3 REST + WebSocket | What the browser calls | §5–§7 below (v0 plan) → FastAPI OpenAPI export in M11 | **Planned** — shapes may change until M11 |
| L4 Database schema | `market.db`, `trading.db`, `control.db` tables | Claude, M5 | Planned |

**Regeneration rule.** `shared/contracts/*` is generated, never hand-edited:
`uv run python tools/export_contracts.py`. A test (`tests/test_observability.py`) fails if the checked-in files drift from the Python models.

---

## 2. Event envelope (L1)

Every event is one immutable JSON object. Required fields are marked ●.

| Field | Type | Meaning |
|---|---|---|
| ● `event_id` | ULID (26 chars, Crockford base32) | Unique, time-sortable ID. Use it to deduplicate. |
| ● `occurred_at` | ISO-8601 **UTC** (`Z` / `+00:00`) | When it happened. Non-UTC is rejected. The UI converts to IST for display. |
| ● `source` | service ID (e.g. `risk-manager`) | Which service emitted it. Matches `service_registry.json`. |
| ● `sequence` | int ≥ 0 | Per-source monotonic counter; a gap means a lost event. |
| ● `category` | enum | Must match the type's category in `event_catalogue.json`. |
| ● `type` | enum (35 types) | e.g. `SIGNAL_GENERATED`, `RISK_REJECTED`, `ORDER_SUBMITTED`. |
| ● `mode` | `RESEARCH` \| `PAPER` \| `LIVE` | Mode in force when the event occurred. |
| ● `summary` | string ≤ 500 | One human-readable line. Already redacted. |
| `schema_version` | `"1"` | Bumped on any breaking change. |
| `outcome` | `INFO` \| `OK` \| `REJECTED` \| `ERROR` | `ERROR` requires `error`. |
| `trace_id` | ULID \| null | Correlates one workflow (scan → signal → risk → order → fill). |
| `parent_event_id` | ULID \| null | Causal parent; never equal to `event_id`. |
| `task_id` | ULID \| null | Groups events of one scheduled task run. |
| `refs` | `EntityRefs` | `instrument`, `strategy_id`, `strategy_version`, `signal_id`, `risk_decision_id`, `order_ref` (8–20 alnum), `broker_order_id`, `trade_id`. |
| `payload` | object | Structured evidence. Risk/validation decisions put a list of `RuleEvaluation` under `payload.rule_evaluations`. |
| `error` | `ErrorInfo` \| null | `category`, `code`, `message` (redacted), `retryable`. |
| `duration_ms` | number \| null | For task/latency events. |
| `retry_count` | int ≥ 0 | Never used to retry orders with unknown status (CLAUDE.md §8). |

Unknown fields are **rejected** (`extra="forbid"`). The envelope is frozen after creation.

### 2.1 `RuleEvaluation` (decision evidence)

```json
{ "rule_id": "risk.daily_loss", "passed": false,
  "threshold": "-2.0% of capital", "actual": "-2.4%",
  "message": "Daily loss limit breached; new entries locked out" }
```

This is what the UI shows in a "Why was this rejected?" panel. **No model reasoning text is ever stored or exposed** — only rules, thresholds, inputs and outcomes.

---

## 3. Decisions on Gemini's v0 proposal

Gemini's `DASHBOARD_API_CONTRACTS.md` and `deliverables/16_…` were reviewed. Most of it is adopted. These points are **changed** and are authoritative here:

| # | Gemini proposal | Backend decision | Reason |
|---|---|---|---|
| R1 | UUID event IDs | **ULID** | Time-sortable; merges across three DBs without a clock join; already implemented. |
| R2 | `timestamp_ist` | **`occurred_at` in UTC**; display in IST | One canonical clock; avoids DST/offset bugs in storage. Market-session logic converts explicitly. |
| R3 | Global `event_seq` | Per-source `sequence` **plus** P3-assigned `stream_seq` on the WebSocket (§7) | Three single-writer DBs cannot share a global counter without coordination. |
| R4 | `srv-1..9`, `ai-1` IDs | **Descriptive IDs** (`market-scanner`, `risk-manager`, …, `research-assistant`) | Self-describing in logs and URLs. |
| R5 | UI can switch to LIVE with a typed phrase | **Never.** No endpoint exists. LIVE is activated only on the host per ADR-0003 (config + env confirmation phrase + signed compliance record). | A compromised browser session must not be able to put real money at risk. |
| R6 | Strategy "promote to LIVE" button | **Not exposed.** UI may show promotion *readiness* (read-only). | Same as R5. |
| R7 | Masked credential fingerprints (`****...dSA`) | **Only `configured: true/false` per credential name**, reported by P2. | P3 never loads secrets (ADR-0003); even suffixes leak entropy and help phishing. |
| R8 | Tier-4 "CONFIRM FLATTEN" | **Disabled in Release 1**; requires a separate owner decision and ADR. | Automated liquidation on a free/slow API with unknown fill status is itself a risk. |
| R9 | Pause per service | Allowed only if `pausable: true` in the registry; else `403`. `execution-manager` is **not** pausable. | Pausing execution could strand working orders. |
| R10 | `PATCH /settings/{section}` | **Deferred to M11**; read-only settings until then. Risk limits may only be *tightened* from the UI; loosening requires host-side config. | Fail-safe direction for remote edits. |

---

## 4. Common HTTP conventions (L3, implemented in M3.5 — ADR-0009)

- Base path `/api/v1`. Served by **P3 only** on `127.0.0.1` (no LAN binding in Release 1).
- JSON, UTF-8, UTC timestamps, IDs as ULID strings, money as **decimal strings in INR** (`"1234.50"`) — never floats.
- Success: `{ "data": …, "meta": { "generated_at", "mode", "is_mock": false, "next_cursor"? } }`.
- Error: `{ "error": { "code", "message", "trace_id"? } }` with HTTP 400/403/404/409/422/503. Messages are redacted.
- Pagination: cursor = last `event_id` (ULIDs sort by time).
- Staleness: any response that depends on market data carries `data_as_of` and `stale: bool`.
- P3 opens `market.db` / `trading.db` with SQLite `mode=ro`; it writes **only** `control.db`.
- **Local security (ADR-0009):** `Host` must be `127.0.0.1` or `localhost` (blocks DNS rebinding); strict CSP; no CORS. `GET /session` returns a per-run random token; every POST must send it in `X-QuantPilot-Token`, and the WebSocket in `?token=`. Writes with a foreign `Origin` are refused (`403 ORIGIN_NOT_ALLOWED`); without the token, `403 SESSION_TOKEN_REQUIRED`. The token is never stored by the UI and access logs are off.
- **Demo dataset:** `GET /events` and `GET /traces/{id}` accept `dataset=demo`, which returns a built-in, never-stored example flow for the fictional `DEMO_STOCK`: `meta.is_mock = true`, every summary starts `[DEMO]`, payload carries `"demo": true`. Live and demo data are never mixed in one response; the stream is live-only.
- **Response schemas** are exported from the pydantic models in `src/growalgo/controlcenter/schemas.py` to `shared/contracts/api/*.schema.json` (`tools/export_contracts.py`). The frontend generates its TypeScript types and precompiled ajv validators from them on every build (`frontend/scripts/gen-contracts.mjs`) and rejects any response that does not match (`CONTRACT_MISMATCH`). `tests/test_controlcenter.py` fails if the committed schemas drift from the models.
- Events P3 itself writes use `source = "control-center"` (P3 is a process, not a registry service).

---

## 5. REST read endpoints (v0 plan)

Adopted from Gemini's list with the decisions in §3. **Implemented in M3.5** (schemas in `shared/contracts/api/`): `GET /session`, `/system/status`, `/services`, `/events`, `/traces/{trace_id}`, `/health/metrics`, `/settings`. **Added in M4:** `GET /marketdata/status` (freshness, inbox path, missing days, ingested files; schema `market_data_status_response`). `/services`, `/system/status` and `/health/metrics` now report P1 from its heartbeats; a heartbeat older than 30 s is `DISCONNECTED`, never `RUNNING`. Session phase gains `HOLIDAY`. Until P2 exists (M10) they report P3's own measurements and say `UNKNOWN` / `NOT_RUNNING` / `configured: null` for anything only the engine can know — never invented values. The rest arrive with the milestones listed.

**Added in M10 (owner request, ahead of M11):** read-only views of the paper records and the backtest registry. P3 opens `data/paper/trading.db` (PAPER only: a file whose `meta.mode` is not PAPER is never shown) and `data/experiments.db` with `mode=ro` and never creates them; a missing file reads as "not run yet". Every paper and backtest model carries `simulated: true`, and the contract rejects `false`.

- `GET /paper/portfolio` (`paper_portfolio_response`): paper capital, latest close, net and gross return since start, open positions, P&L by strategy (gross, costs, net), every session close, last completed evening run.
- `GET /paper/intents` (`paper_orders_response`): the newest 200 order intents with their status history, the risk verdict and failed rules, and simulated fills; counts by latest status. Named `intents`, not `orders`: no P3 route may contain "order" (`test_no_dangerous_routes_exist`).
- `GET /risk/status` (`risk_status_response`): lockout state and active causes with how each clears, computed with `risk.lockout.fold` (the engine's own code); risk's peak, last mark and drawdown; approved/rejected counts and rejections by rule; the newest 100 decisions and risk events.
- `GET /research/trials` (`research_trials_response`): the newest 200 backtest trials with net and gross return, net Sharpe and drawdown, trades and costs; holdout claims.
- `/system/status` now reports P2 from the paper records: `NOT_RUNNING` with the last completed evening run (P2 runs as scheduled jobs, ADR-0014), and the paper lockout state instead of `UNKNOWN`.
- P3 copies `trading.db`'s events into its stream as it does P1's, so paper fills, risk decisions and lockouts appear in Traces & Events.

**Added in M11 (step 3):** four more read-only views. Same rules as above: `mode=ro`, nothing created, missing file reads as "not run yet", `simulated: true`.

- `GET /paper/overview` (`paper_overview_response`): latest close, equity, net return since start, change on the last session, open positions, lockout state, the last run of each job, and alerts. The alerts are `LOCKOUT`, `MORNING_BLOCKED`, `RECONCILIATION_DIFFERENCE`, `JOB_FAILED`, `JOB_DID_NOT_FINISH`, `JOB_MEMORY` (over the 1 GB budget), `WAITING_FOR_DATA` and `EVENING_PENDING`. They come from the records; P3 does not invent them.
- `GET /paper/signals` (`paper_signals_response`): the last 30 evenings. For each, the proposals with their risk verdicts and the candidates the allocator declined (with the reason).
- `GET /paper/performance` (`paper_performance_response`): the equity curve with drawdown, closed round trips (gross, costs, net; split-adjusted), and per-strategy stats.
  - Win rate, expectancy and profit factor are `null` below 30 closed trades (`insufficient_sample: true`).
  - It also says whether the latest replay matched.
  - It shows backtest context only from a trial with exactly the same strategy versions. Otherwise `backtest` is `null` and `backtest_note` says why. The note says that a comparison is context, not a verdict.
- `GET /health/jobs` (`job_runs_response`): the newest job runs with `OK`, `BLOCKED`, `FAILED`, `RUNNING`, or `DID_NOT_FINISH` (a START with no END after 15 minutes), and peak memory against the 1024 MB budget.
- `GET /settings` gains `config_files`: every JSON file under `config/`, with its SHA-256, read-only (ADR-0015). The credentials row now says they are not needed for paper trading.

| Endpoint | Purpose | Backend milestone that makes it real |
|---|---|---|
| `GET /system/status` | Mode, session state, process heartbeats, feed age, lockouts | M11 (heartbeats exist from M4) |
| `GET /services`, `GET /services/{id}/tasks` | Registry + latest heartbeat/task events | M11 |
| `GET /events` | Merged timeline; filters `source, type, category, outcome, trace_id, task_id, instrument, strategy_id, order_ref, broker_order_id, start_utc, end_utc, after_event_id` | M11 |
| `GET /traces/{trace_id}` | One workflow end to end, with rule evidence | M11 |
| `GET /overview?mode=PAPER&range=1D` | KPIs: gross, costs, realized, unrealized, net | M10/M11 |
| `GET /analytics/portfolio` | Cost waterfall, attribution, metrics; `insufficient_sample: true` when closed trades < 30 | M8/M11 |
| `GET /markets/watchlist`, `GET /markets/{instrument}/candles?interval=1d` | OHLCV; intraday/depth marked `unavailable` on the free tier | M4/M5 |
| `GET /strategies`, `GET /strategies/{id}/validation` | Specs, versions, WFA/CPCV/DSR/PBO results | M7/M8 |
| `GET /risk/status`, `GET /risk/decisions` | Limit meters, lockouts, decisions with `rule_evaluations` | M9 |
| `GET /orders`, `GET /orders/{order_ref}` | Lifecycle, reconciliation status (`MATCHED` \| `ORDER_UNKNOWN` \| `POSITION_MISMATCH`) | M10/M12 |
| `GET /health/metrics` | RSS per process, memory pressure, swap, disk, backup age, rate-limit buckets | M11 (preflight exists from M1) |
| `GET /audit`, `GET /audit/export?format=csv` | `category = AUDIT` events, redacted | M11 |
| `GET /settings` | Non-secret config; credential status as booleans only (R7) | M11 |

---

## 6. Operator commands (POST)

P3 validates the request, writes an `OPERATOR_COMMAND` audit event and a command row to `control.db` in one transaction (both tables append-only, enforced by triggers), and returns `202 Accepted` with `{ command_id (= the event_id), command, target, status: "RECORDED", detail, trace_id, stream_seq }`. Until P2 exists the detail says the command is awaiting P2; the lockout state stays `UNKNOWN`. **P2 decides** whether to apply it and emits its own `OPERATOR_COMMAND` event (same `trace_id`, `parent_event_id` = P3's event) with `outcome` `OK` (applied) or `REJECTED` (refused, with `rule_evaluations` explaining why). The UI must show the P2 outcome, not assume success.

| Endpoint | Body | Effect in P2 |
|---|---|---|
| `POST /commands/lockout` | `{ "command": "LOCKOUT_NEW_ENTRIES", "reason" }` | Blocks new entries within ≤ 2 s; exits/stops unaffected. |
| `POST /commands/cancel-pending` | `{ "command": "CANCEL_PENDING_ENTRIES", "reason" }` | Cancels working *entry* orders only. |
| `POST /commands/resume` | `{ "command": "RESUME", "reason" }` | Lifts an operator lockout; refused while automatic lockouts (daily loss, drawdown, reconciliation mismatch) are active. |
| `POST /commands/mode-paper` | `{ "command": "SET_MODE_PAPER", "reason" }` | Moves to PAPER at the next safe checkpoint (downgrade only). |
| `POST /services/{id}/pause`, `/resume` | `{ "reason" }` | Only for `pausable: true`; otherwise `403`. Never liquidates. |

**Never exposed:** `SET_MODE_LIVE`, arbitrary order placement/modification, `FLATTEN_ALL` (Release 1), raising risk limits, anything that reads or writes credentials.

`reason` is required (3–500 chars) and goes into the audit trail.

---

## 7. WebSocket `WS /ws/stream`

- Connect: `/ws/stream?token=<session token>&after_event_id=<ULID>` to resume after the last event the client saw. Bad token, foreign Origin or unknown cursor → close code `1008`.
- Event message: `{ "type": "event", "stream_seq": <int>, "is_mock": false, "event": <EventEnvelope> }`. Ping: `{ "type": "ping", "at": <UTC>, "latest_stream_seq": <int> }`.
  - `stream_seq` is assigned by P3, strictly increasing per P3 run, persisted in `control.db` so it survives P3 restarts.
  - Gap in `stream_seq` → the client calls `GET /events?after_event_id=…` to backfill.
  - Deduplicate by `event_id` (replays after reconnect are expected).
- P3 sends a `ping` every 5 s. **As built (M3.5):** the UI backfills from `GET /events` first, then streams; on disconnect it reconnects from its last `event_id` with backoff 1, 2, 4 … 15 s and drops duplicates by `event_id`. The silence-timeout polling fallback is not built yet (planned for D11 with M11).
- The stream is **read-only**. Commands always go through §6 POST endpoints.

---

## 8. Change process

1. Backend and frontend are one track (ADR-0008). A change starts in the Python model.
2. Claude regenerates `shared/contracts/` (`uv run python tools/export_contracts.py`), updates this file, and bumps `schema_version` if breaking. The owner approves breaking changes.
3. Additive changes (new optional field, new event type) are non-breaking. Removing/renaming a field or tightening a type is breaking.
4. The frontend regenerates its types and validators on every build, so `make check` fails if the UI no longer fits the contract.

## 9. Open items

- Response schemas for the remaining §5 endpoints (with their milestones).
- ~~`control.db` command table schema~~ — done in M3.5 (`src/growalgo/storage/control_db.py`).
- ~~Auth on localhost~~ — decided in ADR-0009: per-run token served by `GET /session` (same-origin only), not a file.
- `ErrorInfo.retryable` (added in M3.5, default `false`) means a *read* may be retried. It never means an order may be resubmitted (CLAUDE.md §8).
