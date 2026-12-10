# Deliverable 12: Infrastructure, Operational Cost Estimate & Economic Viability Model (Module 9)

> **Epistemic Boundary:** Every tax rate, fee, and charge below is sourced from verified 2026 Indian statutory schedules, Groww pricing pages, and SEBI/NSE True-to-Label circulars. **Zero target monthly income or promised returns are fabricated.** Round-trip worked tables represent **deterministic cost arithmetic**, not predicted trading profits.

---

## 1. Exact Indian Statutory & Groww Brokerage Fee Schedule (As of Dec 2026) `[Verified Fact]`

| Cost Component | Equity Delivery (`CNC`) | Equity Intraday (`MIS`) | Equity Futures (`FNO`) | Equity Options (`FNO`, on Premium) |
| :--- | :--- | :--- | :--- | :--- |
| **Groww Brokerage** | `min(₹20, 0.1%)` per order *(min ₹5)* | `min(₹20, 0.1%)` per order *(min ₹5)* | Flat **₹20** per executed order | Flat **₹20** per executed order |
| **STT** *(Post-Budget 2026, eff. Apr 1, 2026)* | **0.10%** Buy & **0.10%** Sell | **0.025%** on Sell only | **0.05%** on Sell only *(hiked from 0.02%)* | **0.15%** on Sell only *(hiked from 0.10%)*; **0.15%** on exercise |
| **NSE Txn + IPFT** *(True-to-Label)* | `0.00297% + 0.0001% =` **0.00307%** both sides | `0.00297% + 0.0001% =` **0.00307%** both sides | `0.00173% + 0.0001% =` **0.00183%** both sides | `0.03503% + 0.0005% =` **0.03553%** both sides |
| **BSE Txn** *(Alternative Exchange)* | **0.00375%** both sides | **0.00375%** both sides | **0%** (Nil) | **0.0325%** *(Sensex/Bankex)* / `0.005%` *(Stock/S50)* |
| **SEBI Turnover Fee** | **0.0001%** (₹10/Cr) both sides | **0.0001%** (₹10/Cr) both sides | **0.0001%** (₹10/Cr) both sides | **0.0001%** (₹10/Cr) both sides |
| **Stamp Duty** *(Buy Only)* | **0.015%** Buy side | **0.003%** Buy side | **0.002%** Buy side | **0.003%** Buy side |
| **GST** | **18%** on `(Brokerage + Exchange + IPFT + SEBI + DP)` | **18%** on `(Brokerage + Exchange + IPFT + SEBI)` | **18%** on `(Brokerage + Exchange + IPFT + SEBI)` | **18%** on `(Brokerage + Exchange + IPFT + SEBI)` |
| **DP Charges** *(Sell >= ₹100)* | **₹20.00** *(Male)* / **₹19.75** *(Female)* + 18% GST per scrip/day | **₹0** | **₹0** | **₹0** |

*(Note: Under Indian Finance Act / Stamp Act rules, STT and Stamp Duty are rounded to the nearest rupee on contract notes; BSE option charges exclude separate clearing/IPFT nuances where applicable.)*

---

## 2. Deterministic Round-Trip Explicit Cost Benchmarks (NSE, Male Demat)

Using exact arithmetic (excluding implicit spread, slippage, and market impact):

| Trade Scenario (Equal Buy & Sell Notional) | Brokerage | STT | Exch + IPFT + SEBI | Stamp | GST (18%) | DP (incl. GST) | **Total Explicit Cost** | **Round-Trip Friction (bps)** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **NSE Equity `CNC` — ₹1,00,000** | ₹40.00 | ₹200.00 | ₹6.34 | ₹15.00 | ₹8.34 | ₹23.60 | **₹293.28** | **29.33 bps (0.293%)** |
| **NSE Equity `CNC` — ₹25,000** | ₹40.00 | ₹50.00 | ₹1.59 | ₹4.00 | ₹7.49 | ₹23.60 | **₹126.67** | **50.67 bps (0.507%)** |
| **NSE Equity `MIS` — ₹1,00,000** | ₹40.00 | ₹25.00 | ₹6.34 | ₹3.00 | ₹8.34 | ₹0.00 | **₹82.68** | **8.27 bps (0.083%)** |
| **NSE Equity `MIS` — ₹25,000** | ₹40.00 | ₹6.00 | ₹1.59 | ₹1.00 | ₹7.49 | ₹0.00 | **₹56.07** | **22.43 bps (0.224%)** |
| **NSE Futures (`FNO`) — ₹18,00,000** | ₹40.00 | ₹900.00 | ₹69.48 | ₹36.00 | ₹19.71 | ₹0.00 | **₹1,065.19** | **5.92 bps (0.059% of notional)** |
| **NSE Options (`FNO`) — ₹15,000 Prem.** | ₹40.00 | ₹22.00 | ₹10.69 | ₹0.00* | ₹9.12 | ₹0.00 | **₹81.81** | **54.54 bps (0.545% of prem.)** |

