# ADR-0002: Persistence, Single-Writer Databases and the Event Log

- **Status:** Accepted (M2, 2026-12-10; owner approval 2026-12-10)
- **Sources:** G07 §3, G08 Engine 3, G15 §2.5/2.16; CLAUDE.md §8 (persist intents), Control Center prompt §5 (traceability)

## Decision

1. **Operational state:** SQLite in WAL mode. **Exactly one writing process per database file** (`market.db` ← P1, `trading.db` ← P2, `control.db` ← P3). Other processes open read-only connections (`mode=ro` URI).
2. **History:** Hive-partitioned Parquet queried with DuckDB (memory cap from configuration, default 2 GB).
3. **Event log:** every process appends structured events to an `events` table **in its own database**. Events are immutable (no UPDATE/DELETE; enforced by triggers in M5). The schema is the `EventEnvelope` contract (`shared/contracts/event_envelope.schema.json`).
4. **Correlation:** every event carries `trace_id` (one trading workflow: market observation → … → P&L update), optional `parent_event_id`, and typed references (`strategy_id`, `signal_id`, `risk_decision_id`, `order_ref`, `broker_order_id`, `trade_id`, `instrument`).
5. **Identifiers:** time-ordered 26-character ULIDs (sortable by creation time, unique without coordination). Events are deduplicated by `event_id` (primary key); ordering within a process uses a monotonic `sequence`.
6. **Audit:** audit events are ordinary events with `category = AUDIT`; they are never deleted and are included in backups.
7. **Backups:** `VACUUM INTO` + `PRAGMA integrity_check`; never copy live WAL files.

## Consequences

- P3 reconstructs a trace by reading `events` from all three databases and merging on `trace_id`, ordered by `(occurred_at, source, sequence)`.
- No message broker is needed (no Redis/Kafka).
- Structured decision evidence (inputs, rule results, outputs) is stored; **no LLM chain-of-thought is stored or displayed**.
- PostgreSQL is reconsidered only if multi-writer needs appear (not expected).

## Amendment (M4, 2026-12-11)

P3 shows other processes' events by **copying** them from their databases (opened read-only) into `control.db`, rather than merging at read time. Each copied batch advances a per-source cursor in the same transaction, and duplicates are skipped by `event_id`. This gives the WebSocket one ordered stream (`stream_seq`) and keeps the single-writer rule: P3 never writes `market.db` or `trading.db`. Liveness heartbeats are a mutable `heartbeats` table in each process's database, not events.

