# Strategy Specifications — TF-1 and VB-1

> **Status:** **Both approved for M7 implementation** (owner, 2026-12-11), as independent strategies under one shared portfolio and risk architecture (ADR-0012). Approval does **not** cover live trading, data purchases or a capital commitment.
> **Implemented (M7):** `growalgo.strategies.tf1`, `growalgo.strategies.vb1`, shared rules in `growalgo.strategies.common`, allocation in `growalgo.portfolio.allocation`. Configs: `config/strategies/tf1.json`, `vb1.json` (version 1.0.0, spec defaults).
> **Clarifications made during implementation** are marked **[M7]** and explained in ADR-0012 §4.
> **Strategies:** TF-1 (trend following) and VB-1 (volatility breakout), both CONSOLIDATED_RESEARCH §5 Tier 1A.
> **Sources:** G06 Families 8 and 9; G09 (risk limits); G10 (validation); G12 and CONSOLIDATED_RESEARCH §10 (costs); ADR-0011 (adjusted data, features).
> **Epistemic rule:** no expected return, win rate or Sharpe ratio appears in this document. Each strategy states a hypothesis that M8 either supports or rejects.

---

## 0. What a reader needs first

- **Long-only, delivery (CNC), daily bars.** Indian cash equities cannot be held short overnight, and our data is end-of-day (free tier, C-18). Signals are computed after the close on day *t*; orders execute at the **open of day *t+1*** (G10 §3.1).
- **Neither strategy can be validated yet.** Each needs several years of daily history (§4). We hold 2 trading days. M7 can build and unit-test the strategy code, but **M8 needs the paid-data decision first** (§5, question Q1).
- **Free parameters are limited to 3 per strategy** (G10 §3.1: ≤ 3–4). Everything else is a fixed convention, chosen before any data is seen and never tuned. Every parameter value tried in M8 is counted, so the deflated Sharpe ratio (DSR) can correct for multiple testing.

---

## 1. Rules shared by both strategies

### 1.1 Universe (evaluated each day *t*, point in time)

| Rule | Value | Why |
|---|---|---|
| Series | `EQ` only | `BE` is trade-for-trade settlement, often under surveillance; no intraday netting |
| History | ≥ 260 bars of the stock in our data | Warm-up for the longest feature plus a margin |
| **[M7]** Gaps | a missing day inside the 20-day turnover window excludes the stock until it has 20 consecutive bars again | Conservative: a suspended stock is not liquid |
| Liquidity | median 20-day turnover ≥ ₹10 crore (raw) | Our order should be ≤ 1 % of a day's volume (G10 fill rule); at ₹1 lakh orders this leaves a wide margin |
| Price | raw close ≥ ₹50 | Tick size and circuit behaviour of very low-priced stocks; **raw**, because back-adjusted levels are not what traders saw (ADR-0011 §3) |
| Data quality | no `ca_review` bar in the lookback window (**[M7]** 260 bars) | Unresolved corporate actions would distort features |
| Locked bars | skip day *t+1* entry if day *t* bar had `open = high = low = close` | Proxy for a stock locked at its circuit limit; no realistic fill |

### 1.2 Market regime filter (no index data needed)

- An **equal-weight universe index** is built from our own adjusted closes: the mean of daily simple returns of all universe stocks, compounded.
- **New entries are allowed only when that index closes above its own 200-day SMA.** Exits are never blocked.
- Fixed convention, not tuned. G06 uses Nifty vs its 200-DMA. Our own index avoids a new data source, and both measure broad trend.
- **[M7]** Index members are stocks that met the liquidity and price rules at the previous close, with clean bars (no `ca_review`) on both days. The 260-bar history rule is not applied to members: it is for feature warm-up, and applying it would delay the first signal by about 260 more days. A day needs ≥ 20 members across the 200-day window, else no entries (data-quality guard).

### 1.3 Position sizing (scale-invariant)

Back-adjusted prices before an ex-date are scaled by future factors, so any **rupee** amount computed from them is wrong. Percentages are not. Therefore:

