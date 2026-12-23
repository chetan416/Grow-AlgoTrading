# M10 — Paper trading (plan)

> **Status:** **Approved by the owner (2026-12-23)**, decisions D1–D10 as recommended (§7), including ADR-0014 (P2 as two launchd jobs) and the manual backfill of past bhavcopies (D10). **Paper capital (D3) not yet set**: P2 refuses to start until the owner writes it in `config/paper.json`.
> **Scope limits:** paper only. No live orders, no Groww order endpoint, no data purchase, no capital commitment. Paper capital is a configurable number the owner sets, not an approval of real capital.

## 1. Objective

Run TF-1 and VB-1 forward, one session at a time, on data that did not exist when each decision was made. Every order follows the full live path: signal, allocation, risk decision, approval, order intent, submission, fill, portfolio, reconciliation. The only difference is a simulated broker in place of Groww.

Paper trading in M10 answers two questions:

1. **Does the system operate correctly, every day, unattended?** That means process, persistence, restarts, risk approvals, lockouts, operator commands and reconciliation.
2. **Does paper behave the way the backtest said it would?** The same code, given the same data, must make the same decisions. Every difference is either explained or a bug.

It does **not** answer "is the strategy profitable?". TF-1 and VB-1 trade a few times a month each, so weeks of paper produce a few dozen trades: far too few to measure an edge (G10; CLAUDE.md §7.4 "do not overreact to small samples"). Performance evidence comes from the historical validation (M8 gates, waiting on the data decision) and from months of paper (M15). The M10 exit gate is therefore operational, not financial (D7).

## 2. What already exists

