# NSE Surveillance Lists — Findings and Recommended Exclusion Policy

> **Status:** **Approved by the owner (2026-12-11) and implemented in M7 (ADR-0013).** Verified on the owner's real `REG1_IND` files for 09 and 10 Dec 2026 (§3a, §6).
> **Prepared:** 2026-12-11 · **Relates to:** STRATEGY_SPECIFICATIONS §1.1 and §5 Q3; memory rule "no automated NSE downloads"
> **Labels:** VERIFIED FACT (seen in an NSE document), UNVERIFIED (secondary source or not yet seen), REQUIRES BROKER CONFIRMATION.

## 1. Why this matters for TF-1 and VB-1

Surveillance frameworks select stocks on **unusual price movement, volatility and volume**. Those are exactly the conditions our breakout rules look for. Without a filter, both strategies will tend to buy stocks the exchange has just put under surveillance, where:

- margins rise (up to 100 %),
- settlement may move to trade-for-trade (no intraday netting),
- price bands narrow (5 % or less), so upper and lower circuits lock more often,
- in the strictest stages, trading is allowed only once a week.

Each of these breaks an assumption in our cost and fill model (SPEC §1.4).

## 2. The frameworks

| Framework | Targets | Main consequences | Source / label |
|---|---|---|---|
| **ASM, long-term** | Stocks with sustained abnormal price or volume behaviour | Staged. Higher margins; Stage IV moves the stock to trade-for-trade settlement (**BE series**) with 100 % margin. Exit reviewed after 90 calendar days, then weekly | NSE ASM FAQ v1.2 (Aug 2026); NSE circulars 2026. Stage IV and the BE shift: VERIFIED in circular summaries. Per-stage margins: UNVERIFIED |
| **ASM, short-term** | Short bursts of price variation or volume | Higher margin for a short period | NSE ASM FAQ. Details UNVERIFIED |
| **GSM** | Prices not commensurate with financial fundamentals | 4 stages (reduced from 6). Trade-for-trade, price band ≤ 5 %, Additional Surveillance Deposit 50–100 % of trade value, trading once a week, and at Stage IV no upward price movement | NSE GSM FAQ v1.1 (Jun 2026). Stage table seen for SME only; mainboard details UNVERIFIED |
| **ESM** | Market cap < ₹1,000 crore, selected on price variation, standard deviation, PE and similar | Stage I and II. Trade-for-trade and price bands | NSE ESM FAQ. NSE states that shortlisting "is purely on account of market surveillance" and is not an adverse comment on the company: VERIFIED |
| **Trade-for-trade (BE)** | Stocks moved out of rolling settlement | Each trade settles by delivery; no netting | Already excluded: TF-1 and VB-1 trade the **EQ series only** |

**Publication** (VERIFIED for ASM, likely for the others): lists change at end of day through exchange notices, and current lists appear under NSE's reports pages (for example `nseindia.com/reports/asm`).

## 3. What our data already catches, and what it doesn't

| Signal | Caught now? |
|---|---|
| Stock moved to the BE series | **Yes.** EQ-only universe; the stock drops out |
| ESM, GSM or ASM stages that keep the stock in EQ | **No.** The bhavcopy carries no surveillance flag |
| Narrower price band | Partly. Locked bars (O = H = L = C) are skipped |

## 3a. Data source found in a real NSE download (2026-12-11)

The owner downloaded NSE's **"Reports – Daily (multiple)"** bundle for 09 and 10 Dec 2026. It contains `REG1_IND<ddmmyy>.csv` (and `REG_IND`, same header but extra trailing empty fields; `REG1_IND` is the cleaner file). It is a **per-stock regulatory indicator file**, one row per security, with columns including:

`Symbol, Series, Status, GSM, Long_Term_Additional_Surveillance_Measure (Long Term ASM), Short_Term_Additional_Surveillance_Measure (Short Term ASM), ESM, Insolvency_Resolution_Process(IRP), Default, Loss making, Under BZ/SZ Series, Pledge, …`

- **VERIFIED (file seen):** 3,607 rows on 10 Dec 2026; `Status` is A or S; indicator cells hold `100` for most stocks and small integers (0–4) for others.
- **Inferred, to confirm against NSE's file description:** `100` = not applicable; `0–4` = the stage (GSM has a Stage 0; IRP uses 0 and 1).
- **Counts on 10 Dec 2026, EQ series (2,797 stocks):** 136 on at least one list (GSM 22, long-term ASM 89, short-term ASM 22, ESM 3).
- **Why it matters:** of the 797 EQ stocks that pass the price rule (≥ ₹50) and a one-day ₹10 crore turnover proxy, **43 (about 5 %) are on a list.** The liquidity rule does not remove them; a surveillance rule is needed.