- `atr_pct(t) = ATR20_adj(t) / close_adj(t)` is a percentage, so the same value results whether or not the prices are adjusted.
- Stop distance in rupees = `k_stop × atr_pct(t) × ref_price`.
- Shares = `floor( min( r_trade × E / stop_distance , w_max × E / ref_price ) )`.
- **[M7]** `ref_price` is the **raw close of day *t***, not `raw_open(t+1)`: the quantity must be fixed before the open is known. If the fill price would push the notional above `w_max`, the fill simulator (M8) and the paper broker (M10) reduce the quantity; they never increase it. **[M9, owner decision F1]** For a limit order (VB-1) the money caps (weight, cash, strategy budget) divide by the limit price instead of `ref_price`, because that is the most the order can cost and what the risk gateway measures; the risk cap still uses the stop distance from `ref_price`.
- **[M7]** Further caps, applied by the shared allocator across both strategies combined (ADR-0012): participation ≤ 1 % of the signal day's volume, the 20 % cash floor, and a per-strategy budget (initially 5 positions and 50 % of equity each).
- Defaults (G09; M9 makes them binding):
  - `r_trade = 0.5 %` of equity risked per trade
  - `w_max = 10 %` per stock
  - at most 10 open positions
  - at least 20 % cash
- **Minimum notional ₹50,000 per order** (CONSOLIDATED_RESEARCH §10.3: flat ₹20 brokerage and the DP charge make smaller tickets uneconomic). If sizing gives less, the trade is skipped and the skip is recorded.

### 1.4 Execution and cost model (backtest and paper)

| Item | Model | Source |
|---|---|---|
| Fill price | next open, raw | G10 §3.1 |
| Explicit costs | full CNC stack: brokerage min(₹20, 0.1 %), STT 0.1 % each side, exchange, SEBI, stamp, GST, DP ₹20 + GST per sell | §10.1; re-verify rates in M8 |
| Slippage | 10 bps per side (TF-1), 20 bps per side (VB-1: breakout bars), plus a 1.5× stress run | G10 §3.3; [EST], no spread data on the free tier |
| Participation | order ≤ 1 % of the day's volume, else reduce size | G10 |
| Gap through stop | the exit fills at the next open, **not** at the stop level | the bar shows the gap; no optimistic fills |

### 1.5 Data columns: raw versus adjusted

| Use | Column |
|---|---|
| Features, signals, returns, stops (as %) | `adj_*` |
| Price filter, fill prices, rupee sizing, turnover | raw |

### 1.6 Out of scope for both

Shorting, F&O, intraday orders, leverage, averaging down, discretionary overrides.

---

## 2. TF-1 — Donchian trend following

