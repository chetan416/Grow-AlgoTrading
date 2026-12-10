# Deliverable 5: Strategy Research Comparison (Module 4)

> **Methodological Principle:** No profitability statistics, backtest returns, or target Sharpe ratios are fabricated here. Every strategy family is evaluated strictly on **economic rationale**, **Indian market microstructure**, **2026 Groww/SEBI cost & latency constraints**, and **empirical testability** given Groww's 3-month intraday data ceiling.

---

## 1. Strategic Screening Criteria Under Groww + 2026 India Constraints

Before testing any alpha hypothesis, every candidate strategy must pass five hard structural gates imposed by Modules 1–3 and Module 9:

1. **Latency Tolerance Gate (`> 5 seconds` edge half-life):** Groww REST + NATS WebSocket RTT is `~40–300 ms` (`Deliverable 4`). Strategies whose edge vanishes within `100–2,000 ms` face toxic adverse selection.
2. **Data Availability Gate:** Groww supplies only **3 months** of rolling intraday candles (`1m–4h`), **1,000 live WebSocket instruments**, and **no historical L2/L3 order book** (`Deliverable 2`). Intraday strategies require external multi-year minute history before live capital deployment; daily/multi-day strategies can begin validation directly using Groww's multi-year daily archive (plus corporate-action verification).
3. **2026 Transaction Cost Gate (`Break-Even Hurdle`):** With flat ₹20/order (or 0.1% min ₹5 in Equity), **2026 Budget STT hikes** (0.05% Futures sell; 0.15% Options premium sell), NSE True-to-Label fees, and 18% GST (`Deliverable 12`), ultra-short scalps cannot clear round-trip friction.
4. **Short-Selling & Borrow Constraints in India:**
   - **Equity Cash Intraday (`MIS`):** Shorting is permitted **intraday only** (must square off before ~15:15–15:20 IST broker auto-square-off).
   - **Equity Cash Delivery (`CNC`):** Overnight shorting of cash stocks is effectively **unavailable** for retail APIs (SLBM exists separately and is unsupported via Groww API). Thus, **Pairs Trading** and **Stat-Arb** overnight legs must either trade **NSE Stock Futures (`NRML`)** (high lot notional ₹5–10L+ per leg!) or run **intraday-only `MIS` cash pairs** (forced flat by 15:15 IST).
5. **Rate Limit & Compliance Gate (`<= 10 OPS`, `<= 250 order calls/min`, OTR `< 50`):** Large multi-hundred-stock simultaneous rebalancing baskets must pace order dispatch carefully and avoid rapid cancel/replace loops.

---

## 2. Comparative Strategy Matrix (All 10 Families)

| # | Strategy Family | Typical Holding Horizon | Groww API Feasibility | 2026 India Cost & Slippage Sensitivity | Primary Data Requirement | Short-Leg Feasibility on Groww | Research Priority Tier |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Intraday Momentum (Cross-Sectional / Time-Series)** | 30 min – 5 hrs (flat by 15:15) | **High** (15m/5m bars or live WebSocket) | **Moderate-High** (needs >25–40 bps avg gross winner on MIS) | Multi-year 5m/15m external NSE data + Nifty 200 universe | Supported intraday via `MIS` (`CASH`) or `FNO` | **Tier 2** (Needs external multi-year 5m history) |
| **2** | **Opening Range Breakout (ORB)** | 15 min – 6 hrs (intraday) | **High** (1–2 orders/symbol/day; low OPS) | **Moderate** (1 round-trip/day; gap & opening spread risk) | Multi-year 1m/5m external data + pre-open/open liquidity filter | Supported intraday via `MIS` or index `FNO` | **Tier 1B** (High retail feasibility once external 5m data acquired) |
| **3** | **Volume Breakout (RVOL + Price)** | 1 hr – Multi-day | **High** (Low order count; compatible with `CNC`/`MIS`) | **Low-Moderate** (lower turnover than scalping) | Multi-year daily + intraday volume baseline (20–60d RVOL) | Long-only `CNC` or intraday `MIS` short | **Tier 1A** (Test daily/swing variant immediately) |
| **4** | **VWAP-Based Execution / Reversion / Pullback** | Intraday (15 min – 4 hrs) | **Moderate-High** (requires accurate cumulative `sum(P*V)/sum(V)` from 09:15) | **Moderate-High** (reversion fails badly in trend days) | Clean tick or 1m intraday volume feed from 09:15 IST | Supported intraday via `MIS` | **Tier 2** (Better as an execution benchmark / filter than standalone alpha) |
| **5** | **Mean Reversion (Short-Term Cross-Sectional / RSI-Z)** | 1 – 10 days (Swing `CNC`) or 1–3 hrs (`MIS`) | **High** (`CNC` swing or liquid `MIS`; low OPS) | **Low (Swing)** / **High (Intraday)**; beware `0.1%` both-side delivery STT (`~22+ bps` round-trip!) | Multi-year daily OHLCV (corporate-action adjusted!) | Long-only `CNC` bounce or `MIS` intraday fade | **Tier 1A** (Daily/swing long-only bounce on liquid Nifty 100/200) |
| **6** | **Pairs Trading (Cointegration / Spread Z-Score)** | Intraday (`MIS`) or 2 – 15 days (`FNO NRML`) | **Moderate** (needs synchronized 2-leg execution; no atomic multi-leg API) | **Moderate-High** (`FNO` lot size mismatches + `0.05%` futures sell STT + legging risk) | Multi-year price series + cointegration stability checks | Intraday `MIS` cash **or** `FNO` Stock Futures (high capital!) | **Tier 2** (Capital-intensive in F&O; forced close hurts intraday `MIS`) |
| **7** | **Statistical Arbitrage (Multi-Factor Cross-Sectional)** | Intraday (`MIS`) or Multi-day (`FNO`) | **Low-Moderate** (250 order/min cap limits large 50–100 leg simultaneous sweeps) | **Very High** (high turnover + delivery STT prohibits `CNC` overnight shorts; F&O lot sizes distort weights) | Clean point-in-time constituent & factor database (survivorship-free!) | Severely constrained overnight on retail equity accounts | **Tier 3** (Structurally disadvantaged for retail accounts vs institutional prime-brokerage equity swap) |
| **8** | **Trend Following (Time-Series / Cross-Sectional Momentum)** | Weeks to Months (`CNC` / `FNO` Roll) | **Very High** (Minimal latency sensitivity; very low API call rate) | **Very Low** (low turnover spreads `0.1%` delivery STT over large multi-week moves) | Multi-year daily OHLCV (5–15 yrs external + Groww daily) + corp-action adjustment | Long `CNC` (with cash/liquid ETF risk-off) or `FNO` | **Tier 1A** (Highest structural suitability for Groww + Mac) |
| **9** | **Volatility Breakout (ATR / Keltner / Bollinger Squeeze)** | 2 – 20 days (`CNC`/`NRML`) or Intraday | **Very High** (clean daily/hourly triggers; compatible with `GTT`/`OCO`) | **Low-Moderate** (fewer trades; stops hit during whipsaw regimes) | Multi-year daily/hourly OHLCV + India VIX context | Long `CNC` or directional `FNO` Futures/Spreads | **Tier 1A** (Strong synergy with Groww `OCO` & daily workflow) |
| **10** | **Market Microstructure & Order-Book Imbalance (OBI)** | Seconds to < 2 minutes | **Unviable / Very Low** (no L3 TBT; unknown feed cadence; `40–300 ms` RTT) | **Prohibitive** (2026 STT + ₹20/order + spread crossing destroys sub-minute edge) | Historical L2/L3 tick-by-tick data (unavailable on Groww) | Intraday `MIS` / `FNO` | **Tier 3 (DISCARD for live alpha)** (Use OBI *only* as passive execution timing filter!) |

