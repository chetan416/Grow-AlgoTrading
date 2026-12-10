# Deliverable 6: Mathematical Strategy Specifications (Module 4)

> **Scope & Epistemic Standard:** Every strategy family below is specified across all **15 required quantitative dimensions**. Zero historical win rates, Sharpe ratios, or expected returns are invented. All formulas assume discrete causal indexing where bar $t$ closes strictly before order dispatch at $t+1$ (or $t + \Delta_{\text{API}}$).

---

## Common Notation & Risk Sizing Primitives

Let:
- $P_{i,t}^o, P_{i,t}^h, P_{i,t}^l, P_{i,t}^c, V_{i,t}$ denote Open, High, Low, Close, and Volume of instrument $i$ at bar $t$.
- $\text{ATR}_{i,t}(n)$ denote Wilder's $n$-period Average True Range computed strictly up to bar $t$:
  $$\text{TR}_{i,t} = \max\left(P_{i,t}^h - P_{i,t}^l,\; |P_{i,t}^h - P_{i,t-1}^c|,\; |P_{i,t}^l - P_{i,t-1}^c|\right)$$
- $E_t$ denote total strategy equity allocated by the Portfolio Manager, $r_{\text{trade}} \in [0.0025, 0.01]$ denote max fractional equity risk per trade (e.g., $0.5\%$), and $c_{\text{rt}}$ denote estimated round-trip friction (statutory + brokerage + spread + slippage).
- Volatility-normalized fractional risk sizing with notional cap:
  $$Q_{i,t} = \left\lfloor \min\left(\frac{r_{\text{trade}} \cdot E_t}{|P_{\text{entry}} - P_{\text{stop}}|},\; \frac{w_{\max} \cdot E_t}{P_{\text{entry}}}\right) \right\rfloor_{\text{lot/unit}}$$
  where $w_{\max}$ is the hard single-position exposure cap enforced by the Independent Risk Engine.

---

## Strategy Family 1: Intraday Momentum (Time-Series & Cross-Sectional)

1. **Mathematical Foundation:** Autocorrelation of intraday returns during institutional order-splitting regimes (Gao, Han, Li & Zhou, 2018, *Journal of Financial Economics*, documented intraday momentum where early session return predicts late-session continuation due to informed trading & late-day portfolio rebalancing). Expressible via standardized intraday return $z_{i,t} = \frac{r_{i,[t_0, t]}}{\hat{\sigma}_{i,\text{tod}}(t)}$ where $\hat{\sigma}_{i,\text{tod}}(t)$ is trailing 20-day standard deviation at the exact same minute-of-day $t$.
2. **Market Inefficiency Exploited:** Slow price discovery from institutional VWAP/TWAP child-order execution and retail underreaction to opening corporate news/earnings surprises.
3. **Required Market Data:** Synchronized 5-minute or 15-minute OHLCV for liquid NSE F&O-listed stocks (`Nifty 100/200` with tight spreads); India VIX / Nifty index intraday filter. *(Note: Groww gives only 3 months intraday history — requires external vendor multi-year 5m data for backtest.)*
4. **Signal Generation:** At checkpoint $t_k$ (e.g., 10:00 IST or 14:30 IST), compute cumulative return from previous close $r_{i,t_k} = \ln(P_{i,t_k}^c / P_{i,\text{prev close}}^c)$ adjusted for time-of-day volatility $z_{i,t_k} = r_{i,t_k} / \hat{\sigma}_{i,\text{tod}}(t_k)$ and relative volume $\text{RVOL}_{i,t_k} = \frac{\sum_{\tau \le t_k} V_{i,\tau}}{\overline{V}_{i,20d}(t_k)}$.
5. **Entry Conditions:** Long if $z_{i,t_k} > \theta_{\text{enter}}$ (e.g., $1.5$), $\text{RVOL}_{i,t_k} > 1.5$, price above intraday VWAP, spread $\le 5\text{ bps}$, and Nifty index is not in opposing panic drawdown. Short (`MIS`) symmetrically if $z_{i,t_k} < -\theta_{\text{enter}}$ and below VWAP.
6. **Exit Conditions:** Time-based forced exit at `15:10 IST` (ahead of Groww `MIS` auto-square-off), trailing VWAP/EMA cross exit, or stop-loss/target trigger.
7. **Position Sizing:** Volatility-adjusted risk unit $Q_{i,t} = \lfloor \frac{r_{\text{trade}} \cdot E_t}{k_{\text{sl}} \cdot \text{ATR}_{i,5m}} \rfloor$ capped at `w_max`, ensuring notional per order $\ge$ ₹50,000–₹1,00,000 so ₹40 round-trip Groww brokerage stays $\le 4\text{–}8\text{ bps}$.
8. **Stop-Loss Logic:** Hard initial stop at $P_{\text{entry}} \mp k_{\text{sl}} \cdot \text{ATR}_{i,5m}(14)$ (using Groww `SL` order or `OCO` leg) plus time-stop if no follow-through after $M$ bars.
9. **Trading Frequency:** Low-moderate; ~1 to 6 trades/day across a curated 20–50 stock watchlist.
10. **Expected Holding Period:** 30 minutes to 5 hours (intraday only).
11. **Transaction Cost Sensitivity:** Moderate-High. On `MIS`, round-trip statutory+brokerage is ~`7–10 bps` at ₹1L trade size; gross average edge per trade must comfortably exceed ~`25–30 bps` after adverse selection.
12. **Slippage Sensitivity:** Moderate. Signals cluster around news/momentum bursts when spreads temporarily widen; limit orders risk non-fill on winners (selection bias), while market orders absorb spread + impact.
13. **Failure Modes:** Mean-reverting choppy range days ("stop-hunting" around VWAP); sudden macro/RBI headline reversals; `MIS` forced liquidation penalty if API disconnects before 15:15 IST.
14. **Market Regimes Where It Fails:** Low-volatility sideways consolidation and high-correlation dispersionless chop.
15. **Backtesting Methodology:** Multi-year (5+ years) external 5-minute NSE cash bars (survivorship-free or F&O constituent list), strict 1-bar causal delay + 2-tick slippage model, Walk-Forward validation (12m IS / 3m OOS).

