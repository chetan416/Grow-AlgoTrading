# M3 — Groww API Integration and Broker Abstraction

> **Status:** Done — approved by owner 2026-12-10 (ADR-0007 Accepted) · **Branch:** `feature/trading-engine` · **Approved:** owner, 2026-12-10 (with ADR-0001…0005 and M2)

## 1. Objective

Give the engine one broker-neutral interface (`BrokerPort`) with two implementations: a deterministic **fake broker** for tests and paper trading, and a **Groww adapter** that can authenticate and read account state (profile, funds, positions, holdings, orders) safely. Build the failure-handling foundations every later order path depends on: rate limiting, token lifecycle, error classification, deterministic order references, and recovery from unknown submission outcomes.

## 2. Inputs

- ADR-0004 (broker isolation), ADR-0003 (secrets), CONSOLIDATED_RESEARCH §A (A1–A14), C-07, C-14, C-18.
- Groww official curl docs (read 2026-12-10): intro/auth/errors/rate limits, orders, portfolio, margin, user, annexures.
- `growwapi` 1.5.0 wheel, read in the scratchpad (not installed) — see ADR-0007.

## 3. Scope

| In scope | Out of scope (milestone) |
|---|---|
| Domain order/portfolio types (`growalgo.domain.trading`) | Market data port, candles, instrument master (M4) |
| `BrokerPort` protocol and broker error taxonomy | Persisting order intents and token budget (M5) |
| Deterministic `order_ref` generator | Execution manager, order state machine (M10/M12) |
| Multi-window rate limiter with safety margin | Live order placement through Groww (M12 wiring, M14 activation) |
| Groww HTTP client (raw httpx), response envelope, error classification | Live feed / websockets (paid tier) |
| Token lifecycle: manual daily token or approval flow; 06:00 IST expiry | Automated TOTP login (blocked on Groww answer Q18) |
| Groww read-only adapter; order-write methods refuse (`CapabilityDisabledError`) | |
| Fake broker with fault injection | |
| Unknown-outcome resolver (look up by reference, never resubmit) | |
| Read-only connectivity tool for the owner (`tools/groww_readonly_check.py`) | |

## 4. Failure scenarios addressed

| Scenario | Handling |
|---|---|
| Timeout / connection reset **after** an order request was sent | `OrderOutcomeUnknownError`; caller must reconcile by `order_ref`; never resubmitted |
| Connection could not be opened | `BrokerUnavailableError` — provably not sent |
| 5xx, GA000/GA003, garbled body on a write | Treated as unknown outcome |
| GA007 duplicate reference | `DuplicateOrderRefError` → reconcile; the order already exists |
| 401 / expired token | `BrokerAuthError`; token invalidated; no automatic retry |
| Token past 06:00 IST | Refreshed before use (5-minute margin) |
| Exceeding Groww rate limits | Client-side limiter at 80 % of published limits; token endpoint budget 120/24 h |
| Unknown Groww order status string (e.g. undocumented `OPEN`) | Mapped explicitly; anything unrecognised → `UNKNOWN` (fail closed) |
| Status says filled but quantities disagree | `UNKNOWN` |
| Timestamps without a timezone | Interpreted as IST [UA] and stored in UTC; flagged for Groww confirmation |
| Floats corrupting prices | JSON parsed with `Decimal` |
| Personal data in logs | Profile keeps only segment flags; UCC and vendor ID are dropped |
| Path injection via IDs | `order_ref` / order IDs validated before being placed in URLs |

## 5. Acceptance criteria

1. `FakeBroker` and `GrowwBroker` both satisfy `BrokerPort` (runtime protocol test).
2. Every HTTP outcome class (connect failure, read timeout, 2xx/4xx/5xx, FAILURE envelope codes, non-JSON) maps to the documented error, separately for reads and writes; all tests offline (`httpx.MockTransport`).
3. Unknown submission outcome is resolved by reference lookup with zero additional `place_order` calls.
4. Rate limiter never exceeds any window in a simulated burst; deterministic tests with a fake clock.
5. Token expiry computed as the next 06:00 IST; refresh happens before use, single-flight.
6. `order_ref` is deterministic, 20 chars, `[A-Z2-7]`, and accepted by the domain pattern.
7. Groww adapter refuses order writes in M3.
8. Import rules still pass; ruff, mypy --strict, pytest green; secret scan clean.

