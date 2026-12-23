# M9 — Independent risk engine

> **Status:** **Accepted by the owner (2026-12-23)**, with decisions F1 (a) and F2 (accept for paper) in §5. · **Branch:** `feature/trading-engine` · **Plan:** [M9_PLAN.md](M9_PLAN.md) (approved 2026-12-23, D1–D8 as recommended)
> **Scope limits that still hold:** this milestone does not authorise live trading, historical data purchases or a capital amount. LIVE stays refused by the gateway (`mode.allowed`: "readiness checks are M15"), and both strategies ship **disabled** in the LIVE limits.

## 1. Objective

Every order, in every mode, passes one deterministic risk gateway. The gateway is independent of strategy code and of any AI component. It approves or rejects with recorded evidence and never resizes. Execution accepts only a persisted approval bound to that exact intent, and only once.

## 2. What was built

| Step | Commit | Files | What it does |
|---|---|---|---|
| 1 Limits and types | `f909696` | `config/risk_limits.json`, `risk/limits.py`, `risk/model.py` | Versioned limits file with a source for every value; PAPER and LIVE sections; the loader refuses LIVE limits looser than PAPER; `OrderIntent` with a deterministic `intent_id` (a valid Groww order reference) and a `content_hash` that binds every field plus the mode |
| 2 Rules (T-40) | `e51b362`, `87f8be4` | `risk/gateway.py` | `decide()`: 23 rule evaluations for an entry, 11 for an exit, all run (no short-circuit) so the evidence is complete; any exception inside a rule becomes a rejection |
| 3 Lockout (T-41, engine half) | `1ea915f` | `risk/lockout.py` | An append-only event log (ENTER, CLEAR, MARK, PEAK_RESET) folded into the current state; the most restrictive cause wins; a process with no state starts `HALTED` |
| 4 Approvals (T-39) | `c35b6b4` | `risk/approvals.py`, `storage/trading_db.py` | Intent-bound, single-use approvals with a 60 s TTL, issued at submission; `trading.db` risk tables, all append-only by trigger; consumption checked and recorded atomically; refusals recorded too |
| 5 Backtest integration (D5) | `d299b61` | `backtest/risk_bridge.py`, `backtest/engine.py`, `backtest/protocol.py`, `backtest/gates.py` | The same gateway decides every backtest order when `BacktestConfig.risk` is set; lockouts follow the simulated closes; the allocator sizes with the factor risk publishes; the gate report gains a risk section |
| 6 Status and matrix | this commit | this file, matrix rows T-39 to T-41, roadmap; property test for criterion 7 | |

### How the pieces fit

```
signal at the close ──► allocator sizes (× risk's size factor) ──► OrderIntent
                                                                     │
next morning: RiskContext (portfolio, lockout log, data, broker) ──► decide()
                                                                     │
                       RiskDecision (every rule, pass or fail) ──► trading.db
                                                                     │ approved
                          RiskApproval (intent hash, mode, 60 s) ──► execution consumes once
```

In a backtest the last two boxes are skipped: no `trading.db`, and the decision is used directly. Everything above them is the same code.

## 3. Acceptance criteria (M9_PLAN §9)