| Piece | Where | State |
|---|---|---|
| Strategies, allocator (sizes with risk's factor, limit-price sizing) | `strategies/`, `portfolio/allocation.py` | Done (M7, M9) |
| Fill rules, cost table, split-aware portfolio accounting | `backtest/fills.py`, `backtest/costs.py`, `backtest/portfolio.py` | Done (M8); reused, not copied |
| Risk gateway, lockout log, approvals, `trading.db` risk tables | `risk/`, `storage/trading_db.py` | Done (M9) |
| Broker port, deterministic fake broker, order references, unknown-outcome lookup | `broker/ports.py`, `broker/fake.py`, `broker/order_ref.py`, `broker/recovery.py` | Done (M3); fake is in-memory only |
| Operator commands recorded by P3 | `storage/control_db.py` (`commands` table), `controlcenter/schemas.py` | Done (M3.5); nothing reads them yet |
| Daily bars, surveillance flags, corporate actions | `market.db`, Parquet history (P1) | Done (M4–M6); data arrives through the manual inbox |
| `paper/`, `execution/`, `reconciliation/` packages | | Empty placeholders |

## 3. Architecture

### 3.1 The daily cycle

With end-of-day data, the day has two moments that matter: the evening, when the bhavcopy for session *t* has been ingested, and the next morning, before the open of *t+1*. The plan uses both (D1):

```
Evening of t (after P1 has ingested t's bhavcopy; owner downloads it)
  1. Resolve orders placed for t's open, using t's bar (same fill rules as the backtest)
  2. Apply corporate actions; mark positions to t's close
  3. Risk: on_close(t) → daily-loss / drawdown lockouts; on_session_start(t+1)
  4. Strategies: exits and entries at the close of t
  5. Allocator sizes entries (× risk's size factor)  → OrderIntents, status PROPOSED
  6. Self-reconciliation: ledger vs positions vs cash; replay check (§3.4)

Morning of t+1, 09:00–09:10 IST
  7. Read operator commands from control.db (lockout, resume, cancel)
  8. For each PROPOSED intent: build RiskContext, decide(), persist the decision
  9. Approved → approval issued → intent persisted SUBMITTING → paper broker place_order
 10. Ack recorded → order OPEN; fills are resolved on the evening of t+1 (step 1)
```

Decisions are made with the morning's state, as live will be (lockout, data freshness, operator commands). The fill price for a paper order is the open of *t+1*, which is only known after that evening's bhavcopy. **The decision is always persisted before the data that settles it exists**, so look-ahead is impossible by construction. That is what makes paper evidence different from a backtest.

### 3.2 Process shape (D2)

ADR-0001 describes P2 as a resident process. For a daily system on a laptop, the plan proposes **P2 as two short launchd jobs** (evening and morning) that start, do the cycle, write `trading.db` and exit. This saves the P2 memory budget (~600 MB) for the other 23 hours. There are no resident connections to lose, and recovery after a crash is just the next run. This changes ADR-0001's description of P2, so it becomes **ADR-0014** and needs approval. The single-writer rule stays: a writer lock prevents the two jobs from overlapping.

### 3.3 Records (D4)

`trading.db` (mode PAPER, already enforced in `meta`) gains, all append-only like the M9 tables:

- `order_intents`: one row per intent with its `intent_id` (UNIQUE, also the order reference) and a status log: PROPOSED → RISK_APPROVED / RISK_REJECTED → SUBMITTING → SUBMITTED / UNKNOWN_PENDING_RECON → FILLED / PARTIAL / CANCELLED / EXPIRED / MISSED. Status changes are new rows, never updates.
- `paper_orders` and `paper_fills`: every fill row carries `simulated = 1` and the bar it was priced from.
- `cash_ledger` and `positions` are derived: the paper portfolio is a **fold of fills, corporate-action events and cost lines**, the same pattern as the lockout log. A restart rebuilds the state from the log, and reconciliation compares the rebuilt state with the stored snapshot.
- `portfolio_snapshots`: one per session close (equity, cash, exposure, gross and net P&L, per strategy).
- Envelope events for every step, so the Control Center (M11) can draw the trace from signal to fill.

A future LIVE database is a **different file** (`trading_live.db`) with its own mode stamp. Paper and live records cannot share a table (CLAUDE.md §11).

### 3.4 Replay check: the backtest–paper bridge

Each evening, the M8 engine is run over the paper period, using the same panel, strategy versions, limits and paper capital. It must reproduce every paper intent, every risk verdict and every fill to the paisa. Differences can only come from:

- things the backtest assumes healthy (missed morning runs, operator lockouts, stale-data blocks), which are recorded as such; or
- bugs, which stop paper entries until explained.

This check is what turns paper trading into evidence about the backtest (CLAUDE.md §8.4). It is cheap: the paper period is weeks long.

### 3.5 Execution and the paper broker

- `paper/broker.py`: a `PaperBroker` implementing `BrokerPort`, backed by `trading.db` rather than memory. It refuses duplicate references (like Groww's GA007) and can inject the same faults as `FakeBroker` (not sent, rejected, accepted-then-timeout) for tests.
- `execution/submit.py`: the M12 rules, written now because paper must follow them. Persist the intent before sending. Consume the approval (single use, 60 s). Send once. On an unknown outcome, look the order up by its reference (`broker/recovery.py`) and **never resend**. If it still isn't found, leave the intent blocked in `UNKNOWN_PENDING_RECON` until reconciliation decides.
- Full broker reconciliation and chaos tests remain M12. M10 reconciles the paper ledger against itself and against the paper broker's order book.

## 4. Dependencies and prerequisites

1. **Verified NSE holiday list for 2027** (owner, from NSE's circular, manual). Without it the gateway refuses every session (`session.trading_day`, fail closed). The rest of 2026 matters only if paper starts before 1 January.
2. **Paper capital** (owner, D3).
3. **Daily data discipline.** Paper advances only when the owner drops each session's bhavcopy (and the surveillance file) into the inbox. A missed day stalls the cycle: entries are blocked as stale, nothing is invented, and the cycle resumes when the file arrives (D6).
4. **Machine availability.** The morning job must run between 09:00 and 09:10 IST. launchd runs a missed calendar job when the Mac wakes, so a late run is detected and handled (D5).
5. **Enough price history for warm-up: this is the binding prerequisite.** A stock enters the universe only after 260 bars (`SharedRules.min_history_bars`; the regime filter needs 200). `market.db` holds **2 sessions** of bars today (9–10 Dec 2026); the one-year file added earlier was corporate actions. Started now, paper trading would produce **no signal until about January 2028**. Building M10 doesn't need history (the tests use synthetic sessions), but **running** it does. The options belong to the open historical-data decision (D10).

## 5. Concepts (for the owner)

- **Forward-only evidence.** A backtest can be accidentally fitted to data the researcher has seen. Paper cannot: the decision is written down before tomorrow's bar exists. This is why it is worth running even though its fills are simulated.
- **Same code, two drivers.** The backtest engine and the paper cycle call the same strategy, allocator, risk, fill and cost code. If paper needed different logic, the backtest would be testing the wrong thing (train/serve skew).
- **Event-sourced state.** Positions and cash are not "the current row in a table"; they are what the history of fills adds up to. That makes every rupee explainable and a restart safe.
- **Operational gate, not a profit gate.** See §1.

## 6. Failure modes

| Failure | Behaviour |
|---|---|
| Morning job runs late (Mac asleep at 09:00) | Orders not submitted before 09:15 are recorded **MISSED** and not filled. A daily bar can't say what price was available at 11:00, so pretending would fabricate a fill |
| Morning job doesn't run at all | PROPOSED intents expire at 15:25; the next evening records them EXPIRED |
| Evening data missing | No fills resolved, no new signals; data status stale blocks entries; exits are decided when the data arrives |
| Crash mid-cycle | The writer lock is released by the OS. The next run folds the logs, finds the last completed step and continues. Every step is idempotent by `intent_id` |
| Submission outcome unknown (injected) | Lookup by reference; never resent; stays UNKNOWN_PENDING_RECON until resolved |
| Replay mismatch | Entries blocked (reconciliation MISMATCH → HALTED, exits included per D3 of M9) until explained and resumed by the owner |
| Operator lockout in `control.db` | Applied at the next morning run, before any decision |
| Unverified calendar year | Every session refused; a clear message names the missing list |
| Corporate action under review on a held stock | Same as the backtest: `ca_review` blocks entries; the position is marked using the held factor |
| `trading.db` unwritable | No approval can be persisted, so nothing is submitted (M9 dead-man rule) |

## 7. Decisions for the owner

| # | Question | Options (recommended first) |
|---|---|---|
| **D1** | Daily timing | **Two runs: evening decides, morning risk-checks and submits before the open** (mirrors live). Alternative: one evening run with a simulated morning, which is simpler but fabricates the morning's state and the decision time |
| **D2** | P2 shape | **Two short launchd jobs, ADR-0014** (memory, robustness). Alternative: a resident process as ADR-0001 describes, idle 23 hours a day |
| **D3** | Paper capital | **The owner sets the number in `config/paper.json`; P2 refuses to start without it.** For reference only: with the approved limits (10 % cap, ₹50,000 minimum order), equity under ₹5 lakh can't open any position, and under ₹10 lakh a soft drawdown stops entries (F2). Not a recommendation of an amount |
| **D4** | Records | **Event-sourced paper portfolio in `trading.db`; a separate file for any future LIVE.** Alternative: mutable position tables, which are simpler but weaker for audit and restart |
| **D5** | Late morning run | **MISSED, no fill.** Alternative: fill at the day's VWAP proxy (turnover / volume), which is information we did not have at the time |
| **D6** | Missing evening data | **Stall and resume** (nothing invented). Alternative: skip the day, which loses exits |
| **D7** | M10 exit gate | **20 consecutive sessions with: every cycle completed or its miss recorded; replay check exact or every difference explained; no unhandled exception; kill switch (operator lockout) exercised once and applied at the next run; one restart mid-cycle recovered.** No profit criterion (§1). G11 asks for 20+ days of *live-tick* paper with 99.9 % uptime; that assumes live quotes, which the free tier and manual EOD data don't give us (contradiction recorded) |
| **D8** | Strategies in paper | **Both TF-1 and VB-1, under the shared allocator**, as in the backtest. Alternative: one at a time |
| **D10** | Price history for warm-up (part of the open historical-data decision; nothing is bought without approval) | **The owner downloads about 13 months of past daily bhavcopies from NSE's archive by hand into the inbox** (free; P1 already validates them; past bhavcopies list every stock trading that day, so the panel is survivorship-free). Roughly 270 files, plus the matching surveillance files where NSE publishes them. Alternatives: a paid vendor (needs approval and a licence check), or start paper now and wait about a year for the first signal |
| **D9** | Selling shares bought the previous session (T+1 settlement) | **Allowed in paper, flagged UNVERIFIED** until Groww confirms how CNC sells before delivery are handled (G14; REQUIRES BROKER CONFIRMATION). Exits are rare that early; each one is counted |

## 8. Acceptance criteria

1. A hand-built 5-session scenario (synthetic bars written through P1's interfaces) produces, run by run, the exact intents, decisions, fills, costs and snapshots computed by hand.
2. The replay check reproduces that scenario exactly with the M8 engine, and detects a deliberately injected difference.
3. Intent persisted before submission. Under each injected fault (not sent, rejected, accepted then timeout), nothing is sent twice and every outcome is recorded.
4. Kill a run at each step boundary; the next run completes the cycle with no duplicate and no missing record.
5. Operator lockout, resume and cancel-pending from `control.db` are applied at the next run, and audited.
6. Late morning run → MISSED; missing data → stall; unverified year → refused; each with a recorded reason.
7. Every fill and snapshot is labelled simulated; there is no code path from paper to the Groww order endpoint (architecture test).
8. P&L reconciles: snapshots equal the fold of fills and costs, gross = net + costs, per strategy and in total.
9. Each run stays inside the P2 memory target (≤ 600 MB) on the owner's real one-year panel.
10. `make check` green.
11. After the owner starts it: the D7 operational gate, reported in `M10_STATUS.md`.

## 9. Order of work

0. If D10 is approved: a backfill check. Ingest a batch of past bhavcopies on a **copy** of `data/` and confirm that out-of-order dates, monthly Parquet rebuilds and the 260-bar universe all behave. P1 reads only files placed directly in the inbox, not in sub-folders. Then the owner's real backfill.
1. ADR-0014 (cycle and process shape) and `config/paper.json` (capital, schedule).
2. `trading.db` paper tables, the portfolio fold, snapshots.
3. `PaperBroker` and `execution/submit.py` (persist, consume, send once, look up).
4. Evening cycle (steps 1–6) and the replay check.
5. Morning cycle (steps 7–10), operator commands, missed-run handling.
6. launchd job files, a `quantpilot-paper` CLI (`status`, `run evening|morning`, `replay`), and the scenario, fault and restart tests.
7. Status document; then the owner starts the 20-session run.

Each step is tested and committed separately. Steps 1–6 need no data beyond what is already stored (the tests use synthetic sessions); step 7's run needs D3, D10 and the 2027 calendar.

## Sources

CLAUDE.md §8.2–8.4, §11, §19; ADR-0001, ADR-0002, ADR-0004, ADR-0007; SYSTEM_ARCHITECTURE §3, §6, §7; M8_STATUS, M9_STATUS; G11 Phase 3 (live-tick paper, which doesn't fit the free-tier EOD constraint); G14 question 11 (no Groww sandbox; the paper broker is ours) and question 13 (CNC mechanics).
