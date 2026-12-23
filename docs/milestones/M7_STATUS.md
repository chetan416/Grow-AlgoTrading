# M7 — Strategies TF-1 and VB-1, shared allocation

> **Status:** Implemented, **owner review pending** · **Branch:** `feature/trading-engine` · **Decision records:** ADR-0012 (allocation), ADR-0013 (surveillance flags), both Proposed
> **Owner decision (2026-12-11):** TF-1 and VB-1 both approved for implementation as independent strategies under one portfolio and risk architecture. Not approved: live trading, data purchases, a capital amount.

## 1. Objective

Turn the two approved specifications into code that:

- produces entry and exit signals from adjusted daily panels, causally;
- keeps each strategy's identity, configuration and version separate;
- applies the portfolio limits once, across both strategies combined;
- is ready for M8 to backtest each strategy alone and both together.

There are **no performance results** in M7. Nothing here says either strategy makes money.

## 2. What was built

| Area | Files | Notes |
|---|---|---|
| Kernels | `features/kernels.py`, `specs.py` | New: `rolling_median` (turnover rule), `rolling_percentile` (VB-1 compression), `valid_count` (history rule). Rolling statistics now run in memory-bounded blocks (64 MiB), because unblocked std/median/rank at n = 260 on the full universe needed about 15 GB |
| Market panel | `strategies/market.py`, `storage/panels.py` | `MarketData`: dates × symbols, raw and adjusted, EQ only. `truncate(t)` gives what was known at a close. The storage side is the only bridge to Parquet/DuckDB |
| Shared rules | `strategies/common.py` | Universe (SPEC §1.1), equal-weight regime index (§1.2), locked bars, ATR %, causal forward-fill, next-open fill lookup. `SPEC_RULES` holds the spec values |
| Contract | `strategies/base.py` | `EntryCandidate`, `ExitSignal`, `ExitCheck` (with `Unchecked` reasons), `OpenPosition`, `StrategyConfig` with `config_hash`, grid validation |
| TF-1 | `strategies/tf1.py`, `config/strategies/tf1.json` | Donchian breakout; chandelier stop; 5-session universe exit. Version 1.0.0, N = 55, k_stop = 3.0 |
| VB-1 | `strategies/vb1.py`, `config/strategies/vb1.json` | Compression → Keltner breakout with volume; floor; gap limit; trail, time and EMA exits. Version 1.0.0, q = 0.2, k_band = 2.0, T_max = 20 |
| Registry | `strategies/registry.py` | Config file → validated config → strategy |
| Allocation | `portfolio/allocation.py`, `config/portfolio_allocation.json` | One owner per stock, priority on overlap, global and per-strategy limits, every candidate gets a reason code (ADR-0012 §3) |
| Surveillance (owner-approved policy, ADR-0013) | `domain/surveillance.py`, `marketdata/surveillance.py`, inbox route, `market.db` table `surveillance_flags` (schema 3), `history/surveillance.parquet`, `strategies/market.py` (`surveillance_panel`), universe rule, `quantpilot-data status` line | NSE's `REG1_IND` file by hand; stage cells; fail closed on missing or stale lists; backtests must opt out explicitly |

## 3. Acceptance criteria

| # | Criterion (owner's M7 instructions) | Evidence |
|---|---|---|
| 1 | TF-1 first, then VB-1, independent specs preserved | Separate modules, params and configs; no shared signal code beyond SPEC §1 |
| 2 | Signals not combined | Strategies never see each other; only the allocator sees both, and only to apply limits |
| 3 | Separate identities, configs, versions | `strategy_id`, `version`, `config_hash` on every output; `test_config_hash_changes_with_parameters_and_version_only` |
| 4 | Shared eligibility, market filter, sizing, costs | `common.py` used by both; slippage per strategy as specified (10 / 20 bps) for M8 |
| 5 | 10 % per stock and other limits across both combined | `test_combined_exposure_to_one_stock_never_exceeds_the_weight_cap`, `test_stock_held_by_one_strategy_is_not_bought_by_the_other`, `test_global_position_limit_counts_both_strategies` |
| 6 | Duplicate and overlapping signals: explicit policy | `test_overlap_goes_to_the_priority_strategy_and_is_recorded`, `test_strategy_budget_full_lets_the_other_strategy_take_the_stock`, `test_duplicate_signal_from_one_strategy_is_dropped`, `test_pending_exit_is_not_re_entered_and_frees_nothing_yet` |
| 7 | No relaxed risk controls | Spec values pinned by `test_spec_rules_match_the_approved_specification` and `test_repository_policy_matches_the_spec_limits`; parameters outside the approved grids refused |
| 8 | Tests: entry, exit, stop, gaps, missing data, corporate actions, market filter, sizing edges | 46 strategy tests and 25 allocation tests (§4) |
| 9 | No profitability claims, no tuning | Configs are spec defaults; no data was used to choose anything |
| 10 | Causality (T-31) | Future-scramble tests (3 seeds × 4 rows TF-1, × 3 rows VB-1) for entries and exits; `truncate(t)` gives identical entries |
| 11 | Fits the Mac | 3,000 symbols × 2,520 days: TF-1 4.5 s, VB-1 5.5 s to build, 1.3 GB peak RSS (both together). Kernel memory test: < 400 MB peak at n = 260 on 1,000 × 3,000 |
| 12 | `make check` green | 2026-12-22, after the surveillance work: ruff, mypy (111 files), pytest **522 passed**, vitest 56, build, secret scan, smoke |
| 13 | Surveillance policy P1–P6 (approved 2026-12-11) | `tests/test_surveillance.py`, 19 tests: parser on the real NSE header, inbox gates, de-duplication and conflicts, export and `verify`, point-in-time panel and staleness, universe exclusion, explicit backtest opt-out, held position exiting. Real files: §6 of the research note |

