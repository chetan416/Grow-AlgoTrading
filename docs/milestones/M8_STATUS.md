# M8 — Backtesting and validation engine

> **Status:** Engine implemented on synthetic data. **Owner: "proceed" (2026-12-23)**, taken as acceptance of the engine; the owner items in §7 remain open · **Branch:** `feature/trading-engine` · **Plan:** [M8_PLAN.md](M8_PLAN.md) (approved 2026-12-22, D1–D5)
> **Not done, by design:** no verdict on TF-1 or VB-1. That needs years of survivorship-free history (the data decision), and the cost rates confirmed from a contract note (D3).

## 1. Objective

Build a backtesting and validation engine that can reject a strategy honestly:

- simulate the strategies and the shared allocator day by day, with realistic fills and dated Indian costs;
- measure gross and net performance per strategy and combined, against benchmarks;
- decide pass or fail through pre-registered gates (DSR, PBO, WFE, cost stress, a single holdout look) without the experimenter being able to fool themselves.

There are **no performance results** in M8. Every run so far is on synthetic data and says nothing about either strategy.

## 2. What was built

| Step | Commit | Files | What it does |
|---|---|---|---|
| 1 Costs (T-34) | `1eb94ef` | `backtest/costs.py`, `config/costs/nse_cash_delivery.json` | Dated per-leg table (brokerage, STT, exchange, SEBI, stamp, GST, DP); each leg VERIFIED or UNVERIFIED; dates before the table are refused |
| 2 Fills, portfolio (T-35) | `dc3c5b1` | `backtest/fills.py`, `backtest/portfolio.py` | Next-open fills with slippage; gap exits at the open; limits; locked opens; participation cap; split-aware share counts; gross and net P&L per trade |
| 3 Engine (T-35, T-31) | `77061f6` | `backtest/engine.py` | One daily loop (D1) over the same strategy and allocator code paper trading will use; labelled `run_kind = BACKTEST`, `simulated = True` |
| 4 Metrics (T-38) | `df32c3c` | `analytics/metrics.py`, `backtest/summary.py`, `backtest/benchmarks.py` | G10 §4 metrics, gross and net; attribution per strategy; risk of ruin; buy-and-hold and random-entry benchmarks |
| 5 Validation (T-36) | `7133fd9` | `analytics/validation.py`, `backtest/protocol.py`, `backtest/trials.py`, `storage/experiments.py` | Split, walk-forward, WFE, DSR, PBO; append-only registry `data/experiments.db`; permanent one-look holdout claim |
| 6 Gates (T-37) | this commit | `backtest/gates.py` | The protocol end to end for one evaluation; Markdown gate report; holdout spent only on request and only after the other gates pass |

## 3. Acceptance criteria (M8_PLAN §5)