## 6. Results

| # | Criterion | Result |
|---|---|---|
| 1 | Both brokers satisfy `BrokerPort` | ✅ runtime protocol tests for `FakeBroker` and `GrowwBroker` |
| 2 | HTTP outcome classification | ✅ 15 read cases and 17 write cases (connect/pool/read/write timeouts, protocol errors, 2xx/4xx/5xx, GA000–GA007, HTML bodies), all offline via `httpx.MockTransport` |
| 3 | Unknown outcome resolved without resubmission | ✅ accepted-then-timeout found by reference with exactly one `place_order` call; not-sent case reported absent after 3 lookups |
| 4 | Rate limiter | ✅ 60-call burst and 7 concurrent callers never exceed any window; daily token budget stops at 120 |
| 5 | Token lifecycle | ✅ 06:00 IST rollover (incl. boundary cases), earlier Groww expiry respected, 5-min margin, single-flight refresh, invalidate on 401 |
| 6 | `order_ref` | ✅ deterministic, 20 chars, `[A-Z2-7]`, passes domain pattern; attempt number changes it |
| 7 | Groww order writes refused | ✅ `CapabilityDisabledError`, zero HTTP requests sent |
| 8 | Gates | ✅ ruff clean · mypy --strict 56 files · **228 tests passed** (114 new) · import rules pass · secret scan clean |

**Files added**
- `src/growalgo/domain/trading.py` — order/portfolio domain types.
- `src/growalgo/broker/{errors,ports,order_ref,ratelimit,fake,recovery}.py`.
- `src/growalgo/broker/groww/{wire,http,auth,adapter,factory}.py`.
- `tests/test_broker_core.py`, `tests/test_groww.py`; `tools/groww_readonly_check.py`.
- ADR-0007; `GROWW_ACCESS_TOKEN` secret name; `groww_auth_method` setting.

**Issues found during M3**
- `growwapi` 1.5.0 cannot co-exist with pandas 3, defaults to no timeout, and invents random order references → not adopted (ADR-0007).
- Token-budget fail-fast initially also tripped on the per-minute window (test caught it) → maximum wait raised to 65 s so only the 24-hour budget fails fast.

**Limitations / not yet verified against the real API**
- No call to Groww has been made by Claude. Wire models follow the curl docs; the owner's read-only run is the first real check.
- Naive timestamps assumed IST (Q22); `OPEN`/`EXECUTED` semantics (Q23); token `timestamp` type (Q24).
- Token-call budget and limiter state are in memory; a restart resets them (persisted in M5).
- Latency is logged per call but not yet aggregated (M11 metrics).
- Market-data port deferred to M4.

## Owner verification (2026-12-11)

`tools/groww_readonly_check.py` (manual daily access token) succeeded against the live Groww API:

- Profile, funds, positions, holdings and today's orders could all be read. Segments enabled: CASH, FNO, COMMODITY. Exchanges: NSE and BSE.
- This worked from a non-whitelisted home IP on the free tier, so static IP applies to orders only (C-16).
- **DDPI is not enabled.** Without DDPI, selling delivery (CNC) holdings needs a per-sale eDIS/TPIN authorisation in Groww, which an automated sell cannot do. Intraday (MIS) is unaffected. This must be decided before M12/M14 for any delivery strategy; it is recorded as Q26 in CONSOLIDATED_RESEARCH.
- Lessons for the setup procedure:
  - Groww access tokens are about 1,000+ characters, longer than macOS's 1,024-byte terminal line limit, so pasting at a hidden prompt truncates them.
  - Store tokens with `tools/store_groww_credential.py`, which reads the clipboard.
  - `tools/groww_credential_doctor.py` diagnoses 401s without revealing values.

