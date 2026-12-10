# Deliverable 10: Backtesting and Quantitative Validation Specification (Module 5)

> **Core Objective:** Falsify bad strategies cheaply before risking real capital. A backtest in our system is treated strictly as a **null-hypothesis rejection engine**, never as a marketing pitch or parameter-optimization trophy.

---

## 1. Two-Stage Simulation Architecture

| Stage | Engine Type | Purpose | Causality & Cost Fidelity |
| :--- | :--- | :--- | :--- |
| **Stage A: Fast Vectorized Screener** | `Polars` / `NumPy` | Rapidly reject structurally dead hypotheses over 10+ years of daily bars. | Strict $t \to t+1$ signal shift + flat conservative cost penalty (e.g., `30 bps` delivery / `12 bps` intraday). |
| **Stage B: Event-Driven Reality Simulator** | Custom Python Event Loop (shares code with live `Strategy Engine` & `Risk Engine`) | Final pre-deployment validation simulating bar-by-bar / tick-by-tick state transitions. | Exact Indian statutory cost stack, L2/spread crossing, volume-participation slippage, partial fills, API latency delay ($\Delta t = 250\text{ ms}$), margin checks, and `MIS` forced close at `15:15 IST`. |

---

## 2. Out-of-Sample & Cross-Validation Protocols

1. **Strict Three-Way Temporal Partition:**
   - **In-Sample (IS) Discovery (~50%):** Hypothesis formulation and coarse structural design.
   - **Walk-Forward Validation (WFV) Window (~30%):** Rolling or anchored train/test windows (`e.g., 24m train -> 6m OOS test`, rolled forward). Computes **Walk-Forward Efficiency**:
     $$\text{WFE} = \frac{\text{Annualized Return}_{\text{OOS}}}{\text{Annualized Return}_{\text{IS}}}$$
     Strategies with $\text{WFE} < 0.50$ fail for instability/overfitting.
   - **Locked Final Holdout Vault (~20%, e.g., most recent 1.5–2 years):** Touched **once only** after all hyperparameters are frozen. Modifying parameters after viewing the holdout vault invalidates the test!
2. **Purged & Embargoed K-Fold / Combinatorial Purged CV (CPCV):**
   - Standard K-Fold CV leaks future label outcomes across train/test boundaries whenever trades overlap in time (López de Prado, 2018, *Advances in Financial Machine Learning*).
   - **Purging:** Remove training observations whose trade exit time $t_{\text{exit}}$ overlaps any test-fold entry window $[t_{\text{test,start}}, t_{\text{test,end}}]$.
   - **Embargoing:** Add a post-test buffer $\Delta_{\text{embargo}} \ge \max(\text{holding period}, \text{feature lookback})$ (typically `1%–5%` of total sample) before subsequent training folds begin.
   - **CPCV:** Evaluates all $\binom{N}{k}$ path combinations to produce a **distribution** of OOS Sharpe ratios rather than a single lucky chronological split.

---

## 3. Bias Controls & Microstructure Realism

### 3.1 Elimination of Statistical & Data Biases
| Bias / Failure Mode | Root Cause in Indian Equities / Groww | Mandatory Defense Mechanism |
| :--- | :--- | :--- |
| **Look-Ahead Bias** | Using close price $P_t^c$ to execute at $P_t^c$; peeking future `High`/`Low` inside the same bar; full-sample normalization (`z-score` using global mean/std); full-sample cointegration selection. | Strict causal shift: features computed at bar $t$ close execute at bar $t+1$ open (or `15:22 IST` proxy with simulated latency); causal rolling scalers only; automated unit tests injecting future NaNs to prove signal at $t$ is invariant to data $> t$. |
| **Survivorship Bias** | Testing on *today's* Nifty 50/200/500 constituents (excludes historical failures like Yes Bank pre-collapse, DHFL, Reliance Comm, Jet Airways, Satyam). Groww API only gives active `instrument.csv`! | Acquire historical point-in-time NSE index constituent logs or survivorship-free daily archive including delisted stocks before trusting long-only equity backtests. |
| **Corporate Action Distortion** | Unadjusted splits/bonuses look like 50%–90% overnight crashes or phantom mean-reversion triggers. | Verify split/bonus/rights adjustment factors on every symbol; confirm whether Groww `/v1/historical/candles` adjusts past bars (`Deliverable 14`). |
| **Overfitting & Data Snooping** | Optimizing 6 indicator thresholds over 500 grid combinations until a smooth equity curve appears. | Restrict each strategy to **$\le 3\text{–}4$ economically justified parameters**; evaluate parameter *plateaus* (neighboring parameters must also be profitable, not narrow spikes!). |

