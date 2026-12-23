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

## Step 1: ADR-0014 and paper configuration

`28f5a1c`.
- [ADR-0014](../decisions/ADR-0014-paper-cycle-and-p2-jobs.md): the evening and morning jobs, the writer lock, idempotent steps, MISSED after 09:15. ADR-0001 is marked as amended.
- `config/paper.json` and `paper/config.py`: capital ships as `null` and P2 refuses to start. The loader refuses an allocator looser than the PAPER risk limits, or a strategy disabled there.

## Step 2: paper records and the portfolio fold

- **`trading.db` schema 2** adds seven append-only tables: account, intents, intent status log, fills (`simulated = 1` enforced by a CHECK), share rescales, session snapshots, cycle steps. They are written through `storage/paper_ledger.py`.
- **`execution/lifecycle.py`:** the intent states and the legal moves between them. An illegal move is refused before anything is written, so for example nothing can be submitted without an approval, and an unknown outcome is never resent.
- **`paper/book.py`:** the portfolio is a fold of fills and rescales, booked through the same `SimPortfolio` primitives the backtest uses (`book`, `scale_shares`; `apply` now calls `book`). Test: the fold reproduces the M8 engine's cash, shares, costs and closed trade, with and without a 1:5 split during the hold.
- **Design point found:** paper reloads a back-adjusted panel every evening, so the adj/raw factor stored at a buy date is on a different basis once a split appears. Paper therefore records each corporate action as a **share ratio measured on that day's panel** (`split_ratio`). The backtest's single panel gives the same ratio.
- **Carry-over exits:** an exit that doesn't fill completely becomes a new intent at the next close, with its own risk decision and approval (single-use approvals). The M8 engine currently re-sends a carried exit without a new risk check. Step 4 aligns the two, under the replay check.

## Step 3: paper broker and submission

- **`paper/broker.py`:** a `BrokerPort` whose order book lives in its own append-only tables, apart from the engine's intents, so reconciliation compares two records. It refuses a reused reference (like GA007) and takes only CNC orders in the cash segment. Orders are DAY orders, settled by the evening cycle from the session's bar. It can inject the same faults as `FakeBroker`.
- **`execution/submit.py`:** the order of operations:
  1. The intent must be RISK_APPROVED.
  2. The approval is consumed; a refused approval ends the intent as EXPIRED and nothing is sent.
  3. The intent is written SUBMITTING before the broker call.
  4. The broker is called once, and every outcome maps to a recorded status. Timeout, duplicate reference or anything unreadable becomes UNKNOWN_PENDING_RECON, then a lookup by reference, **never a resend**. A buy limit is rounded down to the paisa.
- **Tests:** a full chain through the real M9 gateway; single use; expiry; not sent, rejected, accepted-then-timeout; a lost submission adopted through GA007; timeout-and-never-found staying blocked; a partial day order; event-log failure not stopping the order path.
- **Found while testing:** an `ERROR` event needs error details, so the unknown-outcome event now carries them. Separately, execution's events can no longer raise into the order path; the status rows are the record.
- **Open (M13):** NSE tick sizes are not applied to limit prices (UNVERIFIED for live).

## Owner actions outstanding

- The backfill itself: about 13 months of bhavcopies, plus corporate actions over the same range.
- The verified 2027 NSE holiday list.
- Paper capital in `config/paper.json` (D3).
