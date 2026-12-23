# IPO Intelligence & Listing Opportunity Analyzer (future module)

> **Status:** Roadmap entry only (owner request, 2026-12-11). Not designed in detail, not scheduled before the trading core (M8–M14) is done. No code exists.
> **Mode:** RESEARCH only. It produces reports and recommendations; **every investment decision needs explicit human approval**. It has no path to order submission.

## 1. Why a separate module

TF-1 and VB-1 need ≥ 260 bars of history (SPEC §1.1), so a newly listed company is invisible to them for about a year. IPOs need a different kind of evidence (filings, fundamentals, subscription data) and a different decision process (an application before listing, not a market order). Mixing that into the strategy layer would break the strategies' assumptions and their attribution.

## 2. Responsibilities

| Area | Content |
|---|---|
| Discovery | Upcoming and open issues (mainboard and SME, flagged separately), dates, price band, lot size |
| Company fundamentals | From the offer document (DRHP/RHP): revenue, profit, margins, debt, use of proceeds, promoter holding, risk factors |
| Valuation and peers | Issue valuation against listed peers (P/E, EV/EBITDA, P/B where relevant) |
| Subscription | Category-wise subscription as the exchanges publish it |
| Listing analysis | After listing: listing-day and post-listing performance, recorded as evidence for future reports |
| Risk score | A transparent, rule-based score with each component shown; no opaque model |
| Suggestion | Apply / skip / watch, with the evidence and the score. A suggestion, not an order |

## 3. Boundaries

- **No execution path.** IPO applications are made by the owner through the broker's own flow. The module never calls an order or application endpoint.
- **Separate records.** IPO reports and outcomes are stored apart from TF-1/VB-1 signals and performance, with their own identifiers.
- **Graduation.** Once a listed stock has the required history, it can enter the TF-1/VB-1 universe through the normal rules, with no special treatment.
- **AI use.** Summarising offer documents is a good fit for language models (CLAUDE.md §6), but every number shown must come from the document or exchange data with a reference, never from the model.
- **Data sources** must be legitimate: exchange and SEBI publications downloaded by hand (no automated NSE collection; the memory rule applies), or a licensed provider decided later.

## 4. Open questions (for when the module is scheduled)

1. Which IPO data the broker API exposes, if any (REQUIRES BROKER CONFIRMATION).
2. A licensed source for subscription and fundamentals data, and its cost.
3. Regulatory: whether recommendation output for personal use needs any disclosure (REGULATORY CLARIFICATION REQUIRED; personal use only is assumed).