### 3.2 Multiple Hypothesis Testing Corrections
Running $M$ strategy variants inflates the expected maximum Sharpe ratio purely by luck. We enforce three quantitative gates:
1. **Harvey, Liu & Zhu (2016) Hurdle:** For newly discovered factors tested across correlated trials, demand $t\text{-statistic} > 3.0$ (rather than naive $t > 1.96$).
2. **Deflated Sharpe Ratio ($\text{DSR}$, Bailey & López de Prado, 2014):** Adjusts observed Sharpe $\widehat{\text{SR}}$ for number of independent trials $N$, non-normality (skewness $\hat{\gamma}_3$, excess kurtosis $\hat{\gamma}_4$), and sample length $T$:
   $$\text{SR}_0 = \sqrt{V[\{\widehat{\text{SR}}_n\}]} \left((1-\gamma)\Phi^{-1}\!\left(1-\frac{1}{N}\right) + \gamma\,\Phi^{-1}\!\left(1-\frac{1}{Ne}\right)\right)$$
   $$\text{DSR} = \Phi\!\left(\frac{(\widehat{\text{SR}} - \text{SR}_0)\sqrt{T-1}}{\sqrt{1 - \hat{\gamma}_3 \widehat{\text{SR}} + \frac{\hat{\gamma}_4 - 1}{4}\widehat{\text{SR}}^2}}\right)$$
   where $\gamma \approx 0.5772$ (Euler-Mascheroni constant). **Acceptance threshold: $\text{DSR} \ge 0.95$.**
3. **Probability of Backtest Overfitting ($\text{PBO}$, Bailey et al., 2017):** Computed via CSCV (Combinatorially Symmetric Cross-Validation). **Reject any model with $\text{PBO} > 0.25$ (25%).**

### 3.3 Realistic Execution, Liquidity, Impact & Regime Modeling
- **Transaction Costs:** Exact Groww + 2026 India statutory cost engine (`Deliverable 12`) parameterized per trade leg (`BUY` vs `SELL`, `CASH MIS`, `CASH CNC`, `FNO Futures`, `FNO Options`).
- **Bid-Ask Spread & Slippage:** Base market/aggressive-limit fill penalty = $\frac{1}{2}\text{Spread}_{i,t} + \delta_{\text{tick}}$ (minimum 1–2 ticks adverse on breakout/market triggers; conservative 0.03%–0.05% per leg on Nifty 200 cash if L2 historical spread is absent).
- **Market Impact (Square-Root Law):** Model temporary/permanent price impact on order size $Q$ relative to bar/daily volume $V_t$:
  $$\text{Impact}_{\text{bps}} = Y \cdot \sigma_{i,t} \cdot \sqrt{\frac{Q}{V_{i,t}}}, \quad Y \approx 0.5\text{–}1.0$$
- **Liquidity Constraints & Partial Fills:** Cap simulated participation at $\le 1\%$ of bar volume (or $\le 2\%$ of trailing 20-day median daily turnover); reject or partially fill excess quantity. For `LIMIT` orders, never assume a fill simply because bar `Low <= LimitPrice` — require strict trade-through (`Low < LimitPrice` or queue-depth fill probability $< 1$).
- **Regime Conditioning:** Slice all validation metrics across at least 4 regimes: (a) Bull Low-Vol (`Nifty > 200 DMA, VIX < 15`), (b) Bull High-Vol (`Nifty > 200 DMA, VIX >= 15`), (c) Bear/Correction (`Nifty < 200 DMA`), (d) High-Rate/Sideways Chop.

---

## 4. Mandatory Performance Metrics Suite (Exact Mathematical Definitions)

