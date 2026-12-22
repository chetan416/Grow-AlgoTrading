# M8 — Backtesting and Validation: Plan for Approval

> **Status:** **Approved by the owner (2026-12-22)**, decisions D1–D5 as recommended (§6). D3 (contract-note reconciliation) waits for the owner's charge lines; until then the uncertain rates are marked UNVERIFIED in the rate table.
> **Relates to:** STRATEGY_SPECIFICATIONS §1.4 and rows 14–15; ADR-0012 (allocation); ADR-0013 (surveillance); matrix T-31, T-34 to T-38; owner instruction of 2026-12-11 (evaluate TF-1, VB-1 and both together).

## 1. Objective

Answer, with evidence, three questions for each of TF-1 alone, VB-1 alone, and both under shared limits:

1. After **all** costs and realistic fills, is there positive expectancy on data the strategy never saw?
2. Does it survive the statistical gates: deflated Sharpe ratio (DSR) ≥ 0.95, probability of backtest overfitting (PBO) ≤ 0.25, walk-forward efficiency (WFE) ≥ 0.5, and a 1.5× cost stress?
3. Does running both strategies together improve risk-adjusted results over either alone? That needs their correlation and the combined drawdown, measured rather than assumed.

A strategy that fails is **rejected**, not tuned until it passes. "No strategy passes" is an acceptable and useful outcome (T-37).

## 2. What can be built before the data decision

Everything except the final verdict. The whole engine can be built and proven correct on synthetic data with known answers. Real results wait for several years of history (HISTORICAL_DATA_OPTIONS.md).

| Part | Needs real history? |
|---|---|
| Cost model, fill simulator, engine, metrics, validation statistics, trial registry, reports | No: built and tested on synthetic data |
| The verdict on TF-1 / VB-1 | **Yes** |

## 3. Architecture

```
history (Parquet) ──► MarketData panel ──► Backtest engine (one loop, one day at a time)
                                              │  at close t:  strategies.check_exit / entries   (M7 code, unchanged)
                                              │               allocate()                         (M7 code, unchanged)
                                              │  at open t+1: FillSimulator ──► CostModel
                                              │               SimPortfolio (cash, positions, P&L, gross and net)
                                              ▼
                                         Trade log + daily equity ──► Metrics ──► Validation ──► Gate report
                                                                                     │
                                                                          Trial registry (every run counted)
```

- **One engine, event-driven by day.** It calls the same strategy and allocator code that paper trading (M10) will use, so there is no separate "research version" of the rules to drift. 2,520 days × a few thousand stocks is small for a daily loop; features are already vectorised (measured in M7: about 10 s and 1.3 GB for both strategies).
- **Packages:** `growalgo.backtest` (engine, fills, simulated portfolio), `growalgo.analytics` (metrics), `growalgo.validation` (splits, DSR, PBO, WFE). All Layer 2: no broker, no network (architecture tests already enforce this).
- **Everything simulated is labelled simulated.** Trade and equity records carry `mode = BACKTEST`, the strategy identity and config hash, the dataset fingerprint (history manifest), the cost-table version and the code commit.

### 3.1 Cost model (T-34)

Each leg is costed separately, with rates in a dated table (`config/costs/nse_cash_<effective-date>.json`), so a backtest over 2018–2026 applies the rates in force on each trade date.

| Leg | Current understanding | Status |
|---|---|---|
| Brokerage (Groww, delivery) | ₹20 or 0.1 % per executed order, whichever is lower; ₹5 minimum (Groww pricing page) | Third-party sources disagree: **confirm from one of the owner's contract notes** |
| STT, delivery | 0.1 % on buy and on sell | Groww help centre; re-verify against the Finance Act |
| NSE transaction charge | ₹307 per crore per side (incl. IPFT), from 1 Mar 2026 | VERIFIED: NSE circular, Feb 2026 |
| SEBI turnover fee | ₹10 per crore | Broker table only; verify |
| Stamp duty | 0.015 % on buy (delivery) | Not verified in this pass |
| GST | 18 % on brokerage, exchange and SEBI charges (and DP) | Groww help centre |
| DP charge | per company per sell day | **Unconfirmed amount**: contract note |

**Test (acceptance):** costs computed for a real contract note match it to within ₹1 (T-34).

### 3.2 Fill simulator (T-35)

