# ADR-0015: Control Center charts, price charts and settings editing

- **Status:** Accepted (M11, 2026-12-23). The owner approved M11_PLAN D1–D6; this ADR records D1–D3
- **Sources:** M11_PLAN §5; CLAUDE.md §9, §13; API_CONTRACTS R10

## Decisions

1. **Recharts 3.11.3 for curves** (equity, drawdown, P&L). Pinned exactly, with `react-is` 19.3.1 as its peer.
   - Licence MIT. Its runtime dependencies are MIT, ISC or BSD-3-Clause (checked at install: Redux Toolkit, Immer, Reselect, the d3 modules, victory-vendor and others). `npm` reported no known vulnerabilities.
   - Cost: about ten more runtime packages and a larger bundle. Only the pages with charts load it.
2. **No price (candlestick) charts yet.** TradingView Lightweight Charts is deferred: daily bars with a few open positions don't need candles to operate. Revisit with intraday data.
3. **Settings stay read-only in M11.**
   - Risk limits, paper capital and strategy configs change only through their versioned files, committed with Git, so every change is reviewed and hashed. The hash is recorded on every risk decision.
   - Tighten-only editing from the UI (API R10) moves to M13, next to the compliance record.

## Consequences

- The UI can draw curves without any new write path.
- Nothing in the browser can change a limit, so the rule "the AI system must never change live risk limits" (CLAUDE.md §11) has no UI surface to defend in M11.
