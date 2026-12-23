# M10 — Paper trading (status)

> **Status:** In progress. Plan [M10_PLAN.md](M10_PLAN.md), approved 2026-12-23 (D1–D10). **Paper capital (D3) not yet set.**

## Step 0: backfill check (D10)

**Done on a copy of `data/`, with synthetic files.** The owner's real `data/` was not touched.

- **Setup:** 275 past sessions (18 Nov 2025 to 8 Dec 2026), built from the real 9 Dec 2026 bhavcopy (2,969 EQ/BE symbols, prices replaced by a random walk). They were dropped into the copy's inbox and ingested in **shuffled order** through `InboxProcessor`.
- **Ingestion:** all 275 accepted in 22 s. `market.db` then held 277 sessions.
- **History:** `HistoryExporter.sync` rebuilt all 14 monthly partitions in 3 s.
- **Panel and universe** (paper-style loading, with surveillance): 277 sessions × 2,802 symbols. On 9 and 10 Dec, the only sessions with real surveillance lists, **758 and 754 stocks** pass the 260-bar, liquidity, price and surveillance rules. Earlier sessions show none, because without a list every stock's status is unknown (fail closed, ADR-0013). Going forward, paper needs only each day's list.
- **Not measured here:** P2's memory. The script's 1.3 GB peak is the synthetic file generation. The evening run's memory is acceptance criterion 9, measured in step 4.

**Conclusion:** no P1 change is needed for the owner's backfill. The runbook is in [DATA_ROUTINE.md](../operations/DATA_ROUTINE.md), "Once, before paper trading".

## Owner actions outstanding

- The backfill itself: about 13 months of bhavcopies, plus corporate actions over the same range.
- The verified 2027 NSE holiday list.
- Paper capital in `config/paper.json` (D3).