| # | Dimension | Specification |
|---|---|---|
| 1 | Mathematical foundation | Time-series momentum: returns are positively autocorrelated at 1–12-month horizons (Moskowitz, Ooi & Pedersen 2012; Hurst, Ooi & Pedersen 2017). Breakout signal: `adj_close(t) > max(adj_high(t−N … t−1))`, a Donchian channel (`lag(rolling_max(adj_high, N), 1)` in our kernels). |
| 2 | Market hypothesis | **H1:** among universe stocks, a close above the prior *N*-day high, in a rising market regime, is followed by a higher mean 60-day net return than random universe entries on the same dates. **H0:** no difference after costs. Most evidence is from US and global markets; NSE is untested by us. |
| 3 | Required data | Adjusted daily OHLCV, EQ series, ≥ 5 years (≥ 10 preferred) for validation. Survivorship-free: bhavcopy archives include stocks later delisted, which ours will if bought as history (§5 Q1). Corporate-action factors over the same period. |
| 4 | Features | `rolling_max(adj_high, N)` lagged 1; `atr(adj_high, adj_low, adj_close, 20)`; `sma(universe_index, 200)`; 20-day median turnover (raw). All exist in `growalgo.features` except the median, which M7 adds. |
| 5 | Entry | At close *t*: universe rule ✓, regime ✓, breakout ✓, not already held, a free slot exists. Buy at the open of *t+1*. When more candidates than free slots exist, rank by `(adj_close − channel) / ATR20` (strongest breakout first), a fixed rule. |
| 6 | Exit | **Chandelier trailing stop:** exit at the next open when `adj_close(t) < highest adj_close since entry − k_stop × ATR20(t)`. No profit target, so winners run. Also exit if the stock leaves the universe for 5 consecutive days (illiquid or `ca_review`). **[M7]** "Since entry" starts at the fill day's close. On a day with no bar, or after an unresolved corporate action, the stop is not evaluated and the day is reported; the universe rule then ends the position within 5 sessions. ATR is carried forward over data gaps so a gap never disables the stop. |
| 7 | Position sizing | §1.3 with `k_stop` as below. |
| 8 | Risk controls | Initial stop = entry − `k_stop × ATR` (same rule as the trail). §1.3 caps. The M9 risk engine has the final say (daily loss, drawdown throttle, kill switch). Stops are evaluated at the close: no intraday stop orders in M7. |
| 9 | Holding period | Weeks to months, set by the trail. Not targeted. |
| 10 | Trading frequency | Low: a few entries a month across the universe; most days no orders. |
| 11 | Transaction costs | CNC about 29 bps round trip at ₹1 lakh plus DP. Low sensitivity because holds are long, but measured, not assumed. |
| 12 | Slippage | 10 bps per side (§1.4) plus stress. Gaps on exit (result days, budget, elections) are the larger risk. |
| 13 | Failure scenarios | Sideways markets (repeated small stopped-out losses); V-shaped crashes (open profit lost before the trail reacts); gap-downs through the stop; crowded momentum unwinds; upper-circuit locks that prevent entry. |
| 14 | Historical validation | M8, Stage A vectorised screen, then Stage B event-driven: discovery 50 %, walk-forward 30 %, locked holdout 20 % (touched once). Benchmarks: equal-weight universe buy-and-hold, and random entries with the same exit rule. Regime breakdown (≥ 4 regimes). Gates: DSR ≥ 0.95, PBO ≤ 0.25, WFE ≥ 0.5, positive net expectancy on the holdout. |
| 15 | Out-of-sample and paper | Holdout as above. Then ≥ 3 months of paper trading (M10) with live daily data, comparing realised versus modelled costs and fills. |

**Free parameters (2):**
- `N` (breakout lookback) ∈ {20, 55, 100}
- `k_stop` ∈ {2.5, 3.0, 3.5}

That is 9 combinations, all counted for the DSR.

**Fixed conventions:** ATR 20, regime SMA 200, ranking rule, universe rules.

---

## 3. VB-1 — volatility squeeze breakout

