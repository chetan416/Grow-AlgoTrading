# ADR-0011: Corporate-Action Adjustment and the Feature Library

- **Status:** Accepted (M6, 2026-12-11; owner approval 2026-12-11)
- **Owner decision:** corporate actions come from NSE's corporate-actions CSV, downloaded by hand into `data/inbox/` (2026-12-11)
- **Sources:** CONSOLIDATED_RESEARCH §5 (adjusted data non-negotiable), A9, C-18; matrix T-29 (adjustment), T-30 (one feature library), T-31 (causality); G06, G10 §3.1; ADR-0006, ADR-0010

## Context

The first real bhavcopies showed why adjustment is needed. KAPSTON closed at 691.9 and opened next day at 138.05, consistent with a 1:5 split or bonus. Unadjusted, a backtest sees a −80% loss that never happened.

The fix cannot come from price data alone:

- NSE's `PrvsClsgPric` is **not** adjusted on the ex-date: KAPSTON's 2026-12-10 row says 691.9.
- The `bar.price_jump` flag (> 20%) is not a corporate-action detector:
  - ENCUBE (+52%) and MONOMARK (+24%) are real moves.
  - A 1:10 bonus (−9%) never trips it.

## Decision

### 1. Corporate actions are facts; adjustment factors are derived

- P1 recognises NSE's corporate-actions CSV in the inbox by its header (`SYMBOL`, `SERIES`, `PURPOSE`, `EX-DATE`, ...), not by its file name.
- Rows are stored as published in an append-only `corporate_actions` table in `market.db`. Downloads overlap, so the natural key `(symbol, series, ex_date, purpose)` de-duplicates them.
- **Raw bars are never modified.** Adjusted prices are calculated when read.

### 2. Classifying the purpose text, conservatively

NSE describes each action in free text, for example `Bonus 4:1` or `Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share`. Combined actions are separated by `/`, but not by the `/` in `10/-`.

| Kind | Pattern | Price factor (applied to prices **before** the ex-date) |
|---|---|---|
| BONUS | `Bonus a:b` (a new for every b held) | b / (a + b) |
| SPLIT | `Split ... From Rs X ... To Rs Y` | Y / X (must be < 1) |
| CONSOLIDATION | `Consolidation ... From Rs X ... To Rs Y` | Y / X (must be > 1) |
| DIVIDEND | `Dividend - Rs D` | none; amount kept for total-return work (M8) |
| INFO (buy-back) | `Buy Back` | none: tendered shares are cancelled at the offer price; the remaining shares' prices are unaffected |
| REVIEW | rights, demerger, merger, amalgamation, scheme of arrangement, capital reduction; or a split/bonus whose numbers cannot be read | none; **held for the owner** |
| INFO | everything else (AGM, interest, redemption, ...) | none |

- A REVIEW action is never guessed. Every bar of that symbol in a query range that spans a REVIEW action carries `ca_review = true`. Strategies must exclude such bars.
- The owner resolves a REVIEW action in `config/corporate_action_overrides.json`, a git-tracked, reviewable file. Each entry gives `symbol`, `ex_date`, `price_factor` and a mandatory `reason`. An override replaces every NSE-derived adjusting action for that symbol and date.

### 3. Adjusted reads (back-adjustment)

- `HistoryReader.adjusted_bars(start, end, as_of=end)` multiplies OHLC and previous close by the product of all APPLIED factors with `trade_date < ex_date <= as_of`. Volume is divided by the same product.
- Adjustment matches on **symbol only**: a stock can move between EQ and BE without its share count changing.
- The resolved action table is exported to `history/corporate_actions.parquet`. Its fingerprint covers the stored rows, the overrides file and `RULES_VERSION`, so the export is rebuilt when any of them changes.
- **Look-ahead caveat.** Back-adjusting with factors known at `as_of` leaves *returns* correct at every date, because the ratio between two bars is unchanged. *Price levels* before an ex-date are not what traders saw on that day. Rules that use price levels (minimum price, rupee position sizing) must use **raw** prices. Both are in the same row.

### 4. Consistency checks (`quantpilot-data corporate-actions`)

- **Unexplained jump:** a `bar.price_jump` with no corporate action that day. Usually a real move; listed for awareness.
- **Factor mismatch:** after adjustment, the previous close and the ex-date open still differ by more than 25%. The factor is probably wrong, or a second action is missing.
- **REVIEW queue:** actions waiting for the owner.

### 5. Feature library (`growalgo.features`)

- Pure NumPy functions on float64 1-D arrays, one symbol at a time (ADR-0006). The same functions are used by backtests and the live engine; nothing else computes features (T-30).
- **Causal by construction.** Output at index *t* uses only inputs at indices ≤ *t*. Property tests mutate every input after *t* and assert the output up to *t* is unchanged (T-31).
- **Warm-up and gaps are NaN, never guessed.** The first `lookback − 1` outputs are NaN, and any window containing a NaN gives NaN. A suspended stock produces no feature instead of a stale one.
- Each feature has a `FeatureSpec` (name, inputs, parameters, lookback), so a strategy knows how much history it needs.
- **Initial set:** only what the Tier 1A candidates need (trend following and volatility breakout, CONSOLIDATED_RESEARCH §5):
  - log and simple returns
  - SMA, EMA
  - rolling max/min (Donchian)
  - true range, ATR (Wilder)
  - rolling volatility (annualised with 252 days)
  - volume z-score
- A panel helper turns Arrow bars into a dates × symbols matrix with NaN for missing days, for cross-sectional work.

## Consequences

- Backtests (M8) see adjusted returns. Every adjustment is traceable to an NSE row or an owner override with a reason.
- The owner adds one manual download, NSE's corporate-actions CSV, roughly weekly. Missing a download shows up as an unexplained jump.
- Rights issues are not adjusted automatically; they are held for review. Total-return (dividend) adjustment is deferred to M8.
- History before the owner started downloading is still unavailable. The paid-data decision before M8 stands.

## Alternatives considered

- **Infer factors from price jumps:** rejected; confuses real moves with actions and misses small ones.
- **Mutate stored bars:** rejected; destroys the audit trail, and a wrong factor becomes unrecoverable.
- **pandas or TA-Lib indicators:** TA-Lib needs a C build (no arm64 wheel policy, ADR-0006). pandas rolling functions are fine for analysis, but the live path must not depend on dataframe semantics (NaN handling, alignment).
