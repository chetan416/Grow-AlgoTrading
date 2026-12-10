# Frontend / Backend API Contracts: QuantPilot Control Center

> **Backend Owner:** Claude (`src/growalgo/controlcenter/`, `P3` FastAPI + Uvicorn on `127.0.0.1`)  
> **Frontend Owner:** Claude (unified track, ADR-0008; `frontend/`, React + TypeScript) — **Read-only consumer of `shared/contracts/*.json` and `docs/api-contracts/API_CONTRACTS.md`**.  
> **Alignment Status:** Reconciled 1-to-1 with Claude's M2 authoritative decisions (`R1–R10` in `docs/api-contracts/API_CONTRACTS.md` §3).  
> **Process & DB Rules (`ADR-0001`, `ADR-0002`):** `P3` opens `market.db` and `trading.db` in SQLite `mode=ro` read-only URI mode, queries Parquet via DuckDB, and writes validated operator command requests exclusively to `control.db`. **`P2` reads `control.db` and independently decides whether to act.** Zero Groww credentials exist in `P3` or the frontend.

---

## 1. Authoritative Upstream Schemas (`shared/contracts/`)

All frontend TypeScript models and `ajv` fixture validators **must** consume Claude's exported JSON Schemas (never hand-edited):
- [`shared/contracts/event_envelope.schema.json`](../../shared/contracts/event_envelope.schema.json) (`schema_version: "1"`)
- [`shared/contracts/rule_evaluation.schema.json`](../../shared/contracts/rule_evaluation.schema.json) (`RuleEvaluation` inside `payload.rule_evaluations`)
- [`shared/contracts/event_catalogue.json`](../../shared/contracts/event_catalogue.json) (`35` `EventType` enums across `7` `EventCategory` values)
- [`shared/contracts/service_descriptor.schema.json`](../../shared/contracts/service_descriptor.schema.json) (`DETERMINISTIC` | `AI_OFFLINE`; `P1_MARKET_DATA` | `P2_TRADING_ENGINE` | `P3_CONTROL_CENTER` | `BATCH` | `OFFLINE`)
- [`shared/contracts/service_registry.json`](../../shared/contracts/service_registry.json) (`9` `DETERMINISTIC` services + `1` `AI_OFFLINE` `research-assistant` + `8` statuses)

---

## 2. Authoritative `EventEnvelope` & `RuleEvaluation` Models (L1 — Implemented M2)

Every immutable event emitted across `P1`, `P2`, `P3`, or `BATCH` conforms strictly to `event_envelope.schema.json` (`extra="forbid"`):

| Field | Type / Pattern | Contract Semantics |
| :--- | :--- | :--- |
| `event_id` | `^[0-9A-HJKMNP-TV-Z]{26}$` (ULID) | **Global deduplication key** (26-char Crockford base32 ULID, time-sortable) |
| `occurred_at` | ISO-8601 **UTC** `date-time` | Canonical UTC timestamp (non-UTC rejected; **UI converts to IST for display**) |
| `source` | `^[a-z][a-z0-9-]{1,47}$` | Descriptive `service_id` from `service_registry.json` (`market-scanner`, `risk-manager`, ..., `research-assistant`) |
| `sequence` | `integer >= 0` | Monotonic per-source counter; tie-breaks same-ms events (`(occurred_at, source, sequence)`) |
| `category` | `MARKET_DATA` \| `STRATEGY` \| `RISK` \| `EXECUTION` \| `RECONCILIATION` \| `SYSTEM` \| `AUDIT` | Top-level observability category |
| `type` | One of `35` `EventType` enums | Exact lifecycle transition matching category in `event_catalogue.json` |
| `mode` | `RESEARCH` \| `PAPER` \| `LIVE` | Mode in force when emitted |
| `outcome` | `INFO` \| `OK` \| `REJECTED` \| `ERROR` | Service outcome (`ERROR` requires `error`) |
| `trace_id` | 26-char ULID \| `null` | Shared workflow correlation ID across `market.db`, `trading.db`, `control.db` |
| `parent_event_id` | 26-char ULID \| `null` | Causal parent pointer (never equal to `event_id`) |
| `task_id` | 26-char ULID \| `null` | Task run grouping |
| `refs` | `EntityRefs` object | `{ broker_order_id, instrument, order_ref (^[A-Za-z0-9]{8,20}$), risk_decision_id (ULID), signal_id (ULID), strategy_id, strategy_version, trade_id }` |
| `payload` | `Record<string, JsonValue>` | **Structured decision evidence only** (`rule_evaluations` list for risk/validation) — **NO LLM chain-of-thought** |
| `duration_ms` | `number >= 0 \| null` | Execution duration in ms |
| `retry_count` | `integer >= 0` | Retry counter (never used to blindly retry orders with unknown status) |
| `error` | `{ category, code, message, retryable } \| null` | Already redacted error info (`maxLength: 1000`, zero credentials) |
| `summary` | `string` (`maxLength: 500`) | Concise redacted one-line summary |

