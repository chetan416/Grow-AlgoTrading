# M10 — Paper trading (status)

> **Status:** Build complete (steps 0–6, 2026-12-23). **The operational gate (criterion 11, D7) has not started**: it needs the owner's backfill, the verified 2027 calendar and paper capital (D3). Plan [M10_PLAN.md](M10_PLAN.md), approved 2026-12-23 (D1–D10).

## Acceptance criteria (M10_PLAN §8)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Hand-built scenario through P1's interfaces, matching hand-computed intents, decisions, fills, costs, snapshots | **Met** | `test_paper_jobs::test_hand_computed_round_trip_through_p1`: 9 sessions of bhavcopies and surveillance lists through P1's inbox, history export and the real panel loader. Result: 999 shares bought at 100.10, sold at 109.89, costs per the schedule, gross = net + costs |
| 2 | Replay reproduces it exactly and detects an injected difference | **Met** | the same test (replay matched, 2 fills); `test_paper_evening::test_replay_detects_an_injected_difference` |
| 3 | Intent persisted before submission; injected faults never send twice | **Met** | step 3 tests (not sent, rejected, accepted-then-timeout) |
| 4 | Killed at a step boundary, the next run completes with no duplicate or gap | **Met** | `test_reruns_and_interrupted_runs_write_nothing_twice`, `test_a_job_killed_mid_evening_is_finished_by_the_next`. Every evening step is idempotent by `intent_id` and `cycle_steps` |
| 5 | Lockout, resume and cancel-pending from `control.db` applied at the next run, audited | **Met** | `tests/test_paper_commands.py` |
| 6 | Late morning MISSED; missing data stalls; unverified year refused; each with a recorded reason | **Met** | `test_a_late_morning_is_missed…`, `test_a_stall_is_recorded_and_resumes`, `test_cycles_refuse_what_they_cannot_run`, the CLI refusal test |
| 7 | Every fill and snapshot labelled simulated; no code path from paper to the Groww order endpoint | **Met** | `simulated` on every paper record and contract; new architecture rule: `growalgo.paper` may not import `broker.groww`, secrets or network libraries (`test_architecture.py`) |
| 8 | P&L reconciles: snapshots = fold of fills and costs; gross = net + costs | **Met** | the nightly self-reconciliation step, and the round-trip tests |
| 9 | Each run within the P2 memory target on the owner's real one-year panel | **Met on the synthetic copy, target amended** | the owner set the paper-job target to 1 GB (ADR-0014, 2026-12-23). Evening ~660–680 MB, morning ~570 MB on the synthetic backfill copy; to be re-measured on the owner's real panel |
| 10 | `make check` green | **Met** | 819 Python, 66 frontend tests |
| 11 | D7 operational gate (20 sessions) | **Not started** | needs the owner actions below |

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
- **Carry-over exits:** an exit that doesn't fill completely becomes a new intent at the next close, with its own risk decision and approval (single-use approvals). The M8 engine used to re-send a carried exit without a new risk check. Step 4 aligned the two (below).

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

## Step 4: the evening cycle and the replay check