Let portfolio daily (or trade-period) net equity series be $E_0, E_1, \dots, E_T$, net period simple return $r_t = \frac{E_t - E_{t-1}}{E_{t-1}}$, annualization factor $A = 252$ trading days, risk-free daily rate $r_{f,t}$ (Indian T-Bill / MIBOR proxy, ~6.0%–6.8% p.a. or $r_f = 0$ for excess cash-settled intraday futures comparison—always state explicitly!).

1. **Net Returns:**
   $$R_{\text{net}} = \frac{E_T - E_0}{E_0} = \prod_{t=1}^{T}(1 + r_t) - 1$$
   *(All metrics below MUST be computed on $r_t$ **after** full brokerage, STT, GST, exchange fees, stamp duty, DP, and slippage!)*

2. **Compound Annual Growth Rate (CAGR):**
   $$\text{CAGR} = \left(\frac{E_T}{E_0}\right)^{\frac{A}{T}} - 1$$

3. **Annualized Sharpe Ratio:**
   $$\text{SR} = \frac{\mathbb{E}[r_t - r_{f,t}]}{\sigma(r_t - r_{f,t})} \sqrt{A}$$

4. **Annualized Sortino Ratio:** Penalizes only downside deviation below target threshold $\tau$ (e.g., $\tau = 0$ or $r_f$):
   $$\text{Sortino} = \frac{\mathbb{E}[r_t - \tau]}{\sqrt{\frac{1}{T}\sum_{t=1}^{T}\min(0, r_t - \tau)^2}} \sqrt{A}$$

5. **Maximum Drawdown (MDD) & Drawdown Duration:**
   $$\text{DD}_t = \frac{\max_{s \le t} E_s - E_t}{\max_{s \le t} E_s}, \quad \text{MDD} = \max_{t \in [0,T]} \text{DD}_t$$

6. **Calmar Ratio:**
   $$\text{Calmar} = \frac{\text{CAGR}}{\text{MDD}}$$

7. **Profit Factor (PF):** Ratio of total gross winning trade P&L (net of costs) to absolute total losing trade P&L (over $K$ closed trades $\{P_1, \dots, P_K\}$):
   $$\text{PF} = \frac{\sum_{k: P_k > 0} P_k}{\sum_{k: P_k < 0} |P_k|}$$

8. **Win Rate ($p_w$):**
   $$p_w = \frac{1}{K}\sum_{k=1}^{K} \mathbb{I}(P_k > 0)$$

9. **Average Trade Expectancy ($\mathbb{E}[\text{Trade}]$):**
   $$\mathbb{E}[\text{Trade}] = p_w \cdot \overline{W} - (1 - p_w) \cdot \overline{L} - \overline{C}_{\text{rt}}$$
   where $\overline{W}$ is mean gross winner, $\overline{L}$ is mean gross loser ($>0$), and $\overline{C}_{\text{rt}}$ is mean round-trip friction per trade. **Normalized R-Expectancy:** $E_R = p_w R_{\text{win}} - (1-p_w) R_{\text{loss}}$ in units of initial stop risk $1R$.

10. **Annualized Portfolio Turnover:**
    $$\text{Turnover} = \frac{A}{T} \sum_{t=1}^{T} \frac{\sum_i |\text{Traded Notional}_{i,t}|}{E_{t-1}}$$

11. **Market Exposure (% Time & Capital Deployed):**
    $$\text{Exposure}_{\text{time}} = \frac{1}{T}\sum_{t=1}^T \mathbb{I}\!\left(\sum_i |w_{i,t}| > 0\right), \quad \text{Exposure}_{\text{avg}} = \frac{1}{T}\sum_{t=1}^T \sum_i |w_{i,t}|$$

12. **Risk of Ruin (RoR):** Probability of equity hitting ruin/drawdown halt threshold $D_{\text{ruin}}$ (e.g., `-25%` or `-50%`) before doubling or over horizon $H$:
    - *Analytical Binomial Approximation (fixed risk fraction $f$ per trade, payoff ratio $b = \overline{W}/\overline{L}$, edge $e = p_w b - (1-p_w)$):* For $b=1$ (symmetric $1R$ trades), $\text{RoR} = \left(\frac{1 - e}{1 + e}\right)^{U}$ where $U = D_{\text{ruin}} / f$ is risk units to ruin (for $e > 0$; $\text{RoR} = 1$ if $e \le 0$).
    - *Empirical Block-Bootstrap Monte Carlo (Recommended):* Resample $10,000$ paths of historical/OOS net trade returns (preserving autocorrelation blocks) and compute $\Pr(\min_{t} E_t \le (1 - D_{\text{ruin}}) E_0)$.