| # | Criterion | Evidence |
|---|---|---|
| 1 | Every rule at, just below and just above its limit | `test_risk_gateway.py`: parametrised at/inside/outside tests for position weight, risk per trade, cash floor (with pending entries), total and per-strategy positions, strategy exposure, entries per day, hard and soft drawdown, price band, order window |
| 2 | Missing, mismatched, expired, reused and wrong-mode approvals refused | `test_trading_db.py`: `test_approval_is_persisted_and_consumed_once`, `test_changed_or_late_intents_are_refused_and_recorded`, `test_missing_approval_is_refused`, `test_wrong_mode_is_refused_everywhere`, `test_one_approval_per_intent_even_if_the_gateway_is_bypassed` |
| 3 | Lockout transitions, restart recovery, `RESUME` not clearing an active cause | `test_risk_lockout.py` (17 tests), including `test_state_is_a_pure_fold_of_the_events` and `test_startup_view_refuses_entries_and_exits` (recovery = re-fold the stored log), `test_automatic_daily_loss_cannot_be_resumed_early`, `test_stale_data_and_broker_clear_themselves_and_refuse_resume`, `test_reconciliation_mismatch_blocks_exits_until_matched_and_resumed`; `test_lockout_log_round_trips_and_emits_events` |
| 4 | Kill switch: each trigger blocks new entries (engine half) | Automatic breach: the daily-loss and drawdown tests. Operator: `test_operator_lockout_and_most_restrictive_state_wins`. Dead-man: `test_startup_view_refuses_entries_and_exits`, `test_an_unwritable_store_issues_nothing`. **Not yet wired:** reading `LOCKOUT_NEW_ENTRIES` from `control.db` and cancelling working orders within 2 s; both need the P2 process (M10) and execution (M12) |
| 5 | Fail closed: a missing input is rejected by name | `test_missing_inputs_default_to_rejection`, `test_bad_context_is_rejected_by_name`, `test_an_error_inside_a_rule_rejects` |
| 6 | Determinism | `test_decision_never_changes_the_intent_and_is_deterministic`, and the property test below |
| 7 | Risk never increases a quantity | `test_property_risk_never_changes_an_order`: 500 seeded random intents and contexts; the decision carries the very intent it was given, unchanged, and is reproducible |
| 8 | Independence from strategies, network, credentials and AI | `test_architecture.py` (risk may not import `growalgo.strategies`; domain layers may not import adapters or network/credential libraries) |
| 9 | Backtest scenario reproduced by hand | `test_backtest_risk.py::test_soft_drawdown_halves_sizes_and_the_hard_limit_stops_entries`: four stocks fall ₹4 a day; drawdown ~3.2 % → full size, ~11.2 % → exactly half the shares, ≥ 15 % → `DRAWDOWN_HARD` entered once and the next entry rejected by `lockout.entries` and `drawdown.hard`. Also `test_daily_loss_blocks_the_next_session_only` |
| 10 | `make check` green | Lint, types (143 files), 745 Python tests, 56 frontend tests, build, secret scan, smoke |

## 4. Decisions made inside the approved scope

- **The sizer reads risk's size factor; risk does not resize.** Under the soft drawdown limit the gateway halves its position and risk-per-trade caps. A full-size order would simply be rejected, so the allocator is given the factor (`lockout.size_factor`, and the soft-drawdown factor) and sizes to it. This keeps D4 (reject, never resize) and is how paper sizing must work in M10.
- **Backtest health inputs are assumed healthy**: broker connected, reconciliation matched, data current. This is listed as a known bias in every run and in the gate report.
- **The backtest calendar is the panel's own dates**, all treated as verified trading days. The NSE holiday list's verification therefore does not affect backtests. It does affect paper trading (see §6).
- **A hard-drawdown halt never resumes inside a backtest.** There is no owner to review it, so a simulated strategy that hits 15 % stops entering for the rest of the run. That is deliberate: it is what would happen until the owner acts.
- **Resuming after a hard-drawdown halt resets risk's own peak to current equity** (PEAK_RESET). Without that, the halt would re-enter at the next close forever.
- **The duplicate rule blocks only approved intents**, so a signal rejected for a transient reason (stale data) can be re-evaluated.
- **Protocol runs keep risk counts only.** As with decision logs in M8, per-decision records and daily marks are dropped after summarising; the holdout run keeps them.
- **No exit order is queued on the panel's last row**, because there is no next open to fill it.

## 5. Findings for the owner (information, not tuning)

Both came out of step 5. **Owner decisions (2026-12-23): F1 option (a), implemented; F2 accepted for paper trading, to be revisited with the capital amount.** Neither changed a risk limit.