---

## Strategy Family 2: Opening Range Breakout (ORB)

1. **Mathematical Foundation:** Volatility expansion from early price discovery imbalance (Crabel, 1990; empirically tested on US/equities by Zarattini, Aziz & Barbon, 2024, *SSRN / Swiss Finance Institute*, showing ORB combined with Relative Volume exhibits persistent positive drift when stocks experience high opening participation). Let opening range over first $N$ minutes ($N \in \{5, 15, 30\}$ from `09:15 IST`) be $H_{\text{OR}} = \max_{\tau \in [09:15, 09:15+N)} P_\tau^h$, $L_{\text{OR}} = \min_{\tau} P_\tau^l$, width $R_{\text{OR}} = H_{\text{OR}} - L_{\text{OR}}$.
2. **Market Inefficiency Exploited:** Overnight order accumulation (09:00–09:08 pre-open + post-open institutional rebalancing) resolves asymmetrically once opening inventory imbalances clear.
3. **Required Market Data:** 1-min or 5-min OHLCV (`09:15` to `15:30`), 14-day Daily ATR, 20-day opening-window average volume.
4. **Signal Generation:** Normalized range compression ratio $\kappa_i = \frac{R_{\text{OR}, i}}{\text{ATR}_{i,\text{daily}}(14)}$ and opening Relative Volume $\text{RVOL}_{\text{open}, i} = \frac{V_{\text{OR}, i}}{\overline{V}_{\text{OR}, i, 20d}}$.
5. **Entry Conditions:** Filter for stocks with $\text{RVOL}_{\text{open}, i} \ge \theta_{\text{vol}}$ (e.g., $2.0$) and reasonable range ($\kappa_i \in [0.15, 0.70]$ so the range isn't already exhausted). Enter Long (`MIS`) if bar close after $09:15+N$ exceeds $H_{\text{OR}} + \delta_{\text{tick}}$; Short (`MIS`) if bar close breaks below $L_{\text{OR}} - \delta_{\text{tick}}$. Maximum 1 entry per side per symbol per day (prevents whipsaw churn).
6. **Exit Conditions:** Square off all `MIS` positions at `15:10–15:15 IST` (no overnight gap risk), or hit `OCO` profit target / stop-loss.
7. **Position Sizing:** Fixed fractional risk where stop distance $d = \min(R_{\text{OR}}, k \cdot \text{ATR}_{\text{daily}})$; $Q = \lfloor (r_{\text{trade}} \cdot E_t) / d \rfloor$.
8. **Stop-Loss Logic:** Placed at opposite OR boundary (or OR midpoint if $R_{\text{OR}}$ is wide, e.g., $L_{\text{OR}}$ or $\frac{H_{\text{OR}}+L_{\text{OR}}}{2}$) via Groww `SL`/`OCO` immediately upon entry confirmation.
9. **Trading Frequency:** Strictly bounded: at most 1–2 trades/day on qualifying `RVOL` stocks (~2–8 portfolio trades/day).
10. **Expected Holding Period:** 30 minutes to ~6 hours (intraday).
11. **Transaction Cost Sensitivity:** Moderate. Single entry + single exit per day keeps turnover contained; ₹20 flat brokerage requires min notional $\ge$ ₹50k/order.
12. **Slippage Sensitivity:** High *at breakout trigger tick*! Many participants watch `09:30` / `09:45` breakouts simultaneously — market orders suffer breakout slippage; `SL-Limit` orders with small tolerance buffer prevent chasing thin spikes.
13. **Failure Modes:** "Fakeout" liquidity sweeps at `09:30 IST` followed by immediate mean reversion inside the opening range; gap-and-crap reversals; API rate congestion at exact `09:30:00` bar close.
14. **Market Regimes Where It Fails:** Low-volume holiday/pre-budget lull, post-event range-bound digestion days, or extreme gap days ($\kappa_i > 0.8$).
15. **Backtesting Methodology:** External 5-year 1m/5m NSE bars; simulate realistic spread + breakout slippage (`>= 1–2 ticks` + volume impact); explicitly test sensitivity to breakout offset and `SL-Limit` fill failure rate.

---

## Strategy Family 3: Volume Breakout

1. **Mathematical Foundation:** Volume-return linkage (Karpoff, 1987; Gervais, Kaniel & Mingelgrin, 2001, *Journal of Finance* — *"The High-Volume Return Premium"*). Unusually high abnormal volume ($\text{RVOL}_{i,t} = V_{i,t} / \text{EMA}_{20}(V_{i,t-1})$) accompanied by a price expansion beyond $N$-day high signals institutional accumulation/news shock rather than random noise.
2. **Market Inefficiency Exploited:** Institutional block accumulation cannot hide in volume; persistent attention/herding and fundamental repricing sustain directional drift over subsequent sessions.
3. **Required Market Data:** Multi-year Daily (or 60m) OHLCV across Nifty 200 / Nifty 500; corporate action adjustments (bonus/split-adjusted prices & volumes!).
4. **Signal Generation:** Volume z-score $Z_{V,i,t} = \frac{\ln V_{i,t} - \mu_{\ln V, 60}}{\sigma_{\ln V, 60}}$ and price breakout score $B_{i,t} = \frac{P_{i,t}^c - \max_{\tau \in [t-L, t-1]} P_{i,\tau}^h}{\text{ATR}_{i,t}(20)}$.
5. **Entry Conditions:** Daily close (evaluated at `15:20 IST` for `CNC` entry before close or next-day `09:16 IST` open) triggers Long if $Z_{V,i,t} \ge 2.0$, $P_{i,t}^c > \max_{[t-L, t-1]} P^h$ ($L \in [20, 50]$), close is in top 30% of daily bar range (`IBS >= 0.70`), and minimum median daily turnover $\ge$ ₹25 Crore (ensures liquidity).
6. **Exit Conditions:** Trailing Chandelier stop $P^c < \max_{\tau \ge t_{\text{entry}}} P_\tau^h - m \cdot \text{ATR}(20)$, trailing EMA(20) close breach, or time-decay exit if price stagnates after $T_{\max}$ days.
7. **Position Sizing:** Inverse-ATR volatility parity: $Q_i = \lfloor \frac{r_{\text{trade}} \cdot E_t}{m \cdot \text{ATR}_{i,t}(20)} \rfloor$, max weight $w_{\max} \le 10\%$, sector cap $\le 25\%$.
8. **Stop-Loss Logic:** Initial hard stop at $\max(P_{\text{entry}} - m \cdot \text{ATR}_{i,t},\; P_{\text{breakout bar low}})$ enforced via Groww `GTT` (note: delivery `CNC` stops must account for overnight gap risk!).
9. **Trading Frequency:** Low (~2–10 new positions/month depending on universe and breadth).
10. **Expected Holding Period:** 5 to 45 trading days (`CNC` delivery swing/positional).
11. **Transaction Cost Sensitivity:** Low. `0.1%` buy STT + `0.1%` sell STT + DP charge (`₹20 + GST`) + `0.015%` buy stamp = ~`22–25 bps` total round-trip statutory cost is easily absorbed if average swing excursion is multi-percent.
12. **Slippage Sensitivity:** Low if entered near 15:20–15:25 close or via limit orders; moderate on next-day gap opens.
13. **Failure Modes:** Distribution blow-off tops (retail climax volume right at resistance followed by sharp reversal); earnings-gap-down skipping over `GTT` trigger price.
14. **Market Regimes Where It Fails:** Secular bear markets and high-correlation risk-off selloffs where breakouts fail systematically (mitigated by Nifty 50 > 200-DMA breadth/regime filter).
15. **Backtesting Methodology:** 10+ year NSE daily survivorship-free dataset (including delisted stocks & exact bonus/split adjustment); test using next-day open (`09:15`) vs `15:20` close proxy; purged walk-forward CV.

---

## Strategy Family 4: VWAP-Based Strategies (Reversion & Pullback)

1. **Mathematical Foundation:** Volume-Weighted Average Price from market open $t_0 = \text{09:15 IST}$:
   $$\text{VWAP}_{i,t} = \frac{\sum_{\tau=t_0}^{t} P_{i,\tau}^{\text{typ}} \cdot V_{i,\tau}}{\sum_{\tau=t_0}^{t} V_{i,\tau}}, \quad P_{i,\tau}^{\text{typ}} = \frac{P_{i,\tau}^h + P_{i,\tau}^l + P_{i,\tau}^c}{3}$$
   Anchored standard deviation bands: $\sigma_{\text{vwap}, t} = \sqrt{\frac{\sum_{\tau=t_0}^t V_\tau (P_\tau^{\text{typ}} - \text{VWAP}_t)^2}{\sum_{\tau=t_0}^t V_\tau}}$. Execution theory (Berkowitz, Logue & Noser, 1988; Madhavan, 2002) establishes VWAP as the benchmark for institutional execution schedules.
2. **Market Inefficiency Exploited:** Two distinct sub-mechanisms:
   - *(a) VWAP Mean Reversion (Range Regimes):* Temporary liquidity shocks push price $> 2\sigma_{\text{vwap}}$ away from institutional fair-value anchor before inventory mean-reverts.
   - *(b) VWAP Pullback (Trend Regimes):* Institutional VWAP algos bid aggressively when price pulls back toward intraday VWAP along an established trend.
3. **Required Market Data:** Continuous intraday 1m ticks/candles from `09:15:00 IST` (missing early morning minutes permanently biases cumulative VWAP for the entire day!).
4. **Signal Generation:** $z_{\text{vwap}, i, t} = \frac{P_{i,t}^c - \text{VWAP}_{i,t}}{\sigma_{\text{vwap}, i, t}}$ combined with intraday trend slope $\beta_{\text{vwap}} = \text{slope}(\text{VWAP}_{t-k:t})$ or higher-timeframe directional bias.
5. **Entry Conditions (Pullback Variant — preferred over blind fading):** If $\beta_{\text{vwap}} > 0$ (uptrend day) and $P_{i,t}^l \le \text{VWAP}_{i,t} + 0.25\sigma_{\text{vwap}}$ with reversal candle close $> \text{VWAP}_{i,t}$ after `10:00 IST`, enter Long (`MIS`). *(Avoid pure contrarian VWAP fading on high-RVOL breakout days.)*
6. **Exit Conditions:** Target at $+1.5\sigma_{\text{vwap}}$ to $+2.0\sigma_{\text{vwap}}$ or end-of-day flat at `15:10 IST`.
7. **Position Sizing:** Volatility-adjusted based on intraday $\sigma_{\text{vwap}}$ or `ATR(5m)`.
8. **Stop-Loss Logic:** Hard stop at $\text{VWAP}_{i,t} - 1.0\sigma_{\text{vwap}}$ (for pullback) or fixed $k \cdot \text{ATR}_{5m}$; immediate exit if $\text{VWAP}$ slope flips against trade.
9. **Trading Frequency:** Moderate (~2–6 trades/day across watchlist).
10. **Expected Holding Period:** 20 minutes to 3 hours.
11. **Transaction Cost Sensitivity:** Moderate-High on reversion variant (smaller target excursion vs trend days).
12. **Slippage Sensitivity:** Moderate; must verify `GrowwFeed` reconnection never drops volume bars after `09:15` (if disconnected, re-seed VWAP from `/v1/historical/candles` `1m`!).
13. **Failure Modes:** Corrupted intraday volume sums after WebSocket drop; fading a genuine institutional trend day (unlimited loss without hard stops).
14. **Market Regimes Where It Fails:** Pure reversion fails in strong directional trend days; pullback fails in low-volume mean-reverting chop.
15. **Backtesting Methodology:** External multi-year 1-min NSE data; strict intraday VWAP accumulation starting `09:15` per session; test sensitivity to regime classification (ADX/RVOL trend vs range).

---

## Strategy Family 5: Mean Reversion (Short-Horizon Pullback / OU Process)

1. **Mathematical Foundation:** Modeling short-term stationary residual/detrended log-prices $X_{i,t} = \ln P_{i,t} - \mu_{i,t}$ via a discrete **Ornstein-Uhlenbeck (OU)** process:
   $$dX_t = \theta(\mu - X_t)dt + \sigma\, dW_t, \quad \text{Half-life } \tau_{1/2} = \frac{\ln 2}{\theta}$$
   Empirical grounding: Short-horizon liquidity reversal (Jegadeesh, 1990; Lehmann, 1990; Lo & MacKinlay, 1990) where 1–5 day losers rebound as market-maker inventory pressure dissipates, conditioned on absence of fundamental structural collapse.
2. **Market Inefficiency Exploited:** Short-term forced selling (margin calls, stop runs, ETF/index rebalancing flows) temporarily depresses price below slow fair value in liquid large caps.
3. **Required Market Data:** Multi-year Daily OHLCV (corporate-action adjusted) for Nifty 100 / Nifty 200; sector/index trend regime filter.
4. **Signal Generation:** Multi-day short-term oversold composite: e.g., $2$-period or $3$-period Wilder RSI ($< 10\text{–}15$), or Bollinger/Z-score $z_{i,t} = \frac{P_{i,t}^c - \text{SMA}_{20}(P_{i,t}^c)}{\sigma_{20}(P_{i,t}^c)} < -2.0$, paired with structural uptrend filter $P_{i,t}^c > \text{SMA}_{200}(P_{i,t}^c)$ (avoids catching falling knives / bankruptcies).
5. **Entry Conditions:** Long `CNC` (at `15:20 IST` or next open) when $P_{i,t}^c > \text{SMA}_{200}$, $\text{RSI}_2(P_{i,t}^c) < 10$, $z_{i,t} < -1.8$, and no major impending earnings/corporate restructuring event within $T_{\max}$ days (or event filter).
6. **Exit Conditions:** Exit on recovery above $\text{SMA}_5(P^c)$ or $\text{RSI}_2 > 70$ or time-stop at $T_{\max} = 7\text{–}10$ trading days.
7. **Position Sizing:** Volatility-scaled across up to $N_{\max} = 8\text{–}10$ concurrent slots so idiosyncratic single-stock earnings shocks are capped (`<= 0.5%` portfolio equity risk per slot).
8. **Stop-Loss Logic:** Catastrophe stop at $P_{\text{entry}} - 2.5 \cdot \text{ATR}(14)$ or breach of $\text{SMA}_{200}$ buffer; **critical warning**: tight stops *hurt* mean-reversion expectancy by cutting right at peak overshoot, so wide catastrophe stops + small initial position weights are mathematically superior.
9. **Trading Frequency:** Moderate (~5–15 round-trips/month).
10. **Expected Holding Period:** 2 to 8 trading days (`CNC`).
11. **Transaction Cost Sensitivity:** **Moderate-High for `CNC`!** Delivery STT (`0.1%` buy + `0.1%` sell = `20 bps`) + stamp (`1.5 bps`) + exchange/DP/GST = **~24 bps round-trip**! Mean reversion trade expected gross gain MUST exceed ~`60–80 bps` to yield robust net profit after slippage.
12. **Slippage Sensitivity:** Low-Moderate (entering via limit orders near close or passively into sell-off liquidity often captures positive/zero spread!).
13. **Failure Modes:** Structural fundamental breakdown (fraud, SEBI ban, credit default, earnings shock — "catching a falling knife"); high-correlation market crashes triggering simultaneous max positions.
14. **Market Regimes Where It Fails:** Sustained bear markets (Nifty < 200-DMA, cascading liquidations) where oversold gets much more oversold.
15. **Backtesting Methodology:** **Survivorship-bias-free** historical NSE dataset is **NON-NEGOTIABLE** here (testing long-only mean reversion on *current* Nifty 100 members creates massive upward survivorship bias because historical companies that crashed and dropped out are missing!). Must model full `24 bps+` delivery friction.

---

## Strategy Family 6: Pairs Trading (Cointegration / Spread Mean Reversion)

1. **Mathematical Foundation:** Cointegration framework (Engle & Granger, 1987; Gatev, Goetzmann & Rouwenhorst, 2006, *Review of Financial Studies*; Vidyamurthy, 2004). Two log-price series $\ln P_{A,t}, \ln P_{B,t}$ (typically same NSE sector, e.g., HDFCBANK vs ICICIBANK, TCS vs INFY) are $I(1)$ individually, yet a linear combination (spread) is $I(0)$ stationary:
   $$S_t = \ln P_{A,t} - \beta_t \ln P_{B,t} - \alpha_t$$
   Estimated dynamically via **Kalman Filter** (to adapt to slow hedge-ratio drift) or rolling OLS with ADF / Johansen stationarity test ($p < 0.05$) and OU half-life check ($\tau_{1/2} \in [2, 20]$ days).
2. **Market Inefficiency Exploited:** Temporary idiosyncratic demand/supply shocks between close economic substitutes cause relative mispricing while common sector/macro fundamentals keep equilibrium intact.
3. **Required Market Data:** Synchronized Daily or 15m/60m prices for same-sector liquid pairs. For overnight execution via Groww, **Stock Futures (`FNO` lot sizes)** are required because overnight cash equity shorting is unavailable!
4. **Signal Generation:** Rolling spread Z-score $Z_t = \frac{S_t - \mu_S}{\sigma_S}$ (computed strictly out-of-sample over trailing lookback $W$, e.g., $20\text{–}60$ bars or Kalman innovation variance).
5. **Entry Conditions:** When cointegration test passes ($p_{\text{ADF}} < 0.05$) and $|Z_t| > 2.0$ (and $|Z_t| < 4.0$ to avoid structural break entries):
   - If $Z_t < -2.0$: Long $A$, Short $\beta_t \cdot B$.
   - If $Z_t > +2.0$: Short $A$, Long $\beta_t \cdot B$.
   *(Note on Groww F&O: minimum 1 lot per leg creates discrete **lot-notional mismatch** unless ₹25–50L+ capital allows multi-lot ratio rounding!)*
6. **Exit Conditions:** Mean reversion target $|Z_t| \le 0.25\text{–}0.50$, or time-stop at $2.5 \times \tau_{1/2}$, or expiry rollover / forced close (`15:10 IST` if intraday `MIS`).
7. **Position Sizing:** Volatility-targeted spread notional so $1\sigma$ daily spread move equals target portfolio volatility budget; verify joint F&O margin via `POST /v1/margins/detail/orders`.
8. **Stop-Loss Logic:** Spread divergence stop $|Z_t| > 3.5\text{–}4.0$ OR rolling correlation/ADF breakdown trigger. **Legging safeguard:** Dispatch illiquid leg first or concurrent IOC/near-touch limits with immediate abort/flatten if Leg 1 fills and Leg 2 fails/rejects within `500 ms`!
9. **Trading Frequency:** Low-Moderate (~2–8 round-trips per pair per month).
10. **Expected Holding Period:** 3 to 15 days (`FNO NRML`) OR 1–4 hours (`MIS` cash intraday).
11. **Transaction Cost Sensitivity:** **High!** Four transaction legs per round-trip (Buy+Sell A, Sell+Buy B) + **2026 Futures STT hike to 0.05% on sell side of both legs** (`5 bps` per leg sell = `10 bps` STT across the pair, plus ₹80 brokerage + exchange fees + 2x bid-ask spread!).
12. **Slippage Sensitivity:** **High due to lack of atomic multi-leg exchange spread orders on Groww API** (two separate REST `order/create` calls introduce `40–150 ms` legging exposure).
13. **Failure Modes:** Structural decoupling (M&A, RBI sanction on one bank, corporate scandal); **legging risk** (one leg fills, second leg rejected by margin/LPP); forced `MIS` close before mean reversion; Futures lot-size granularity mismatch.
14. **Market Regimes Where It Fails:** Idiosyncratic earnings/regulatory shock seasons; acute liquidity crises when correlations break unpredictably.
15. **Backtesting Methodology:** Rolling out-of-sample cointegration selection (never test cointegration over the full dataset first — huge look-ahead bias!); include Futures rollover cost, lot-size rounding error, legging slippage, and 2026 0.05% Futures STT.

---

## Strategy Family 7: Statistical Arbitrage (Multi-Factor Cross-Sectional)

1. **Mathematical Foundation:** Multi-factor residual mean reversion / PCA eigenportfolio decomposition (Avellaneda & Lee, 2010, *Quantitative Finance* — *"Statistical Arbitrage in the US Equities Market"*). Return of stock $i$ decomposes into systematic market/sector factors plus idiosyncratic residual $\epsilon_{i,t}$:
   $$R_{i,t} = \sum_{k=1}^{K} \beta_{i,k} F_{k,t} + \epsilon_{i,t}$$
   Cumulative residual $X_{i,t}$ is modeled as an OU process; optimal dollar-neutral portfolio weights $w_t$ invert expected residual reversion subject to factor neutrality ($\sum_i w_i \beta_{i,k} = 0$).
2. **Market Inefficiency Exploited:** Cross-sectional micro-mispricing across dozens/hundreds of stocks relative to common latent market & industry factors.
3. **Required Market Data:** Point-in-time constituent history for 100–200+ liquid equities (`CASH` or `FNO`), corporate-action-adjusted synchronized bars, sector mappings.
4. **Signal Generation:** Fit cross-sectional PCA ($K \approx 5\text{–}15$ top eigenfactors or sector ETFs) on trailing 60-day returns; extract residual OU s-scores $s_{i,t} = -\epsilon_{i,t} / \sigma_{\text{eq},i}$.
5. **Entry Conditions:** Long stocks with $s_{i,t} > +1.25$, Short stocks with $s_{i,t} < -1.25$, constrained by dollar neutrality and factor neutrality.
6. **Exit Conditions:** Close when $|s_{i,t}| < 0.25\text{–}0.50$.
7. **Position Sizing:** Mean-variance / inverse-residual-variance weights capped at $w_{\max} \le 3\text{–}5\%$ per name.
8. **Stop-Loss Logic:** Portfolio gross exposure cap, factor-beta drift guard, and max daily loss stop.
9. **Trading Frequency:** High basket turnover (daily or intraday rebalancing across 30–100+ tickers).
10. **Expected Holding Period:** Intraday (`MIS`) or 1–5 days (requires overnight shorting!).
11. **Transaction Cost Sensitivity:** **Prohibitive for Retail India!** Requires institutional prime-brokerage equity swaps/borrow (< 2–3 bps total cost). Paying `0.025%` intraday sell STT or `0.1%` delivery STT + `0.05%` Futures sell STT + F&O ₹5–10L/lot constraints destroys theoretical Stat-Arb Sharpe.
12. **Slippage Sensitivity:** Very High — 100-stock sweep vs Groww's **250 order calls/min** takes ~25–30 seconds just to dispatch, causing massive cross-leg slippage.
13. **Failure Modes:** "Quant Quake" factor momentum crash (Khandani & Lo, 2007); rate-limit throttling (`429`) mid-rebalance leaving net directional exposure; inability to short cash stocks overnight on Groww.
14. **Market Regimes Where It Fails:** Sudden momentum factor crashes, macro liquidity shocks, high dispersion correlation spikes.
15. **Backtesting Methodology:** Requires survivorship-free point-in-time NSE universe, exact borrow/short feasibility flags (`FNO` vs `MIS` only), and explicit order-throttling latency simulation. **Verdict: Structurally unviable on retail Groww API; documented for completeness.**

---

## Strategy Family 8: Trend Following (Time-Series & Cross-Sectional Momentum)

1. **Mathematical Foundation:** Time-series momentum (Moskowitz, Ooi & Pedersen, 2012, *Journal of Financial Economics*) and cross-sectional momentum (Jegadeesh & Titman, 1993; Hurst, Ooi & Pedersen, 2017 — *"A Century of Evidence on Trend-Following Investing"*). Asset returns exhibit positive serial autocorrelation at 1–12 month horizons driven by behavioral anchoring, underreaction, and herding. Volatility-adjusted trend signal:
   $$S_{i,t}^{\text{TSM}} = \text{sign}\left(\frac{P_{i,t}^c - P_{i,t-L}^c}{\hat{\sigma}_{i,t}}\right) \quad \text{or} \quad \text{EWMA crossover } \frac{\text{EMA}_{\text{fast}} - \text{EMA}_{\text{slow}}}{\hat{\sigma}_{i,t}}$$
2. **Market Inefficiency Exploited:** Behavioral anchoring to prior prices, slow institutional capital allocation, and central bank/macro cycle persistence.
3. **Required Market Data:** Multi-year Daily OHLCV (5–15 years external + Groww daily archive) for liquid equities (`Nifty 200/500`), ETFs (`NIFTYBEES`, `GOLDBEES`), and/or Index Futures (`NIFTY`, `BANKNIFTY`).
4. **Signal Generation:** Composite trend score across multiple lookbacks ($L \in \{21, 63, 126, 252\}$ days) or Donchian breakout $P_{i,t}^c > \max_{[t-N, t-1]} P^h$ ($N \in [20, 55]$) normalized by annualized EWMA volatility $\hat{\sigma}_{i,t}$.
5. **Entry Conditions:** Long `CNC` (or `FNO` Futures for bidirectional trend) when composite trend score $> 0$, stock passes minimum liquidity & volatility bounds, and portfolio correlation/sector slots permit. *(Long-only equity variants rotate unallocated cash into liquid debt ETFs like `LIQUIDBEES` during bear trends.)*
6. **Exit Conditions:** Trailing ATR Chandelier exit ($\max P^h - k \cdot \text{ATR}_{20}$), Donchian lower channel exit (e.g., 20-day low), or monthly/weekly cross-sectional rank rebalance.
7. **Position Sizing:** **Inverse-volatility parity** (Carver, *Systematic Trading*): $Q_{i,t} = \left\lfloor \frac{\sigma_{\text{target}} \cdot E_t}{N_{\text{eff}} \cdot \hat{\sigma}_{i,t} \cdot P_{i,t}^c} \right\rfloor$ so every instrument contributes equal expected portfolio volatility.
8. **Stop-Loss Logic:** Wide volatility-calibrated trailing stop ($2.5\text{–}3.5 \times \text{ATR}_{20}$) via Groww `GTT`; never tight intraday noise stops.
9. **Trading Frequency:** Very Low (weekly/monthly rebalances or occasional daily channel triggers).
10. **Expected Holding Period:** 3 weeks to 6+ months.
11. **Transaction Cost Sensitivity:** **Very Low.** Holding for months spreads `~24 bps` `CNC` round-trip cost over large multi-percent trend excursions.
12. **Slippage Sensitivity:** Very Low (`~40–300 ms` Groww latency is completely irrelevant on multi-week horizons).
13. **Failure Modes:** Prolonged whipsaw sideways markets (generating steady death-by-a-thousand-cuts small losses); sudden V-shaped crash reversals eroding open profits before trailing stops update; overnight gap risk across budget/election days.
14. **Market Regimes Where It Fails:** Range-bound choppy consolidation markets with rapid mean-reverting macro reversals.
15. **Backtesting Methodology:** 10–15 year NSE daily history with **corporate action adjustments** AND **survivorship-free constituent lists** (crucial for cross-sectional stock momentum!), strict next-day open execution, explicit F&O roll costs if using Futures.

---

## Strategy Family 9: Volatility Breakout (ATR / Keltner / Bollinger Squeeze)

1. **Mathematical Foundation:** Volatility clustering and conditional heteroskedasticity (Engle, 1982 ARCH; Bollerslev, 1986 GARCH). Financial return variance alternates between compressed low-volatility regimes ($\sigma_t \ll \bar{\sigma}$) and explosive expansion regimes ($\sigma_t \gg \bar{\sigma}$). Compression measured via Bandwidth ratio:
   $$\text{BBW}_{i,t} = \frac{4 \cdot \sigma_{i,t}(20)}{\text{SMA}_{20}(P_{i,t}^c)} \quad \text{or Keltner Squeeze: } \text{BB}_{\text{upper}} < \text{KC}_{\text{upper}} \;\land\; \text{BB}_{\text{lower}} > \text{KC}_{\text{lower}}$$
2. **Market Inefficiency Exploited:** Equilibrium consolidation phases accumulate resting limit orders and options gamma hedging pressure; once price breaches the compressed range on volume, dealer hedging and trapped-position covering amplify directional expansion.
3. **Required Market Data:** Multi-year Daily and/or 60-min OHLCV + India VIX regime context.
4. **Signal Generation:** Compression percentile $\text{Perc}(\text{BBW}_{i,t}, 120d) < 20\%$ (or ATR percentile $< 20\%$), followed by expansion bar exceeding Keltner channel $\text{EMA}_{20} + k \cdot \text{ATR}_{20}$ ($k \in [1.5, 2.0]$).
5. **Entry Conditions:** Long `CNC` (or `FNO` Futures/Debit Spread) when volatility squeeze triggers AND bar closes outside upper Keltner/Bollinger threshold with $\text{RVOL} > 1.3$ and broader Nifty trend alignment.
6. **Exit Conditions:** Volatility-expansion profit target ($+3\text{ to }+5 \cdot \text{ATR}$) OR trailing stop below $\text{EMA}_{20}$ / Chandelier ATR stop.
7. **Position Sizing:** Volatility-targeted risk unit: $Q_i = \lfloor \frac{r_{\text{trade}} \cdot E_t}{k_{\text{stop}} \cdot \text{ATR}(14)} \rfloor$. Because entry occurs out of low volatility, initial ATR is tighter — enforce a **volatility floor** $\hat{\sigma}_{\text{floor}}$ so compressed ATR never creates dangerous over-leverage!
8. **Stop-Loss Logic:** Hard stop at opposite band midpoint ($\text{EMA}_{20}$) or $1.5\text{–}2.0 \times \text{ATR}(14)$ via Groww `OCO` / `GTT`.
9. **Trading Frequency:** Low-Moderate (~3–12 trades/month across watchlist).
10. **Expected Holding Period:** 3 to 20 trading days (Daily) or 2 to 8 hours (60m intraday).
11. **Transaction Cost Sensitivity:** Low-Moderate (well-amortized over volatility expansion moves).
12. **Slippage Sensitivity:** Moderate on breakout trigger bar; manageable with `SL-Limit` bounds.
13. **Failure Modes:** False squeeze breakout (head-fake spike into liquidity pool followed by violent reversal in the opposite direction); over-sizing due to compressed pre-breakout ATR (mitigated by volatility floor!).
14. **Market Regimes Where It Fails:** Erratic news-driven gap markets where volatility is already elevated ($\text{VIX} > 25$) and breakouts mean-revert immediately.
15. **Backtesting Methodology:** 10-year NSE daily dataset (plus external 60m dataset for intraday variant); strictly test ATR floor parameter stability across out-of-sample walk-forward windows.

---

## Strategy Family 10: Market Microstructure & Order-Book Imbalance (OBI)

1. **Mathematical Foundation:** Order Flow Imbalance (Cont, Kukanov & Stoikov, 2014, *Journal of Financial Econometrics* — *"The Price Impact of Order Book Events"*). Short-horizon price changes $\Delta P_t$ over seconds scale linearly with net Order Flow Imbalance $\text{OFI}_t$, or static L2 book imbalance across best $K$ levels:
   $$\text{OBI}_t^{(K)} = \frac{\sum_{k=1}^{K} w_k Q_{k,t}^{\text{bid}} - \sum_{k=1}^{K} w_k Q_{k,t}^{\text{ask}}}{\sum_{k=1}^{K} w_k Q_{k,t}^{\text{bid}} + \sum_{k=1}^{K} w_k Q_{k,t}^{\text{ask}}} \in [-1, +1]$$
   and volume-weighted microprice $P_t^{\mu} = \frac{P_t^{\text{bid}} Q_t^{\text{ask}} + P_t^{\text{ask}} Q_t^{\text{bid}}}{Q_t^{\text{bid}} + Q_t^{\text{ask}}}$.
2. **Market Inefficiency Exploited:** Asymmetric short-term liquidity exhaustion predicts the next 1–2 tick mid-price shift over milliseconds to seconds.
3. **Required Market Data:** Unthrottled **Tick-by-Tick L3 order-by-order** feed (or sub-10ms L2 updates with order counts) + historical tick-level order book recordings. *(NOT available on Groww API!)*
4. **Signal Generation:** $\text{OBI}_t > +0.60$ predicts upward tick probability; $\text{OBI}_t < -0.60$ predicts downward tick.
5. **Entry Conditions:** *(Theoretical only)* Fire aggressive IOC limit order when $\text{OBI}_t$ crosses threshold and spread $= 1\text{ tick}$.
6. **Exit Conditions:** Flip or flatten within 1–30 seconds as $\text{OBI}$ decays back to $0$.
7. **Position Sizing:** Tiny scalping clips constrained by top-of-book depth (`< 10%` of L1 size).
8. **Stop-Loss Logic:** Immediate sub-second cancellation / market flatten on adverse tick.
9. **Trading Frequency:** Very High (hundreds to thousands of signals/day — would instantly blow Groww `250 req/min` and SEBI `10 OPS` / `OTR >= 50`!).
10. **Expected Holding Period:** Milliseconds to `< 60` seconds.
11. **Transaction Cost Sensitivity:** **Catastrophic!** One tick on Nifty Futures or a ₹1,000 stock (`₹0.05 = 0.5 bps` or `₹0.10 = 1 bp`) cannot cover `8–10+ bps` round-trip statutory/brokerage costs + bid-ask spread!
12. **Slippage Sensitivity:** **Fatal.** At `40–300 ms` Groww latency, co-located NSE HFTs exhaust the favorable liquidity **100 milliseconds before** our order arrives, leaving only toxic fills on failing books.
13. **Failure Modes:** Quote spoofing/layering by institutional algos; stale Groww NATS snapshot lag; HTTP `429` throttling; NSE OTR penalties (`>= 50`).
14. **Market Regimes Where It Fails:** All regimes via retail API!
15. **Backtesting Methodology:** Impossible to backtest honestly without NSE L3 TBT historical data (standard OHLCV cannot simulate queue priority or L2 adverse selection).
- **Engineering Role Retained for Our Platform:** **DO NOT deploy OBI as an alpha strategy.** Instead, compute `OBI` and `bid-ask spread` from Groww's `depth` payload strictly as a **Smart Execution Guard** inside Engine 9 (Order Execution): e.g., pause passive/market dispatch for 1–3 seconds if spread widens abnormally or book depth collapses, avoiding poor fills on Swing/ORB entries.

---

## 4. Literature & Empirical References
- Avellaneda, M., & Lee, J.-H. (2010). Statistical arbitrage in the US equities market. *Quantitative Finance*, 10(7), 761–782.
- Berkowitz, S. A., Logue, D. E., & Noser, E. A. (1988). The total cost of transactions on the NYSE. *Journal of Finance*, 43(1), 97–112.
- Bollerslev, T. (1986). Generalized autoregressive conditional heteroskedasticity. *Journal of Econometrics*, 31(3), 307–327.
- Cont, R., Kukanov, A., & Stoikov, S. (2014). The price impact of order book events. *Journal of Financial Econometrics*, 12(1), 47–88.
- Engle, R. F., & Granger, C. W. J. (1987). Co-integration and error correction. *Econometrica*, 55(2), 251–276.
- Gao, L., Han, Y., Li, S. Z., & Zhou, G. (2018). Market intraday momentum. *Journal of Financial Economics*, 129(2), 394–414.
- Gatev, E., Goetzmann, W. N., & Rouwenhorst, K. G. (2006). Pairs trading: Performance of a relative-value arbitrage rule. *Review of Financial Studies*, 19(3), 797–827.
- Gervais, S., Kaniel, R., & Mingelgrin, D. H. (2001). The high-volume return premium. *Journal of Finance*, 56(3), 877–919.
- Hurst, B., Ooi, Y. H., & Pedersen, L. H. (2017). A century of evidence on trend-following investing. *Journal of Portfolio Management*, 44(1), 15–29.
- Jegadeesh, N., & Titman, S. (1993). Returns to buying winners and selling losers. *Journal of Finance*, 48(1), 65–91.
- Khandani, A. E., & Lo, A. W. (2007). What happened to the quants in August 2007? *Journal of Investment Management*, 5(4), 5–54.
- Moskowitz, T. J., Ooi, Y. H., & Pedersen, L. H. (2012). Time series momentum. *Journal of Financial Economics*, 104(2), 228–250.
- Zarattini, C., Aziz, A., & Barbon, A. (2024). Can Day Trading Really Be Profitable? Evidence from Opening Range Breakout. *Swiss Finance Institute / SSRN*.