- **`paper/evening.py`**, the evening of session S, in the engine's order for one row:
  1. corporate-action rescales of positions held at the open;
  2. intents never submitted become EXPIRED;
  3. orders submitted for S are settled from S's bar with the backtest's fill rules, exits first, and the paper broker closes each DAY order;
  4. the snapshot at the close;
  5. risk at the close (mark, daily-loss and drawdown checks, the next session's start), all written in one transaction;
  6. exits and sized entries for the next session, recorded PROPOSED;
  7. self-reconciliation: the fold against the snapshot and against the paper broker's cash and holdings;
  8. the replay check.
- **Restarts.** Every step reads what is already recorded before writing, so a crashed run is simply run again. The test kills a run after the fills and before the step is marked: the rerun settles nothing twice.
- **Refusals.** The evening refuses to run on an unverified holiday year, when the session's data is missing (stall, D6), or before the previous evening has completed.
- **`paper/replay.py`.** Each evening the M8 engine is re-run over the paper period. It is given two facts paper recorded that a backtest can't know: the external lockout events (operator, data, broker and reconciliation), each applied before the decisions of the session it preceded; and the orders that never reached an open (`not_sent`). Everything else is recomputed and compared: proposals, risk verdicts, fills to half a paisa, closes, per-strategy P&L, positions and risk marks.
  - A difference is *explained* only when paper's risk rejected an order on a rule about a fact the backtest assumes healthy (order window, data, broker, reconciliation).
  - Any other difference enters a RECONCILIATION lockout for the next session, which also blocks exits (M9 D3). So does a self-reconciliation difference.
- **`paper/morning.py` (core only).** It exists now because the tests need whole cycles: risk decides, exits first and then entries in the allocator's order, each approved entry using budget; every approval is submitted through `execution/submit.py`; orders not submitted by 09:15 are recorded MISSED. A rerun keeps a decision already recorded rather than deciding twice. Operator commands and P1's data status were added in step 5.
- **Engine changes, in step with paper** (`backtest/engine.py`):
  - A decided exit stands until its shares are sold. Each close re-issues it as a new order with a new risk check, and the strategy is not asked again.
  - Its quantity is fixed at the close, so a split before the fill leaves the extra shares for the next close.
  - Every order is kept in `proposals`, with its verdict and whether it was sent.
  - With a known next session (replay), the panel's last close decides orders too.
  - Without risk, results change only when a split lands on a day with a pending exit. All 780 earlier tests pass unchanged.
- **Tests** (`tests/test_paper_evening.py`, 10): every case runs morning and evening per session, with the replay matched every evening:
  - a round trip reproducing test_engine's hand-computed fills, costs and P&L (gross = net + costs; the broker agrees);
  - an injected difference (15 bps fills replayed against 10 bps) caught;
  - a late morning recorded MISSED, and a missing morning EXPIRED;
  - an exit without a bar re-issued under a new approval;
  - a 1:5 split during the hold;
  - a killed run rerun;
  - a stray broker order caught and halting the next session, exits included;
  - the three refusals;
  - the engine re-checking a decided exit after a reconciliation halt.
- **Memory (criterion 9), measured on the step 0 backfill copy** (277 synthetic sessions × 2,802 symbols, the real TF-1 and VB-1 configs, a synthetic capital):
  - **First measurement: 1.7 GB peak.** The panel loader pulled every column through DuckDB, then made Python strings of each row's file hash, ISIN and flags.
  - **Fixes** (results unchanged; `test_lean_panel_load_equals_the_full_query` proves it):
    - the loader asks only for the panel's columns, unsorted;
    - symbols come from Arrow as codes, not strings;
    - rolling kernels work in 16 MB blocks instead of 64.
  - **Peak now ~660 MB** for one evening (panel ~550 MB, strategies ~110 MB), in about 1.5 s. That is still above the 600 MB target, and a full 550-day panel (~375 sessions) would be larger, roughly 800 MB by row count. **Open for the owner** (see the step 4 report).
  - On the same copy, one evening, morning and evening ran clean on real configs: 5 entries proposed, approved, filled and settled, replay matched.

## Step 5: the morning's checks, operator commands, missed runs

- **Order of a morning** (`paper/morning.py`), once per session and before any decision (step `morning.checks`):
  1. **Health.** Data status comes from P1's latest stored session in `market.db` and the panel's last row. Both must hold the session before this one, else STALE; P1 unreadable is UNKNOWN. Either way `data.current` rejects (fail closed), and `on_health` enters a STALE_DATA lockout that clears itself once data is current. The reconciliation input is now how the last evening actually reconciled (its reconcile and replay steps both "matched"). Before, it was read off the lockout itself, so a RECONCILIATION halt could never have been resumed.
  2. **Operator commands** (`paper/commands.py`), read from `control.db` read-only; only those with no target (P1's service commands carry one). Each is applied once, oldest first:
     - `LOCKOUT_NEW_ENTRIES`: OPERATOR lockout (REDUCE_ONLY, exits allowed);
     - `RESUME`: clears what the operator may clear, through `on_operator_resume`. A RECONCILIATION halt only once the last evening matched; automatic causes refused with the reason;
     - `CANCEL_PENDING_ENTRIES`: this session's unsent entries become CANCELLED. Exits are kept. Orders already sent are not touched, because a paper order sent before an open counts as filled at it;
     - `SET_MODE_PAPER`: nothing to change.
  3. Then decisions and submission, as in step 4.
- **Recorded once, atomically.** The outcome (APPLIED or REFUSED) goes in a new append-only `applied_commands` table (trading.db schema 3), in the same transaction as the risk events it caused, with an OPERATOR_COMMAND event on the operator's trace (P3 imports it, so the command and its outcome appear together).
- **Timing rules, for the replay.** Every risk event from the checks is stamped with the session it precedes, so the engine applies it at the same point. Two consequences:
  - commands are applied in the **morning only**: in the evening, a lockout would change that evening's sizing, which the engine applies after sizing;
  - a command recorded **after** a session's checks waits for the next session, even if the morning is rerun.
- **Every morning leaves a record** (D7): `morning.done` with counts, or `morning.blocked` with the reason (previous evening not completed; `control.db` present but unreadable, where the morning refuses to run rather than ignore a kill switch it cannot read). Its intents are then MISSED or EXPIRED as before.
- **Lifecycle:** RISK_APPROVED → CANCELLED added (an operator cancel before sending; the approval is left unused).
- **P3:** the "command recorded" message now says which process applies it (paper morning run, or P1).
- **Tests** (`tests/test_paper_commands.py`, 9), with the replay checked every evening:
  - kill switch then resume, each applied once and on the operator's trace;
  - cancel;
  - a command after the checks waiting a session;
  - resume refused while reconciliation disagrees;
  - stale P1 data locking entries, then clearing itself;
  - the data-status rule;
  - both blocked mornings recorded;
  - only P2's commands read;
  - SET_MODE_PAPER.
- **Known limit:** a replay difference that is not a bug but is not in the explained list keeps reconciliation MISMATCH every evening, so RESUME stays refused. Today the only way out is a code change that explains it. An "acknowledge difference" command would need its own decision (M12 reconciliation is the natural place).

## Step 6: the jobs, the CLI and the job files

- **`paper/jobs.py`**: the jobs as launchd runs them. Each takes `data/paper/p2.lock` (`flock`, released by the OS if the job dies) and exits when done.
  - `start(session)`: the owner's explicit first step. Opens the account with the configured capital. Calendar, trading day and capital are checked before `trading.db` is created, so nothing starts by accident or on a guessed date.
  - `evening()`: catches up every session after the last completed evening that P1 holds, in order. It stops at the first one missing (or not yet exported to history) and waits (D6).
  - `morning()`: today's session (IST) only. A day that is not a trading day, or the first session (paper starts with an evening), has nothing to do. A morning whose previous evening has not completed is refused and recorded **before** a panel is loaded.
  - Every panel is loaded `as_of` its own session, so no later corporate action reaches into a decision. It starts 550 days back, or at the paper start if that is earlier, because the replay re-runs the whole paper period.
- **`quantpilot-paper`** (`paper/__main__.py`): `start`, `run evening|morning`, `status` (read-only, never creates the file), `replay` (writes nothing), `launchd --out DIR`. Exit 0 means done, nothing to do, or waiting for data; 1 means refused or failed, with the reason logged.
- **`paper/launchd.py`**: writes the two job files (evening 20:00/22:00/07:30, morning 09:02) and **never installs them**. It refuses unless the Mac's time zone is IST all year, because launchd uses local time. Install steps are in `docs/operations/PAPER_RUNBOOK.md`.
- **Control Center:** a **Resume** box on the Risk page while a lockout is active; it records RESUME with a reason. The emergency-stop dialog no longer says P2 is not built. Without Resume, the D7 kill-switch exercise could not be cleared from the UI.
- **Tests:**
  - `tests/test_paper_jobs.py` (9):
    - not started;
    - catch-up, then waiting for data;
    - a stalled exit day: morning blocked, exit EXPIRED and re-issued, replay matched;
    - the lock;
    - a job killed mid-evening and finished by the next;
    - mornings with nothing to do;
    - real `market.db` and Parquet history through P1's ingestion with the real TF-1/VB-1 configs;
    - the CLI's refusals (capital unset; the bundled 2026 calendar unverified);
    - the job files.
  - Frontend: 2 new tests.
- **Memory, re-measured through the jobs**, one process per job as launchd runs them (backfill copy: 277 synthetic sessions × 2,802 symbols, real configs, a synthetic capital):
  - start: 88 MB;
  - evening: **659 MB / 678 MB**, 1.1 s;
  - morning: **567 MB**, 0.3 s.

  The second evening settled 5 fills and the replay matched. Still above the 600 MB target; the owner decision is open.
- **Not done here:** launchd installation (owner), and a run on real data (needs the backfill, the 2027 calendar and capital).

## Control Center pages (owner request, 2026-12-23)

The owner asked for the frontend to show what M8–M10 built, ahead of M11. Read-only throughout; nothing in P3 can place, change or cancel an order.

- **Backend (P3):** `storage/trading_reader.py` (read-only `trading.db` and `experiments.db`, PAPER only), `controlcenter/p2_view.py`, four routes (`/paper/portfolio`, `/paper/intents`, `/risk/status`, `/research/trials`; API_CONTRACTS §5). `/system/status` reports P2's last evening run and the paper lockout. Paper events now reach the Traces & Events stream.
- **Frontend:** pages G Portfolio, F Orders, E Risk and J Research replace their placeholders. Every paper page carries a SIMULATED banner and the backtest page a BACKTEST banner; P&L shows its sign in text, not only in colour. Overview, Signals and Performance stay placeholders (M11).
- **Not included:** an equity chart. The pages use tables; a chart library (Recharts is in the CLAUDE.md candidate list) is a new dependency, left for M11.
- **Tests:** `tests/test_p3_paper.py` (6: a real paper round trip read back through the API, a reconciliation halt, a LIVE file refused, trials, contract names in step with the engine); `frontend/src/test/paper.test.tsx` (8).

## Owner actions outstanding

- The backfill itself: about 13 months of bhavcopies, plus corporate actions over the same range.
- The verified 2027 NSE holiday list.
- Paper capital in `config/paper.json` (D3).