| # | Dimension | Specification |
|---|---|---|
| 1 | Mathematical foundation | Volatility clustering (Engle 1982; Bollerslev 1986): quiet periods are followed by expansion. A breakout from compression picks the direction of that expansion. Compression = `atr_pct(t)` in the bottom *q* percentile of its own last 120 days. Breakout = `adj_close(t) > EMA20(t) + k_band × ATR20(t)` (upper Keltner band). |
| 2 | Market hypothesis | **H2:** an upward Keltner breakout that follows compression and comes with unusual volume is followed by a higher mean 10-day net return than random universe entries on the same dates. **H0:** no difference after costs. The academic evidence for clustering is strong. Evidence that *breakouts from it* are profitable after costs is weaker than for momentum, so this hypothesis is weaker. |
| 3 | Required data | As TF-1. ≥ 5 years. Volume must be reliable (bhavcopy `TtlTradgVol`). |
| 4 | Features | `atr` 20, `ema` 20, `volume_zscore` 20, and **rolling percentile** of `atr_pct` over 120 days, a new causal kernel M7 adds with the same causality tests. |
| 5 | Entry | At close *t*: universe ✓, regime ✓, compression on day *t−1* (`pct_rank(atr_pct) ≤ q`), breakout on day *t*, `volume_zscore(t) ≥ 1.0`. Buy at the next open, **unless** that open gaps more than `1 × ATR20` above the signal close: don't chase. **[M7]** Implemented as a limit price `raw close × (1 + atr_pct)`; an unfilled order is a recorded miss. Volume z-score uses adjusted volume, so a split is not a spike. Ranking for scarce slots: highest volume z-score. |
| 6 | Exit | First of: (a) chandelier stop `highest adj_close since entry − 2 × ATR20(entry)`; (b) **time stop** after `T_max` trading days; (c) close below EMA20. Exit at the next open. **[M7]** `ATR20(entry)` is the signal day's ATR. The time stop fires at the close of the `T_max`-th session held (fill day = 1), even on a day without a bar. Price exits are not evaluated on a missing bar or after an unresolved corporate action. |
| 7 | Position sizing | §1.3 with stop distance `2 × max(atr_pct, 1.5 %)`. The **volatility floor** stops a compressed ATR from creating an oversized position (G06 Family 9 #7). |
| 8 | Risk controls | As TF-1, plus the floor and the gap filter. |
| 9 | Holding period | 3–20 trading days (capped by `T_max`). |
| 10 | Trading frequency | Moderate: more entries than TF-1. More trades mean more statistical evidence sooner, and more costs. |
| 11 | Transaction costs | Same per trade, about 29 bps, but paid more often. Higher sensitivity: the average trade must clear roughly 70 bps (costs plus 2 × 20 bps slippage) before it is profitable. |
| 12 | Slippage | 20 bps per side; breakout bars attract other buyers. Upper-circuit days are common for small breakouts, so expect missed fills (record them, don't fill them). |
| 13 | Failure scenarios | False breakouts that reverse at once; news gaps; over-sizing from compressed ATR (mitigated by the floor); circuit-limited stocks; high-volatility regimes where compression never occurs. |
| 14 | Historical validation | As TF-1. Add a test that the floor and gap-filter results are stable across walk-forward windows (G06 Family 9 #15). |
| 15 | Out-of-sample and paper | As TF-1. VB-1 produces more paper trades per month, so the comparison with the cost model converges faster. |

**Free parameters (3):**
- `q` (compression percentile) ∈ {10 %, 20 %, 30 %}
- `k_band` ∈ {1.5, 2.0}
- `T_max` ∈ {10, 20}

That is 12 combinations, all counted for the DSR.

**Fixed conventions:** ATR/EMA 20, percentile window 120, volume z ≥ 1.0, floor 1.5 %, gap filter 1 ATR, trail 2 ATR.

---

## 4. Comparison

| Aspect | TF-1 | VB-1 |
|---|---|---|
| Evidence base | Strong, decades and many markets (mostly non-Indian) | Clustering well established; breakout profitability less so |
| Hypothesis strength | Stronger prior | Weaker prior |
| Trades | Few | More |
| Cost sensitivity | Low | Moderate: needs about 70 bps average gross per trade |
| Warm-up before the first signal | about 260 days (55-day channel, 200-day regime) | about 260 days (120-day percentile, 200-day regime) |
| Speed of paper-trading evidence | Slow: months for a meaningful sample | Faster |
| NSE-specific hazards | Gap-downs through stops; crowded momentum | Circuit locks on breakout days; gap-ups (filtered) |
| Free parameters (DSR trials) | 2 (9 combinations) | 3 (12 combinations) |
| New code needed | median turnover, universe index, strategy | the same, plus a rolling-percentile kernel |

**Recommendation:** build **TF-1 first**. Its hypothesis has the stronger prior and the lower cost sensitivity, and it needs fewer tunable choices: all three are what CLAUDE.md asks us to optimise. VB-1 makes a good second strategy. Its returns should be only weakly correlated with TF-1's, which matters for M15. That correlation must be measured, not assumed.

Both share §1 (universe, regime, sizing, costs). Whichever is first, that code is reused.

---

## 5. Owner answers (2026-12-11)

| # | Question | Answer | Follow-up |
|---|---|---|---|
| **Q1** | Historical data | Not decided. Don't block M7. Before M8, evaluate legitimate providers and present the options before any purchase. | `docs/research/HISTORICAL_DATA_OPTIONS.md` (first pass) |
| **Q2** | Capital | ₹5 lakh is **not** approved. Capital stays configurable; paper trading and simulations establish the requirement. | No capital amount in any config; the allocator works from the book's equity |
| **Q3** | Surveillance lists | Investigate the official NSE classifications. Recommend an exclusion policy with its data source and update frequency **before** implementation. | `docs/research/NSE_SURVEILLANCE_LISTS.md` (recommendation awaiting approval) |

## 6. M7 delivery

See `docs/milestones/M7_STATUS.md`. No backtest results exist; M8 tests the hypotheses on real history, with costs.