*\*Stamp duty `0.003%` on ₹15,000 = `₹0.45`, rounding to `₹0` on single-lot standalone or `₹1` depending on multi-lot contract aggregation.*

### Critical Structural Insights from the Cost Table:
1. **Small-Ticket Equity Death Trap:** On a ₹25,000 `MIS` trade, explicit cost alone is **22.43 bps** (and on ₹25,000 `CNC`, **50.67 bps**!) because ₹40 round-trip flat brokerage dominates small orders. Minimum economically sane order notional is **`>= ₹50,000–₹1,00,000`** per stock leg.
2. **Impact of Budget 2026 F&O STT Hike:** Raising Futures STT from `0.02%` to **`0.05%`** adds `₹540` per ₹18L single-lot round-trip (`₹360 -> ₹900`), making `84%` of total Futures explicit cost pure government STT! Similarly, `0.15%` Option sell STT + `0.03553%` NSE options txn fee creates massive drag on high-churn option scalping.
3. **Implicit Execution Friction (`Spread + Slippage + Market Impact`):** Add **`3 to 12 bps`** round-trip for liquid Nifty 100/200 cash or `1–3 ticks` in F&O (`Reasoned Estimate`).
   - Total **All-In Variable Friction** = **`~12–20 bps` (`MIS` ₹1L)**, **`~34–42 bps` (`CNC` ₹1L)**, **`~8–12 bps` (`Futures` notional)**, **`~65–120+ bps` (`Options` premium)**.

---

## 3. Infrastructure & Operational Fixed Cost Budget (Monthly & Annual)

| Cost Item | Lean Local Mac Topology | Production Hybrid Topology (Mac Dev + Mumbai VPS) | Notes / Evidence |
| :--- | :---: | :---: | :--- |
| **Groww Trade API Paid Plan** | **₹588.82 / mo** (`₹499 + 18% GST`) | **₹588.82 / mo** (`₹499 + 18% GST`) | Required for Live Data & Historical Candles `[Verified Fact]` |
| **Demat AMC (Groww)** | **₹0** | **₹0** | Zero AMC on Groww `[Verified Fact]` |
| **Static IPv4 / Cloud Hosting** | ₹500–₹1,500 / mo *(ISP Static IP add-on, if available)* | **₹1,200–₹2,500 / mo** *(AWS `ap-south-1` `t3.small/medium` + Elastic IP)* | Required for SEBI Static IP mandate `[Reasoned Estimate]` |
| **External Multi-Year Intraday Historical Data** | ₹500–₹3,000 / mo *(amortized/vendor tier)* | ₹500–₹3,000 / mo | Needed to overcome Groww's 3-month intraday cap `[Reasoned Estimate]` |
| **Power / UPS Backup (Mac)** | ₹0 ongoing *(~₹4,000–₹10,000 one-time UPS/Mini-UPS)* | ₹0 *(Data center power SLA)* | Only needed if running live execution from home Mac |
| **AI Tooling (`Claude Pro`, Optional)** | *Existing user dev env* (~₹1,700–₹2,000/mo if allocated) | *Existing user dev env* | Optional dev expense; separate from trading edge check |
| **Minimum Core Trading Ops Subtotal** | **~₹1,100–₹2,600 / mo** *(excl. AI/data)* | **~₹1,800–₹3,100 / mo** *(excl. AI/data)* | **~₹22,000 – ₹37,000 / year** fixed overhead |

