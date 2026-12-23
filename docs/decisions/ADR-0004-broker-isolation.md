# ADR-0004: Broker Isolation Behind a Port

- **Status:** Accepted (M2, 2026-12-10; owner approval 2026-12-10)
- **Sources:** CLAUDE.md §5 ("strategy engine must not depend directly on Groww SDK methods"); G08 Engine 5; contradictions C-07, C-14, C-18

## Decision

- Define a `BrokerPort` protocol in `growalgo.broker` (orders, order status, positions, holdings, margins) and a `MarketDataPort` (quotes, candles, feed). Implementations:
  - `growalgo.broker.groww` — the only package allowed to import `growwapi` or call Groww HTTP endpoints.
  - `growalgo.broker.fake` — deterministic in-memory implementation for tests and paper trading.
- Domain modules (`features`, `strategies`, `signals`, `portfolio`, `risk`, `backtest`) **must not import** `growalgo.broker.groww`, `growwapi`, `httpx`, or `keyring`. Enforced by `tests/test_architecture.py`.
- Groww data adapters are built behind a configuration flag and stay **disabled while on the free tier** (C-18); free official daily data feeds research and paper trading.
- `order_reference_id` is a deterministic, ≤ 20-character alphanumeric hash of the full intent key (C-07); the full key is stored locally.
- Every adapter response is validated by Pydantic models; unknown fields are logged, not silently trusted (R-17).