This file comes in the same manual daily download as the bhavcopy, so it adds no new source and no new website. It replaces the per-list report pages in P3 below.

## 4. Recommended policy (for approval)

| # | Rule | Recommendation |
|---|---|---|
| P1 | **New entries** | Exclude any stock on the current ASM (long- or short-term, any stage), GSM (any stage, including Stage 0) or ESM (any stage) list, **or under the insolvency process (IRP)**. Implemented as one more universe rule: `on_surveillance = False`. A stock missing from the file is treated as flagged (fail closed) |
| P2 | **Held positions** that enter a list | Treat as out of the universe. TF-1 then exits after 5 sessions (existing rule) and VB-1 at its time stop, unless a stop fires first. Raise an alert the same evening. No forced same-day exit: a forced sale into a narrowed price band can be worse than the stop |
| P3 | **Source** | NSE's daily regulatory indicator file `REG1_IND<ddmmyy>.csv` (§3a), **downloaded by hand** into `data/inbox/` with the bhavcopy (no automated NSE downloads: memory rule and NSE terms). Detected by header, archived and versioned like the bhavcopy and corporate actions (ADR-0011 pattern) |
| P4 | **Update frequency** | **Each trading day**, after the close, with the bhavcopy. The lists change daily |
| P5 | **Staleness** | If the newest list is older than the newest bhavcopy, raise a warning. If it is older by more than **5 trading days**, block new entries (fail closed). Exits are never blocked |
| P6 | **Backtests (M8)** | Point-in-time historical lists are not in our data. Record this as a known bias: backtests will include some trades live mode would refuse. Report the share of backtest entries on stocks that later became BE as a sensitivity check. Do not reconstruct history from circulars unless M8 shows the bias is material |
| P7 | **Broker** | REQUIRES BROKER CONFIRMATION: whether Groww blocks or warns on orders in surveillance stocks, and whether its API exposes a surveillance flag. If it does, use it as a second check, not the only one |

**Why exclude every stage, not only the strict ones:** being on any list means the exchange has seen unusual behaviour. Our liquidity rule (₹10 crore median turnover) does not cover margin, deposit or settlement changes. Excluding them costs some trades; it does not loosen any existing control.

## 5. Before implementation

1. Owner approves or changes P1–P7.
2. ~~Owner downloads one sample of each list.~~ Done: `REG1_IND` files for 09 and 10 Dec 2026 are in hand (§3a). Confirm the meaning of `100` and the stage codes against NSE's file description.
3. Add a daily step to `docs/operations/DATA_ROUTINE.md`.

## 6. Implementation result (2026-12-22, scratch copy of the owner's data)

| File | Result |
|---|---|
| `REG1_IND091226.csv` | Accepted: 3,602 securities, 477 flagged (all series and measures) |
| `REG1_IND101226.csv` | Accepted: 3,607 securities, 482 flagged |
| `REG_IND101226.csv` | Accepted: 0 new rows (same flags as `REG1_IND`) |

On the strategy panel (EQ only, IRP included, missing stocks counted as flagged), 141 of 2,788 EQ stocks are excluded on 10 Dec 2026, **46 of the 797** that pass the price and one-day liquidity proxy. History export verified clean.

## Sources

- [NSE: Additional Surveillance Measure](https://www.nseindia.com/static/regulations/additional-surveillance-measure)
- [NSE ASM FAQ, v1.2, Aug 2026](https://nsearchives.nseindia.com//web/mediaattachment/2026-08/FAQs_-_Additional_Surveillance_Measure_ASM_20260812103311.pdf)
- [NSE: Graded Surveillance Measure](https://www.nseindia.com/static/regulations/graded-surveillance-measure)
- [NSE GSM FAQ, v1.1, Jun 2026](https://nsearchives.nseindia.com//web/mediaattachment/2026-06/FAQs_-_Graded_Surveillance_Measure_GSM_Version_1.1_20260612125858.pdf)
- [NSE ESM FAQ](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/FAQs%20-%20Enhanced%20Surveillance%20Measure%20%28ESM%29_Updated.pdf)
- Secondary (UNVERIFIED): [mirror of NSE ASM circulars, 2026](https://rhnvrm.github.io/stock-market-circulars/circulars/nse/2026/nse-2026-05-14-277cce922fab6b1f-applicability-of-additional-surveillance-measure-asm/); [Angel One on the ASM list](https://www.angelone.in/news/share-market/list-of-stocks-under-asm)