| Rule | Behaviour |
|---|---|
| Fill price | raw open of the next session with a bar |
| Slippage | 10 bps per side for TF-1, 20 bps for VB-1; stress run at 1.5× |
| Exits through a gap | filled at the open, never at the stop level |
| VB-1 limit (gap filter) | not filled if the open is above the limit; recorded as a missed entry |
| Locked open (O = H = L = C at the open's day) | no fill; recorded |
| Quantity at fill | reduced, never increased, so the notional stays within 10 % of equity (ADR-0012 §4) |
| Participation | ≤ 1 % of that day's volume |
| Partial fills | not modelled beyond the participation cap (daily bars give no intraday book) |
| Suspension or delisting while held | position marked at the last price and flagged; the loss of liquidity is reported, not hidden |

### 3.3 Metrics (T-38)

Per run and per strategy, always **gross and net**:

- returns: CAGR, annual volatility;
- risk-adjusted: Sharpe, Sortino, Calmar;
- drawdown: maximum, duration;
- trades: count, expectancy, profit factor, win rate, payoff ratio, average win and loss;
- activity: turnover, costs as a share of gross profit, exposure;
- risk of ruin: bootstrap estimate.

For the combined run, add:

- each strategy's attribution;
- the correlation of their daily returns;
- overlap counts from the allocator (`OVERLAP_LOWER_PRIORITY`, `SYMBOL_ALREADY_HELD`);
- how often each budget was the binding cap.

**Benchmarks on the same dates:**

- equal-weight universe buy-and-hold;
- **random entries with the same exits and costs**. This separates the signal's contribution from the market's.

**As built (step 4).** These choices are made explicit in code and reports; none changes a gate:

- *Gross* means the same trades with explicit costs added back (gross equity = net equity + costs paid so far). It is not a zero-cost re-run, which would size positions differently. Slippage stays inside the fill prices in both.
- The risk-free rate is an explicit argument recorded with every result; the default is 0, a stated convention.
- A ratio with a zero denominator (no losers, no volatility, no drawdown) is reported as undefined, never as infinity.
- Trade statistics cover closed trades only; positions open at the end are counted separately and are included in equity and attribution.
- Risk of ruin: circular block bootstrap of daily portfolio returns (positions overlap, so trade returns are not independent), 10,000 paths, 20-day blocks, seeded. Reported at 12 %, 25 % and 50 % drawdown, both from the start (G10's definition) and from the running peak. The 12 % level is G09's *proposed* hard halt; no threshold is approved until M9.
- Buy-and-hold benchmark: equal rupee weights in the universe of the first session, bought at the next open on adjusted prices, costs on both legs, no slippage. A stock whose bars stop keeps its last value, which flatters the benchmark.
- Random-entry benchmark: on each day a strategy proposes *k* stocks, *k* random universe stocks are proposed instead, with the strategy's stop distances, limit ratios, exits, slippage and the same allocator. Only the choice of stock changes.

### 3.4 Validation protocol (T-36, T-37)

| Step | Rule |
|---|---|
| Split | Chronological: discovery 50 %, walk-forward 30 %, **holdout 20 %** |
| Discovery | All grid points run: TF-1 9, VB-1 12. **Every run is registered**; the DSR uses the true trial count |
| Walk-forward | Parameters chosen on each training window, applied to the next window; WFE = out-of-sample / in-sample performance |
| PBO | Combinatorially symmetric cross-validation over the discovery grid |
| Holdout | Run **once** per strategy version. The registry records the access, and a second access is refused unless the version changes |
| Gates | DSR ≥ 0.95, PBO ≤ 0.25, WFE ≥ 0.5, positive net expectancy on holdout, survives 1.5× costs |
| Known biases reported in every report | no point-in-time surveillance lists (ADR-0013 P6); `ca_review` range flag (M7 K1); data-vendor coverage gaps |

**As built (step 5).**

- DSR: per-period Sharpe, raw kurtosis (C-08). Reproduces the published worked example (Bailey and López de Prado 2014; López de Prado's 2015 Nomura slides): SR0 = 0.1132 and DSR = 0.9004 for N = 100, DSR = 0.9505 for N = 46. N is the registry's count of discovery trials for the strategy across **all versions**. Grid trials are correlated, so this overstates the number of independent trials: conservative.
- PBO: CSCV with 16 blocks and the per-period Sharpe as the performance measure; a tie at the out-of-sample median counts as overfit. **No published numeric PBO example was found to reproduce**; it is tested on constructed cases with known answers (winner always loses → 1, winner always wins → 0, pure noise → about 0.5, one genuine edge → about 0).
- Walk-forward: anchored (expanding) training windows from the start of discovery; the walk-forward segment is cut into equal test windows (3 by default). The best trial on each training window by net Sharpe is run alone on the next test window. WFE = mean annualised out-of-sample return / mean annualised in-sample return; undefined when the in-sample return is not positive (which fails the gate).
- Holdout lock: one claim per evaluation set (`tf1@1.0.0`, `vb1@1.0.0`, `tf1@1.0.0+vb1@1.0.0`), written **before** the run and permanent (triggers). A new version may claim again; its trial count keeps every earlier version.
- The registry lives in `storage/experiments.py` (persistence is an adapter); the backtest code records through the `TrialSink` interface, so the dependency rules hold.

**As built (step 6).** `backtest/gates.py` runs the protocol for one evaluation and renders a Markdown report. The holdout is spent only when the caller passes `spend_holdout=True`, and only after DSR, PBO, WFE and the cost stress pass; holdout parameters are re-selected on discovery plus walk-forward. The cost stress multiplies slippage **and** every explicit charge by 1.5 on the walk-forward test windows. Verdict: FAIL if any gate fails, PASS only if all five pass, otherwise INCOMPLETE. Benchmarks are reported on the last segment run and are not gates.

### 3.5 Trial registry

An append-only SQLite file `data/experiments.db`, written only by the batch process. Each row holds:

- the run's identity: strategy identity, parameters, dataset fingerprint, cost-table version, code commit;
- what was run: split, seed;
- the outcome: metrics and gate results.

It is what makes the DSR honest: you cannot forget a failed run.

## 4. Failure modes this design guards against

| Failure | Guard |
|---|---|
| Look-ahead | Causal kernels and strategies (tested); signals at close, fills at the next open; future-scramble test on the whole engine |
| Survivorship | Data must include delisted stocks (the purchase decision); a delisted holding is flagged, not dropped |
| Overfitting by repetition | Fixed grids; every trial registered; DSR and PBO |
| Peeking at the holdout | One recorded access per version |
| Optimistic fills | Gap fills at the open; limits respected; participation cap; slippage plus stress |
| Wrong costs | Dated per-leg table, reconciled to a real contract note |
| Paper/backtest divergence | Same strategy and allocator code; M10 compares them |
| Memory | Daily loop over pre-computed features; measured budget ≤ 2 GB for 10 years × 3,000 stocks |

## 5. Acceptance criteria (engine; real-data verdict is separate)

1. Known-answer tests: a hand-computed two-trade scenario reproduces cash, positions, gross and net P&L to the paisa.
2. Costs: per-leg tests; a real contract note reproduced within ₹1.
3. Fills: one test per rule in §3.2.
4. Metrics: reference values (G10 §5 examples) reproduced.
5. DSR and PBO: match published reference examples within tolerance.
6. Causality: scrambling data after day *t* leaves every decision up to *t* unchanged.
7. Holdout lock: a second access is refused.
8. Reproducibility: the same inputs and seed give byte-identical trade logs.
9. Within 2 GB and a few minutes on the Mac for 10 years × 3,000 stocks (synthetic).
10. `make check` green.

## 6. Decisions needed from the owner

| # | Decision | Recommendation |
|---|---|---|
| **D1** | One event-driven daily engine, instead of a vectorised screen plus an event engine | **One engine.** Simpler, one source of truth, same code path as paper trading; fast enough at daily frequency |
| **D2** | Trial registry as a SQLite file, not MLflow | **SQLite now.** MLflow adds a server and many dependencies for something a table does. Revisit in M13 (CLAUDE.md §7.8 allows it "if justified") |
| **D3** | Cost rates confirmed from a real Groww contract note | **Owner shares the charge lines** of one delivery buy and one sell (amounts only; no account numbers or personal details) |
| **D4** | Build M8 on synthetic data now, before the data purchase | **Yes.** Then the purchased data feeds a finished, tested engine |
| **D5** | Split 50/30/20 and the gates of §3.4 | As already approved in the strategy specs |

## 7. Order of work

1. Cost model and dated rate table.
2. Fill simulator and simulated portfolio.
3. Engine loop and trade log.
4. Metrics and benchmarks.
5. Validation statistics and trial registry.
6. Gate report.

Each step is tested on synthetic data and committed separately.

## Sources

- [NSE circular: transaction charges from 1 Mar 2026](https://rhnvrm.github.io/stock-market-circulars/circulars/nse/2026/nse-2026-02-27-f0042baf6ef37ea8-revision-in-transaction-charges) (mirror of the NSE circular)
- [Groww pricing](https://groww.in/pricing) · [Groww help: delivery charges](https://groww.in/help/brokerage-and-taxes/charges-for-delivery/what-are-the-different-charges-mentioned-in-the-report)
- Secondary: [Chittorgarh on Groww brokerage](https://www.chittorgarh.com/brokerage_charges/groww/173/); [FYERS charges list (SEBI fee)](https://fyers.in/charges-list.md)