## 4. Test map

| Topic | Tests (`tests/test_strategies.py` unless noted) |
|---|---|
| Entry | `test_tf1_enters_on_breakout_with_spec_sizing_inputs`, `test_tf1_ranks_strongest_breakout_first`, `test_vb1_enters_after_compression_on_volume_with_floor_and_gap_limit`, `test_vb1_needs_unusual_volume`, `test_vb1_needs_prior_compression` |
| Market and universe filters | `test_universe_rules_each_exclude`, `test_regime_follows_the_equal_weight_index`, `test_regime_needs_enough_index_members`, `test_tf1_no_entry_when_a_shared_rule_fails` (6 cases) |
| Exits and stops | `test_tf1_trailing_stop_matches_the_formula`, `test_tf1_trailing_stop_uses_closes_not_intraday_lows`, `test_tf1_exits_after_five_sessions_out_of_the_universe`, `test_vb1_price_exits_match_their_formulas`, `test_vb1_time_stop_fires_after_t_max_sessions_even_without_a_bar` |
| Gaps | `test_tf1_gap_through_stop_fills_at_the_next_open_not_the_stop`, `test_next_open_skips_missing_bars`, VB-1 gap limit in the entry test |
| Missing data | `test_tf1_missing_bar_during_hold_is_reported_and_the_stop_survives_the_gap`, missing-bar and turnover-gap cases above |
| Corporate actions | `test_tf1_breakout_is_on_adjusted_prices_so_a_split_is_not_a_signal`, `test_tf1_corporate_action_during_hold_does_not_trigger_the_stop`, `test_tf1_unresolved_corporate_action_suspends_price_exits`, `test_vb1_unresolved_corporate_action_suspends_price_exits`, `test_regime_ignores_returns_across_unresolved_corporate_actions`, `test_strategy_panel_loads_raw_and_adjusted_eq_bars` (`test_corporate_actions.py`) |
| Sizing edges | `tests/test_allocation.py`: risk, weight, participation, cash floor, strategy budget, minimum notional, invalid inputs |

## 4a. How the scenarios work (for the reader learning the code)

Each test builds a small synthetic market with fixed seeds (`tests/strategy_fixtures.py`): four stocks, one of them shaped by hand. For example, flat around 100, a breakout to 110 on row 60, then a rise to 130. Windows are shortened through `SharedRules` so a scenario fits in about 100 rows. The production values stay in `SPEC_RULES` and are pinned by a test. Where a rule is a formula (the trailing stop), the test checks every day of the hold against the formula, not just one hand-picked day.

## 5. Decisions made during implementation (need owner review)

All are in ADR-0012 §4 and marked **[M7]** in the spec:

1. The sizing reference price is the signal-day raw close, because the next open is unknown when the order is sized. The fill simulator must reduce the quantity, never increase it.
2. The VB-1 gap filter is expressed as a limit price.
3. Regime index members skip the 260-bar history rule.
4. Price exits are suspended on a missing bar or an unresolved corporate action. This is bounded by the universe exit (TF-1) and the time stop (VB-1).
5. Initial per-strategy budgets are 5 positions and 50 % of equity each. They are neutral, not tuned.

## 6. Known issues and limitations

| # | Issue | Plan |
|---|---|---|
| K1 | `ca_review` from `HistoryReader` marks a symbol's whole queried range: a mild, conservative look-ahead in long backtests | M8: point-in-time review flag |
| K2 | Surveillance: no alert yet when a held stock enters a list; `100` = "not applicable" inferred, not confirmed; Groww behaviour unknown | Alert in M9/M11; confirm against NSE's file description; ask Groww (ADR-0013 "Not done yet") |
| K3 | No historical data beyond the days already ingested, so the strategies cannot be validated | `docs/research/HISTORICAL_DATA_OPTIONS.md`; decision before M8 |
| K4 | A held position whose weight grows above 10 % is not trimmed | M9 risk engine decides |
| K5 | The allocator does not estimate buy-side costs when checking cash | The 20 % cash floor covers it; the exact cost engine is T-34 (M8) |
| K6 | Strategy version history is Git plus hashes; there is no approval registry | M14 (Champion/Challenger) |

## 7. Other deliverables from the 2026-12-11 instruction

- `docs/research/NSE_SURVEILLANCE_LISTS.md`: frameworks, implications, policy P1–P7; **approved and implemented** (ADR-0013).
- `docs/research/HISTORICAL_DATA_OPTIONS.md`: first-pass options and the questions for providers; no purchase requested.
- `docs/architecture/IPO_INTELLIGENCE.md`, module 20 in SYSTEM_ARCHITECTURE, roadmap M16: research-only, human-approved, separate from TF-1 and VB-1.

## 8. Owner data received after the M7 build

- **Corporate actions, one year** (`CF-CA-equities-11-12-2025-to-11-12-2026.csv`, ingested by P1): 2,308 actions for 1,493 symbols. 85 applied automatically (46 splits, 39 bonuses), 0 factor mismatches, 55 held for review (about 40 rights issues, 12 demergers, 3 schemes of arrangement). They affect nothing yet: price history covers 9–10 Dec only. So **a year of corporate actions can be downloaded by hand in one file**, which answers HISTORICAL_DATA_OPTIONS §3.
- **NSE daily reports bundle** for 09 and 10 Dec: the source of the `REG1_IND` surveillance files.
