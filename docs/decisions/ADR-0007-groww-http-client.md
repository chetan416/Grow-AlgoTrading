# ADR-0007: Groww Integration via Our Own HTTP Client, Not the `growwapi` SDK

- **Status:** Accepted (M3, 2026-12-10; owner approval 2026-12-10)
- **Sources:** CONSOLIDATED_RESEARCH §8 (SDK-vs-HTTP deferred to M3), A1–A14, C-07, C-14; `growwapi` 1.5.0 source (read, not installed); Groww curl docs (2026-12-10)

## Context

ADR-0004 isolates Groww behind `BrokerPort`. The remaining question was whether the adapter wraps the official SDK or speaks HTTP directly. Reading the SDK 1.5.0 source found:

| Finding | Consequence for us |
|---|---|
| Requires `pandas<3.0.0`, `certifi<2026`, plus `requests`, `aiohttp`, `protobuf`, `nats-py`, `pynacl`, `clint`, `colorama`, `google` | Cannot be installed next to our pandas 3.1.2; adds two more HTTP stacks |
| Default `timeout=None` on every call | A hung request blocks forever |
| `place_order` without a reference invents `random.randint(10000000, 99999999)` | Retried orders get a new ID; GA007 duplicate protection is lost |
| `_parse_response` calls `response.json()` before checking the HTTP status | An HTML 504 page raises a JSON error instead of a timeout error |
| Constructor makes a network call (changelog) and prints to stdout | Side effects at import/construct time |
| No rate limiting; synchronous `requests` | Must be added around it anyway |

The HTTP protocol itself is small: base `https://api.groww.in`, headers `Authorization: Bearer`, `Accept: application/json`, `X-API-VERSION: 1.0`; responses `{"status":"SUCCESS","payload":…}` or `{"status":"FAILURE","error":{"code","message"}}`.

## Decision

1. `growalgo.broker.groww` implements Groww over **httpx (async)** with explicit timeouts (connect 3 s, read 10 s), JSON parsed with `Decimal`, and typed pydantic wire models. The SDK is **not** a dependency. We may still read its source to track API changes.
2. **Write-outcome classification:** a write is *definitely not applied* only when the connection never opened, or Groww answered with an explicit business rejection (400, GA001, GA006), auth failure (401) or permission failure (403/GA005). Everything else — read timeout, connection dropped after sending, 429, 5xx, GA000/GA003, unparseable body — is `OrderOutcomeUnknownError`. GA007 is `DuplicateOrderRefError` (the order exists). Neither is ever retried; both go to reconciliation by `order_ref`.
3. **Authentication keeps a human in the loop.** Supported: (a) the daily access token from Groww's page, stored by the owner in Keychain; (b) API key + secret "approval" flow (SHA-256 of secret + epoch seconds), which Groww documents as requiring daily approval on its API-keys page. Automated TOTP generation from a stored seed is **not implemented** until Groww answers Q18 (C-14) and confirms it satisfies the SEBI OAuth + 2FA requirement.
4. Tokens are treated as expiring at the **next 06:00 IST** (or earlier if Groww's `expiry` field, read as IST, says so), refreshed 5 minutes early.
5. Client-side rate limits at **80 %** of the published per-category limits, plus 120 of 150 token calls per 24 h.
6. Order references are 20-character base32 digests of the intent key — inside Groww's "8–20 alphanumeric, at most two hyphens" rule.

## Consequences

- We own ~400 lines of adapter code and must watch Groww's changelog for API drift (T-21).
- Live feed (NATS + protobuf) is not covered; if the paid tier is adopted, a separate decision covers whether to vendor that part of the SDK.
- Everything is testable offline with `httpx.MockTransport`.
