# M6 — Corporate-action adjustment and feature engineering

> **Status:** Done (owner approval 2026-12-11) · **Branch:** `feature/trading-engine` · **Decision record:** ADR-0011 (Accepted) · **Owner decision:** corporate actions from NSE's CSV, downloaded by hand (2026-12-11)

## 1. Objective

Give strategies correct, causal inputs:

- **Adjusted prices**, so splits and bonuses don't appear as −80 % losses.
- **A single library of feature functions** that backtests and the live engine both use, proven unable to look into the future.

## 2. Why adjustment needed its own source (evidence from the owner's files)

- NSE's `PrvsClsgPric` is not adjusted on ex-dates. KAPSTON on 2026-12-10: previous close 691.9, open 138.05.
- The > 20 % flag cannot tell actions from real moves. ENCUBE (+52 %) and MONOMARK (+24 %) look like real moves, and a 1:10 bonus (−9 %) would never be flagged.
- Before M6, KAPSTON and SPAL contributed day returns of about −78 % to the panel built from the real data.

## 3. What was built

| Area | Files | Notes |
|---|---|---|
| Classification | `domain/corporate_actions.py` | NSE purpose text → BONUS, SPLIT, CONSOLIDATION (with price factors), DIVIDEND (amount kept), REVIEW or INFO. Combined purposes are split on `/`, but not on the `/` in `Rs 10/-`. Anything that changes the share count but can't be read exactly becomes REVIEW. `resolve()` de-duplicates EQ/BE rows and applies owner overrides (reason required) |
| Parser | `marketdata/corporate_actions.py` | Detected by header, not file name; quoted cells and BOM handled. Missing columns → quarantined whole. Rows without an ex-date are skipped and counted |
| Ingestion | `marketdata/inbox.py`, `storage/market_db.py` | `corporate_actions` table (append-only; overlapping downloads de-duplicated). Gates: ≥ 1 row, ≤ 5 % unreadable. Archived to `raw/nse/cm/corporate-actions/`. Schema version 2, additive; older databases readable |
| Export | `storage/history.py` | `history/corporate_actions.parquet` (resolved actions). Fingerprint covers the stored rows **and the overrides file**. An invalid overrides file keeps the previous export and is reported |
| Adjusted reads | `HistoryReader.adjusted_bars` | Raw and `adj_*` columns side by side, plus `adj_volume`, `adj_factor` and `ca_review`. `as_of` gives point-in-time factors |
| Checks | `HistoryReader.corporate_action_checks`, `quantpilot-data corporate-actions` | Review queue, factor mismatches (> 25 % gap after adjustment), unexplained price jumps. Exit code 1 if review items or mismatches remain |
| Features | `features/kernels.py`, `specs.py`, `panel.py` | Returns, SMA, EMA, rolling max/min, true range, ATR (Wilder), volatility, volume z-score. Work on 1-D series or dates × symbols matrices. `compute()` is the single entry point; `FeatureSpec` declares each feature's lookback |
| Config / ops | `config/corporate_action_overrides.json`, `docs/operations/DATA_ROUTINE.md` | Weekly download routine and how to resolve REVIEW items |

## 4. Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | Split/bonus adjusted; raw unchanged; returns preserved | `test_bonus_is_back_adjusted_and_returns_are_preserved`: the KAPSTON case rebuilt from synthetic data, adjusted close 138.38 |
| 2 | Nothing guessed | REVIEW bars carry `ca_review`, factor 1.0; resolved only by an override with a reason |
| 3 | Wrong or missing data surfaces | mismatch and unexplained-jump tests |
| 4 | Point in time | `as_of` before the ex-date → no adjustment |
| 5 | No look-ahead in any feature (T-31) | hypothesis future-mutation test, 40 random cases × 9 features |
| 6 | One feature library (T-30) | deterministic, inputs untouched, matrix result equals per-column result |
| 7 | Warm-up honest | NaN exactly up to each `FeatureSpec` lookback; gaps propagate; EMA/ATR re-warm after a gap |
| 8 | Reference values | SMA, std, max, min, log returns equal pandas; EMA, ATR and volume z-score checked by hand |
| 9 | Fast enough for M8 | 3,000 symbols × 2,520 days (10 years): SMA 0.15 s, EMA 0.14 s, ATR 0.22 s, volatility 0.87 s |
| 10 | `make check` green | ruff, mypy (97 files), pytest 420, vitest 55, build, secret scan, smoke |
| 11 | Works on a real NSE file | Owner's `CF-CA-equities-01-12-2026-to-11-12-2026.csv`, ingested by the running P1: 8 actions, 0 unreadable. KAPSTON (Rs 5 → Re 1) and SPAL (Rs 10 → Rs 2) resolved to factor 0.2. Adjusted 2026-12-09 closes are 138.38 and 196.80, against ex-date opens of 138.05 and 197.90. No mismatches. Only MONOMARK and ENCUBE remain unexplained, as real moves |

## 5. Real-data run (copy of the owner's `data/`, 2026-12-11)

- Sync and verify: all checks passed.
- `quantpilot-data corporate-actions` lists 4 unexplained jumps: MONOMARK, ENCUBE, KAPSTON and SPAL. Expected, because no corporate-actions file has been dropped yet.
- Adjusted panel: 2 days × 2,802 EQ symbols.
- **Bug found and fixed:** the owner's `market.db` predates the new table, which appears only when P1 next opens the database for writing. Read-only readers (CLI, `verify`) crashed until that happened. They now treat a missing table as empty, and there is a regression test.

### Follow-up from the real file

Two buy-backs (SUKHJITS, ALLDIGI) were held for review. That was wrong: a buy-back does not change the remaining shares' price series. They are now INFO (ADR-0011 table). `RULES_VERSION` is part of the export fingerprint, so a rules change re-resolves stored actions automatically. Verified on a fresh copy of the owner's data: 0 review items, 0 mismatches.

## 6. Limitations

- **Rights issues are not adjusted automatically.** NSE's text rarely contains enough to compute the theoretical ex-rights price. They go to REVIEW.
- **Demergers need judgement** and are always REVIEW.
- **No dividend adjustment.** This is a price-return series; dividend amounts are stored for total-return work in M8.
- **Survivorship and deep history** still depend on the paid-data decision due before M8.
- **Price-level rules must use raw prices** (ADR-0011 §3). M7's strategy spec must state which columns it uses.

## 7. Owner actions

1. ~~Drop a real corporate-actions CSV~~ Done 2026-12-11.
2. Restart `make run` so P1 loads the buy-back fix and re-resolves the stored actions.
3. Review ADR-0011.

## 8. Next

**M7, first strategy.** It starts with a written specification: hypothesis, the 15 dimensions from G06, at most 3–4 parameters, and which columns are raw and which adjusted. The candidates are Tier 1A daily trend following or volatility breakout (CONSOLIDATED_RESEARCH §5). Choosing between them is the owner's decision.