### Minimum Capital Viability Threshold (`Reasoned Estimate`)
Suppose fixed trading ops overhead (Groww API + Mumbai VPS + basic data) is **~₹36,000/year** (₹3,000/month):
- On **₹2,00,000** capital, ₹36,000/year alone creates a **`18.0%` fixed annual drag** before paying a single rupee of STT, brokerage, slippage, or tax — making positive net economic return statistically implausible without dangerous over-leverage!
- On **₹10,00,000** capital, ₹36,000/year is **`3.6%` fixed drag** (still meaningful; requires careful position sizing $\ge$ ₹50k–₹1L/leg).
- On **₹25,00,000+** capital, fixed ops drag drops to **`<= 1.4%/year`**, allowing proper multi-position `₹1L+` sizing and realistic diversification across 8–10 slots.

---

## 4. Gross Profit vs. Net Trading Profit vs. Post-Tax Economic Profit

Never evaluate an algorithm on Gross P&L. The true economic hierarchy is strictly cascading:

$$\begin{aligned}
\textbf{1. Gross Trading Profit } (\Pi_{\text{gross}}) &= \sum_{k=1}^{K} \left(P_{k,\text{exit}}^{\text{mid}} - P_{k,\text{entry}}^{\text{mid}}\right) Q_k \cdot s_k \\
\textbf{2. Net Trading Profit } (\Pi_{\text{net}}) &= \Pi_{\text{gross}} - \sum_{k=1}^{K} \underbrace{\left(C_{k,\text{brok}} + C_{k,\text{STT}} + C_{k,\text{exch}} + C_{k,\text{IPFT}} + C_{k,\text{SEBI}} + C_{k,\text{stamp}} + C_{k,\text{GST}} + C_{k,\text{DP}}\right)}_{\text{Explicit Friction}} \\
&\qquad\qquad - \sum_{k=1}^{K} \underbrace{\left(C_{k,\text{spread}} + C_{k,\text{slippage}} + C_{k,\text{impact}}\right)}_{\text{Implicit Execution Friction}} \\
\textbf{3. Pre-Tax Operating Profit } (\Pi_{\text{op}}) &= \Pi_{\text{net}} - C_{\text{fixed\_infra}} \quad (\text{API sub + VPS + data fees}) \\
\textbf{4. Post-Tax Economic Profit } (\Pi_{\text{post-tax}}) &= \Pi_{\text{op}} - T_{\text{income\_tax}}(\Pi_{\text{op}}) - r_{f,\text{post-tax}} \cdot E_{\text{avg}}
\end{aligned}$$

### Indian Tax Treatment Summary (FY 2026–27 / AY 2027–28) `[Verified Fact]`
1. **Equity Intraday (`MIS`):** Classified as **Speculative Business Income** under Section 43(5). Taxed at **slab rates** (up to 30% + surcharge + 4% cess). Direct expenses (brokerage, STT, exchange fees, VPS, Groww API sub) are deductible business expenses. Speculative losses set off **only** against speculative profits; carried forward max **4 years** (timely ITR-3 mandatory).
2. **F&O (`NRML`/`MIS`):** Classified as **Non-Speculative Business Income** under Section 43(5) proviso. Taxed at **slab rates**; business expenses deductible; losses set off against any income *except salary* and carried forward **8 years**.
3. **Equity Delivery (`CNC`):** Generally treated as **Capital Gains**: **STCG @ 20%** (`<= 12 months`, Sec 111A) and **LTCG @ 12.5%** (`> 12 months`, Sec 112A, ₹1.25L annual exemption). **Crucial Penalty:** Under Section 48, **STT is NOT deductible** when computing Capital Gains (`STCG`/`LTCG`), making high-turnover `CNC` swing strategies carry an extra effective tax penalty on STT! *(Note: High-frequency `CNC` traders may also be scrutinized/classified as business income depending on holding pattern & CBDT circular norms — consult a Chartered Accountant.)*
4. **Tax Audit (`Section 44AB`):** Mandatory ITR-3; digital turnover audit threshold is **₹10 Crore** (since `< 5%` cash receipts/payments), where F&O turnover = `sum(|profit| + |loss| + option sell premium received)`.

---

## 5. Sources
- Groww Brokerage, DP & IPFT Schedules: https://groww.in/pricing and https://groww.in/trade-api/docs
- Union Budget 2026 STT Revisions (effective April 1, 2026): https://www.indiabudget.gov.in / broker/exchange notifications
- SEBI "True-to-Label" Circular (`SEBI/HO/MRD/TPD-1/P/CIR/2024/92`) & NSE/BSE Transaction Charge Schedules
- Income Tax Act, 1961 (Sections 43(5), 44AA, 44AB, 48, 111A, 112A)