### `RuleEvaluation` (`shared/contracts/rule_evaluation.schema.json`)
Stored as a list under `payload.rule_evaluations`:
```json
{
  "rule_id": "risk.daily_loss",
  "passed": false,
  "threshold": "-2.0% of capital",
  "actual": "-2.4%",
  "message": "Daily loss limit breached; new entries locked out"
}
```

---

## 3. Common HTTP Envelope & Data Conventions (`API_CONTRACTS.md` §4)

- **Base Path:** `/api/v1` served by `P3` on `127.0.0.1` only (no LAN binding in Release 1).
- **Money Format:** All INR monetary figures in JSON payloads are **decimal strings (`"1234.50"`)** — never IEEE-754 floats.
- **Timestamps & Pagination:** All timestamps are **UTC** (`occurred_at`); cursor pagination uses `after_event_id` (ULID).
- **Success Envelope:**
  ```json
  {
    "data": { ... },
    "meta": {
      "generated_at": "2026-12-10T05:12:15.120Z",
      "mode": "PAPER",
      "is_mock": false,
      "next_cursor": "01JEQW8Z9R3M2T4X7Y1K5V0B8N",
      "data_as_of": "2026-12-10T05:12:14.000Z",
      "stale": false
    }
  }
  ```
  *(Demo datasets served by P3 (`?dataset=demo`) set `"is_mock": true`, which triggers a persistent `DEMO DATA — NOT FROM THE ENGINE` banner. Test fixtures live only in tests.)*
- **Error Envelope (`400/403/404/409/422/503`):**
  ```json
  {
    "error": {
      "code": "FORBIDDEN_LIVE_MODE_FROM_UI",
      "message": "SET_MODE_LIVE is prohibited from the Control Center UI per ADR-0003.",
      "trace_id": "01JEQW8Z9R3M2T4X7Y1K5V0B8N"
    }
  }
  ```

---

## 4. REST Read Endpoints (`GET` — Planned `P3`, M11 OpenAPI Authoritative)

- `GET /api/v1/system/status` — Mode, NSE session state, P1/P2/P3 heartbeats, `data_as_of` / `stale` (`<= 15s`), lockouts.
- `GET /api/v1/services` & `GET /api/v1/services/{id}/tasks` — Merges `service_registry.json` (`DETERMINISTIC` | `AI_OFFLINE`) with latest `HEARTBEAT`, `SERVICE_*`, `TASK_*` events.
- `GET /api/v1/events` — Cross-DB merged timeline ordered by `(occurred_at, source, sequence)`; filters: `source`, `type`, `category`, `outcome`, `trace_id`, `task_id`, `instrument`, `strategy_id`, `order_ref`, `broker_order_id`, `start_utc`, `end_utc`, `after_event_id`.
- `GET /api/v1/traces/{trace_id}` — End-to-end causal workflow with `payload.rule_evaluations` evidence.
- `GET /api/v1/overview?mode=PAPER&range=1D` — KPIs separating `gross`, `costs`, `realized`, `unrealized`, and `net` (decimal INR strings).
- `GET /api/v1/analytics/portfolio` — Cost waterfall, attribution, 11 metrics (`insufficient_sample: true` when `closed_trades < 30`).
- `GET /api/v1/markets/watchlist` & `GET /api/v1/markets/{instrument}/candles?interval=1d` — OHLCV; intraday/depth marked `unavailable` on free Groww tier.
- `GET /api/v1/strategies` & `GET /api/v1/strategies/{id}/validation` — Specs, versions, WFA/CPCV/DSR/PBO results, read-only `LIVE` readiness checks (`R6`).
- `GET /api/v1/risk/status` & `GET /api/v1/risk/decisions` — Limit meters, active lockouts, decisions with `rule_evaluations`.
- `GET /api/v1/orders` & `GET /api/v1/orders/{order_ref}` — Order lifecycle, slippage, recon status (`MATCHED` | `ORDER_UNKNOWN` | `POSITION_MISMATCH`), full `trace_id` link.
- `GET /api/v1/health/metrics` — MacBook Air M4 RSS per process (`P1<=300`, `P2<=600`, `P3<=250 MB`), memory pressure, swap, disk (`>= 10 GiB`), backup age, rate-limit buckets.
- `GET /api/v1/audit` & `GET /api/v1/audit/export?format=csv` — `category = AUDIT` events, redacted.
- `GET /api/v1/settings` — Non-secret configuration; **credential status strictly as booleans (`configured: true | false`) reported by `P2`, zero masked suffixes (`R7`)**.