---

## 3. Key Analytical Takeaways from Cross-Strategy Evaluation

### 3.1 Why Holding Horizon Dictates Viability on Groww
- As holding period shrinks below ~15 minutes, **fixed + ad-valorem Indian costs** (`₹40` round-trip brokerage for small/F&O orders, `2.5–15 bps` STT, exchange fees, GST, and `1–2 ticks` spread crossing) grow linearly with turnover while **expected gross return per trade scales roughly with $\sqrt{\Delta t}$** (volatility scaling).
- Concurrently, Groww's **`40–300 ms` execution latency** and **aggregated feed** erode signal freshness sharply on sub-minute timescales.
- Moving up the horizon curve to **15-min–Intraday (ORB/Volume Breakout)** and **Multi-Day / Swing / Positional (Trend Following, Volatility Breakout, Daily Mean Reversion)** simultaneously:
  1. Neutralizes latency disadvantage relative to co-located HFT desks.
  2. Keeps API throughput far below `10 OPS` and `250 req/min`, ensuring effortless SEBI/Groww compliance.
  3. Allows transaction costs to be a small fraction of expected trade excursion (provided position sizing per trade is large enough to amortize the ₹20 flat brokerage cap — e.g., avoiding ₹5,000 micro-trades where ₹20+₹20 = `0.80%` fee drag!).

### 3.2 Recommended Research Allocation (`Hypothesis`)
- **Primary R&D Focus (Tier 1A & 1B):**
  1. **Trend Following & Cross-Sectional Momentum (Daily/Weekly `CNC` + Cash Risk-Off)** — lowest cost drag, immune to latency, validates directly on multi-year daily histories (once survivorship & corporate action adjustments are obtained).
  2. **Volatility Breakout & Volume Breakout (Daily Swing / Hourly)** — naturally integrates with Groww `OCO` / `SL` protection and clear ATR-based risk budgeting.
  3. **Daily Short-Horizon Mean Reversion (`CNC` Liquid Nifty 100/200 Long-Only Pullbacks)** — exploits institutional liquidity absorption & retail overreaction without needing overnight short borrow.
  4. **Opening Range Breakout (ORB) on Liquid Equities (`MIS`) / Index Futures** — viable *after* acquiring multi-year external 5-min NSE history to run strict Walk-Forward validation across 2019–2026 regimes.
- **Secondary / Conditional R&D (Tier 2):** Intraday Momentum, VWAP Pullback, and Intraday/Futures Pairs Trading (strictly capped by capital efficiency & legging risk).
- **Explicitly Rejected as Alpha Engines (Tier 3):** Multi-factor high-turnover Statistical Arbitrage (retail shorting & F&O lot granularity friction) and Order-Book Imbalance / Microstructure Scalping (physically uncompetitive on Groww API). *Note: Order-book depth (`depth.buy/sell`) remains valuable strictly as an **execution guard** (rejecting thin/wide spreads before firing orders).*

---

## 4. Sources
- Groww Trade API Capabilities & Limits: [`deliverables/02_groww_api_capability_matrix.md`](./02_groww_api_capability_matrix.md)
- SEBI/NSE Regulatory Caps (`10 OPS`, OTR): [`deliverables/03_indian_regulatory_compliance_report.md`](./03_indian_regulatory_compliance_report.md)
- HFT Latency Assessment: [`deliverables/04_hft_feasibility_assessment.md`](./04_hft_feasibility_assessment.md)
- Indian Statutory Charges & 2026 Budget STT: [`deliverables/12_infrastructure_and_operational_cost_estimate.md`](./12_infrastructure_and_operational_cost_estimate.md)