| # | Criterion | Evidence |
|---|---|---|
| 1 | Hand-computed scenario to the paisa | `test_round_trip_gross_and_net_pnl_to_the_paisa`, `test_known_answer_round_trip` (999 shares, both legs' costs, final equity) |
| 2 | Costs per leg; a contract note within ₹1 | Per-leg tests in `test_costs.py`. **Contract note: open (D3)**: the owner's charge lines are needed |
| 3 | One test per fill rule | `test_fills.py` (14 tests) |
| 4 | Metrics reproduce G10 §5 | `test_g10_ninety_percent_win_rate_trap` (expectancy −₹200, PF 0.82), `test_g10_thirty_five_percent_trend_system` (+₹470, PF 1.72), plus hand-computed Sharpe, Sortino, drawdown, CAGR, Calmar, turnover |
| 5 | DSR and PBO against published references | DSR: the Bailey and López de Prado example reproduced to 4 decimals (0.9004 at N = 100, 0.9505 at N = 46). PBO: **no published numeric example found**; constructed known-answer cases (1, 0, about 0.5 for noise, about 0 for a real edge) |
| 6 | Scrambling data after *t* changes nothing up to *t* | `test_engine_decisions_do_not_depend_on_the_future` (equity and every allocation decision) |
| 7 | Holdout: a second access is refused | `test_holdout_is_claimed_once_per_version_and_survives_reopening`, `test_full_protocol_with_lenient_thresholds`, `test_failed_gate_never_spends_the_holdout` |
| 8 | Same inputs and seed, byte-identical trade logs | `test_identical_inputs_give_identical_trade_logs`, `test_runs_are_deterministic` |
| 9 | Within 2 GB and a few minutes, 10 years × 3,000 stocks | One combined TF-1 + VB-1 run: features 9.2 s, engine 1.4 s, summary 0.3 s, peak 1.6 GB. Full TF-1 gate protocol (9-point grid): see §5 |
| 10 | `make check` green | 611 Python tests, 56 frontend tests, lint, types, build, secret scan, smoke |

## 4. Decisions made inside the approved scope

- **A backtest is a run, not a process mode.** Results carry `run_kind = "BACKTEST"`; `TradingMode` (RESEARCH, PAPER, LIVE) is unchanged because it is a shared contract with the frontend. CLAUDE.md V2 lists BACKTEST as a mode: **owner decision pending**.
- **Gross = net + costs added back**, not a zero-cost re-run (which would size positions differently).
- **Cost stress multiplies slippage and every explicit charge** (both legs). Before step 6 the stress knob scaled slippage only.
- **Risk of ruin** at 12 %, 25 % and 50 % drawdown; the 12 % level is G09's *proposed* hard halt. None is an approved limit until M9.
- **DSR's N** counts every registered discovery trial of the strategy, across versions; correlated grid points make this conservative.
- **Holdout claim per evaluation set**, written before the run; a new version may look again, with the trial count carried over. The gate runner spends the holdout only when asked (`spend_holdout=True`) and only after DSR, PBO, WFE and cost stress pass.
- **Parameters for the holdout** are re-selected on discovery plus walk-forward (net Sharpe).
- **Purged/embargoed CV and CPCV not built.** Walk-forward is strictly chronological and positions last days to weeks, so no test row is trained on. Revisit with any model whose labels overlap.
- **Registry in `storage/`**: the backtest code records through the `TrialSink` interface, so the dependency rules (`test_architecture.py`) hold.
- **Memory**: walk-forward builds one trial's features at a time (the first version held the whole grid at once, several GB at full scale).
- **No backtest CLI yet.** A command that spends holdouts on the real history is deferred until there is history long enough to split (see §6). It is a few lines on top of `evaluate`.

## 5. Full-scale run on synthetic data

The whole TF-1 protocol (9-point grid, 3 walk-forward folds, cost stress, 20 random-entry benchmark runs; 62 registered trials) on a synthetic panel of 3,000 stocks × 2,520 sessions. The prices were a **random walk with a small upward drift, so no strategy has a real edge in it**.

- **Resources:** 171 s, peak 1.4 GB. No thermal or performance warning recorded by macOS (`pmset -g therm`), relevant to T-07. The first attempt peaked at 3.2 GB: every retained run kept its full allocator log. Protocol runs now drop the decision and fill logs after summarising; the holdout keeps them.
- **Verdict: FAIL, correctly.**
  - The best of 9 discovery variants made +23.8 % net with a Sharpe of 1.37 on pure noise plus drift. Its DSR was 0.949, a hair under the 0.95 gate.
  - PBO 0.57 (≤ 0.25 required) and WFE 0.12 (≥ 0.5 required) failed clearly.
  - The 1.5× cost stress passed: the drift pays for costs.
  - The holdout was not spent.
- **What it teaches:**
  - A single in-sample Sharpe of 1.4 is easy to find by searching a small grid over noise, and the DSR alone nearly let it through. That is why the plan has several independent gates.
  - In the last walk-forward window the strategy beat 18 of 20 random-entry runs yet still trailed buy-and-hold. One window's benchmark comparison is weak evidence either way.

## 6. Known limitations

- **No verdict on either strategy.** The history in `data/` covers about a year; the split needs warm-up (260 sessions) plus several years. The historical-data decision is the blocker (docs/research/HISTORICAL_DATA_OPTIONS.md).
- **Cost table starts 2026-03-01.** Older periods must be added with sources before backtesting earlier years; the engine refuses dates without rates. Most legs are UNVERIFIED until D3.
- **Dividends are not credited** (strategies and benchmarks alike).
- **No point-in-time surveillance lists** before December 2026 (ADR-0013 P6): historical runs must opt out and the report lists the bias.
- **Buy-and-hold keeps a stopped stock at its last price**: it flatters the benchmark when a stock is delisted.
- **Square-root impact and spread** are not modelled (no spread data on daily bars); slippage is a fixed number of basis points per side, stressed 1.5×.
- **ca_review marks a symbol's whole queried range** (M7 K1), which excludes more than necessary.

## 7. Owner items

1. D3: the charge lines from one Groww delivery buy and one sell contract note (amounts only).
2. Accept or change ADR-0012 (allocation) and ADR-0013 (surveillance).
3. BACKTEST as a process mode, or keep it as a run label.
4. Mapping of repo milestones to CLAUDE.md V2 numbering.
5. The historical-data decision, which unblocks the first real gate reports.