---

## 5. Mathematical Proof: Why a High Win Rate Alone Does NOT Indicate Profitability

A pervasive retail fallacy equates a high win rate ($p_w \ge 70\%\text{–}90\%$) with a "safe" or profitable system. By the **Trade Expectancy Identity**, profitability depends strictly on the **joint product of probability and payoff asymmetry**, minus transaction costs:

$$\mathbb{E}[\text{Net Trade}] = p_w \cdot \overline{W} - (1 - p_w) \cdot \overline{L} - \overline{C}_{\text{rt}}$$

Setting $\mathbb{E}[\text{Net Trade}] > 0$ yields the **Minimum Required Reward-to-Risk Ratio ($b = \overline{W}/\overline{L}$)** for any win rate $p_w$:

$$b_{\min}(p_w) = \frac{1 - p_w}{p_w} + \frac{\overline{C}_{\text{rt}}}{p_w \cdot \overline{L}}$$

### Illustrative Counterexamples (Deterministic Math)
1. **The "90% Win Rate" Trap (Uncapped Tail Loss / Far-OTM Option Selling / No-Stop Mean Reversion):**
   Suppose a strategy wins **90% of the time** ($p_w = 0.90$) earning $\overline{W} = ₹1,000$ net, while the **10% tail losses** average $\overline{L} = ₹11,000$ (a single gap-down/expiry spike wiping out 11 winners):
   $$\mathbb{E}[\text{Trade}] = 0.90(1,000) - 0.10(11,000) = ₹900 - ₹1,100 = -₹200/\text{trade}$$
   **Result:** $90\%$ win rate, **Profit Factor = $0.82 < 1.0$**, **Risk of Ruin $\to 100\%$**.
2. **The "35% Win Rate" Profitable Trend System:**
   Suppose a trend follower wins only **35% of the time** ($p_w = 0.35$) with tight cut losses $\overline{L} = ₹1,000$ and fat right-tail winners $\overline{W} = ₹3,200$:
   $$\mathbb{E}[\text{Trade}] = 0.35(3,200) - 0.65(1,000) = ₹1,120 - ₹650 = +₹470/\text{trade}$$
   **Result:** $35\%$ win rate, **Profit Factor = $1.72$**, positive expectancy!
3. **Additional Cost Drag Hazard:** High win-rate scalping strategies often achieve 70%–80% win rates by taking tiny `+10 bps` targets while risking `-30 bps` stops. Once real Indian costs (`~8–25 bps`) + slippage hit both wins and losses, $\overline{W}_{\text{net}}$ shrinks while $\overline{L}_{\text{net}}$ expands, collapsing expectancy below zero.

**Validation Rule:** Reject any backtest summary that highlights `Win Rate` without jointly reporting **Payoff Ratio ($\overline{W}/\overline{L}$)**, **Net Expectancy**, **Tail-loss ($99\text{th}$ percentile loss)**, **DSR**, and **Monte Carlo Risk of Ruin**.

---

## 6. Sources
- Bailey, D. H., & López de Prado, M. (2014). The Deflated Sharpe Ratio: Correcting for selection bias, backtest overfitting, and non-normality. *Journal of Portfolio Management*, 40(5), 94–107.
- Bailey, D. H., Borwein, J., López de Prado, M., & Zhu, Q. J. (2017). The Probability of Backtest Overfitting. *Journal of Computational Finance*, 20(4), 39–69.
- Harvey, C. R., Liu, Y., & Zhu, H. (2016). ...and the Cross-Section of Expected Returns. *Review of Financial Studies*, 29(1), 5–68.
- López de Prado, M. (2018). *Advances in Financial Machine Learning*. Wiley.
- Pardo, R. (2008). *The Evaluation and Optimization of Trading Strategies*. Wiley.
