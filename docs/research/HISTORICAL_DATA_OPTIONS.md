# Historical Daily Data for M8 — Options (first pass)

> **Status:** First-pass evaluation for the owner. **No purchase is requested yet.** The questions in §4 must be answered by the providers in writing before a recommendation becomes a purchase request.
> **Prepared:** 2026-12-11 · **Answers:** STRATEGY_SPECIFICATIONS §5 Q1 · **Labels:** VERIFIED (seen in the provider's own document), UNVERIFIED, RESEARCH-BACKED CONCLUSION.

## 1. What M8 needs

| Requirement | Why | Minimum |
|---|---|---|
| Daily OHLCV, NSE **EQ series**, all stocks | Universe is cross-sectional | ≥ 5 years, ≥ 10 preferred (SPEC §2–3, row 3) |
| **Survivorship-free**: stocks later delisted, suspended or merged | Otherwise results are biased upward | Every security that traded on each day |
| **Corporate actions** for the same period | Adjustment (ADR-0011) | Splits, bonuses, consolidations with ex-dates |
| Volume and turnover | Liquidity rule, VB-1 volume z-score | Same as bhavcopy `TtlTradgVol`, `TtlTrfVal` |
| Format we can validate | Same checks as M4 | Ideally the bhavcopy layout we already parse |
| Licence | Personal research and trading; no redistribution | Written terms |
| Fits the Mac | 10 years × ~3,000 symbols ≈ 7.5 M rows | Already sized: Parquet history (ADR-0010) |

## 2. Options

| # | Option | Coverage and survivorship | Corporate actions | Format fit | Cost | Licence | Verdict |
|---|---|---|---|---|---|---|---|
| A | **NSE Data & Analytics, "End of Day Historical Bhav Copy" (CM segment)** | Bhavcopies are daily snapshots of every traded security, so they are survivorship-free by construction (RESEARCH-BACKED CONCLUSION; confirm). Years available: UNVERIFIED | Not included as far as seen. Needs a separate historical source (§3) | Delivered by SFTP; NSE's product note mentions a **binary** EOD format (VERIFIED in the product PDF), so a new parser may be needed | Tariff lists **₹30,000/year** domestic for the CM historical bhavcopy (seen in NSE's tariff PDF via search; re-verify the current tariff) | Official source; redistribution needs written consent (VERIFIED). Personal-use terms: UNVERIFIED | **Lead candidate**, subject to §4 |
| B | NSE free daily archive, one file per day | Survivorship-free | — | Exactly our parser | Free | Manual download only: NSE terms forbid automated collection (memory rule) | **Rejected for history:** 2,500 manual downloads. Stays the daily routine |
| C | Groww paid API historical candles (about ₹589/month, A8) | Instruments **currently listed** on Groww, so not survivorship-free (A9). Depth and daily interval UNVERIFIED: the docs pages seen show 5/15/30-minute examples only | Adjustment policy UNVERIFIED | New adapter; rate limits | Monthly | Broker API terms | **Not suitable as the primary source.** Possibly useful later for intraday |
| D | NSE-authorised data vendors | Varies: ask each about delisted coverage | Varies: some sell adjusted series | Varies | Varies | Must be authorised by NSE; check the vendor list | **Possible alternative.** No vendor's delisted coverage or adjustment method was confirmed in this pass |
| E | Unofficial scrapers and free libraries | Usually current constituents only | Unknown | — | Free | Typically violates NSE terms | **Rejected** (compliance, data quality) |

## 3. Historical corporate actions

Our M6 pipeline needs ex-dates and purposes for the whole period.

- NSE's corporate-actions page lets a user download a CSV for a date range. **VERIFIED (2026-12-11):** the owner downloaded one year (11-12-2025 to 11-12-2026) in a single file. P1 ingested 2,308 actions for 1,493 symbols: 85 applied automatically, 55 held for review, 0 factor mismatches. Whether ranges of several years work the same way is untested; 5–10 one-year files would do.
- If it works, option A plus manual CA downloads covers M8 with the parser we already have.
- Mergers, demergers and rights issues will go to REVIEW (ADR-0011). Over 10 years there will be many. M8 will measure how many stocks are excluded for that reason.

## 4. Questions to ask before any purchase

To NSE Data & Analytics (address on NSE's EOD subscription page), and to any vendor under D:

1. From which year is CM-segment EOD history available?
2. Does it include every security that traded each day, including those later delisted or suspended? Is the BE series included?
3. Is a sample file and the format specification available before purchase? CSV or binary?
4. Are prices raw (as traded) or adjusted? Are corporate actions included?
5. Licence: may one individual use it for personal research and personal trading, stored locally and never redistributed?
6. Is the price a one-time purchase of history, or an annual subscription? What does a renewal add?

## 5. Next steps

1. ~~Owner: try a one-year manual corporate-actions download.~~ Done 2026-12-11: it works (§3).
2. Owner decides whether to send the §4 questions to NSE Data & Analytics (and optionally one authorised vendor). **I will not contact anyone.**
3. With the answers, I will write a recommendation with total cost and integration effort, for owner approval.

## Sources

- [NSE: EOD historical data subscription](https://www.nseindia.com/static/market-data/eod-historical-data-subscription)
- [NSE: EOD CM product note (Nov 2025)](https://nsearchives.nseindia.com//web/mediaattachment/2025-11/EOD_CM_20251120105001.pdf)
- [NSE: Other Products Tariff (01-04-2025)](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Other_Products_Tariff_01042025_.pdf)
- [NSE: Download End of the Day Data tariff (Apr 2026)](https://nsearchives.nseindia.com//web/mediaattachment/2026-04/Download_End_of_the_Day_Data_Tariff_20260424120810.pdf)
- [Groww API: historical data](https://groww.in/trade-api/docs/python-sdk/historical-data) · [Groww API: backtesting](https://groww.in/trade-api/docs/python-sdk/backtesting)
- Secondary (UNVERIFIED): [TradingQnA thread on delisted-stock history](https://tradingqna.com/t/sources-for-historical-nse-equity-data-past-constituents-and-bid-ask-depth/199882.md)