**F1. The allocator sizes at the signal close; risk measures at the limit price.** For a limit order, risk counts the most the order could cost (quantity × limit). The allocator sizes at the reference close. VB-1 sets its limit at close × (1 + p) and its stop at 2p, where p is the ATR fraction (floored at 1.5 %). When p < 2.5 %, the 10 % weight cap binds, and the order measured at its limit is 10 % × (1 + p), above the cap, **so every such VB-1 entry is rejected**. Near the cash floor the same gap makes `exposure.cash_floor` reject. TF-1 places market orders and is unaffected.

Measured on synthetic random-walk panels (500 stocks × 1,000 days, ₹20 lakh test capital, not a performance result):

| Daily volatility | VB-1 entries accepted by the allocator | Rejected by risk | Rules |
|---|---|---|---|
| 2 % | 252 | 0 | — |
| 1.2 % | ~200 | 12 | 10 `exposure.cash_floor`, 2 `exposure.position` |
| 1.2 %, then a common 30-day 1 %/day fall | ~140 | 14 | 12 `exposure.cash_floor`, 2 `exposure.position` |

Many large NSE stocks have p under 2.5 %, so on real data the rate would probably be higher. That is an estimate; it needs the real-history run.

Options:

- **(a) Recommended:** the allocator sizes limit orders at the limit price (the cost risk will measure). Positions shrink by p (about 2–3 %), the two layers agree by construction, and the risk limits stay as they are. This changes M8 sizing for VB-1 slightly, so it needs approval.
- **(b)** Risk measures entries at the reference close. Rejected as a recommendation: it relaxes a risk control so that more trades get through.

**Done (option a):** `portfolio/allocation.py` divides the weight, cash and strategy-budget caps by the limit price when an order has one (`test_limit_orders_are_sized_at_the_limit`, `test_a_limit_order_is_sized_at_its_limit_so_risk_agrees`). Re-measured on the same three synthetic panels, risk rejected **0** entries in each (before: 0, 12, 14), the cash-floor rejections included: they had the same cause.

**F2. Halved sizes fall under the minimum order below ₹10 lakh of equity.** Halved, the 10 % cap is 5 % of equity. The allocator's minimum notional is ₹50,000. Below ₹10 lakh of equity, a halved position is under the minimum, so **the soft drawdown limit stops new entries instead of halving them** (`test_below_rs_10_lakh_a_halved_size_is_under_the_minimum_order`). This is not necessarily wrong; it is stricter than the plan described. It matters for whatever capital amount the owner eventually chooses (still unapproved). Choices: accept it and document it, or set the minimum notional relative to equity. My recommendation is to accept it for paper trading and decide alongside the capital amount.

On these synthetic panels the daily-loss and drawdown limits never fired: trailing stops kept the maximum drawdown under 8 %. They fire in the purpose-built tests. How often they would fire on real history is unknown until the data decision.

## 6. Prerequisites recorded for M10 (paper trading)

- **NSE holiday calendar.** `domain/nse_holidays.json` has no verified year (2026 is partial). The gateway refuses any session in an unverified year (`session.trading_day`, fail closed), so **no paper order can be approved until the 2027 list is completed from NSE's circular and marked verified**. The owner adds the dates through the manual process (no automated NSE downloads).
- **P2 wiring:** build `RiskContext` from the paper portfolio, P1's data status and the lockout log in `trading.db`; read operator commands from `control.db`; record health inputs as they are (paper: broker always healthy, recorded as such).
- **Sizing with risk's factor** (§4), in paper as in the backtest.

## 7. Owner items

Decided 2026-12-23: F1 (a), F2 accepted for paper, M9 accepted.

Still open from earlier milestones: contract-note charge lines (M8 D3); ADR-0012 and ADR-0013 acceptance; BACKTEST as a mode vs. the `run_kind` label; mapping the repo onto the CLAUDE.md V2 milestone numbers, and `PROJECT_STATUS.md` (V2 §20); the historical-data decision.

## Sources

M9_PLAN.md and its sources (G09 §1–2, G08 Engine 7, C-09, CLAUDE.md §5C, §8, §11). Measurements from `scratchpad/risk_measure.py` (synthetic data, not committed).