---

## 5. Operator Command Endpoints (`POST` — `P3` Writes Request to `control.db`, Returns `202 Accepted`)

Per `API_CONTRACTS.md` §6: `P3` validates `reason` (`3–500` chars), records an `OPERATOR_COMMAND` (`AUDIT`) event + command row in `control.db`, and returns `202 Accepted` with `P3`'s `event_id`. **`P2` independently decides** and emits a correlated `OPERATOR_COMMAND` event (`same trace_id`, `parent_event_id = P3's event_id`, `outcome = OK | REJECTED` + `rule_evaluations`). The UI **must display `P2`'s resulting outcome**, never assuming immediate success on `202`!

| Endpoint | Body | Effect in `P2` |
| :--- | :--- | :--- |
| `POST /api/v1/commands/lockout` | `{ "command": "LOCKOUT_NEW_ENTRIES", "reason" }` | Blocks new entries within `<= 2s`; exits/stops unaffected. |
| `POST /api/v1/commands/cancel-pending` | `{ "command": "CANCEL_PENDING_ENTRIES", "reason" }` | Cancels working *entry* orders only. |
| `POST /api/v1/commands/resume` | `{ "command": "RESUME", "reason" }` | Lifts operator lockout; refused while automatic lockouts (daily loss, drawdown, recon mismatch) remain active. |
| `POST /api/v1/commands/mode-paper` | `{ "command": "SET_MODE_PAPER", "reason" }` | Downgrades to `PAPER` at next safe checkpoint. |
| `POST /api/v1/services/{id}/pause`, `/resume` | `{ "reason" }` | Allowed ONLY when `pausable == true` in `service_registry.json`; otherwise `403`. Never liquidates positions (`R9`). |

**Explicitly Prohibited (`R5`, `R6`, `R8`, `R10`):**
- `SET_MODE_LIVE` (no endpoint exists; `ADR-0003` host-only activation).
- Strategy "Promote to LIVE" button (read-only readiness only).
- `FLATTEN_ALL` (disabled in Release 1).
- Direct arbitrary order placement/modification.
- `PATCH /settings/{section}` (deferred to M11; settings are read-only until M11, and even then risk limits may **only be tightened** from UI, never loosened).

---

## 6. Real-Time WebSocket Contract (`WS /ws/stream`)

- **Connect:** `/ws/stream?after_event_id=<ULID>` to resume seamlessly from the last seen event.
- **Message Format:** `{ "stream_seq": <int>, "event": <EventEnvelope> }`.
  - `stream_seq` is assigned by `P3`, strictly increasing per `P3` run and persisted in `control.db`.
  - **Gap Detection:** If `stream_seq > prevStreamSeq + 1`, client fetches missing events via `GET /api/v1/events?after_event_id=...`.
  - **Deduplication & Ordering:** Deduplicate strictly by `event_id` (ULID, bounded `2,000`-ID ring `Set`), and sort by `(occurred_at, source, sequence)`.
- **Heartbeat & Fallback:** `P3` sends `ping` every `5s`. If silent `> 12s`, UI flips `UI Stream` badge to `POLLING FALLBACK`, polls `GET /api/v1/events` every `5s`, and reconnects with exponential backoff (`1–30s`).

---

## 7. Requested Changes Log (`API_CONTRACTS.md` §8)
*(No open requests currently pending; `docs/ui-ux/*` aligned 100% to `R1–R10` as of M2.)*
