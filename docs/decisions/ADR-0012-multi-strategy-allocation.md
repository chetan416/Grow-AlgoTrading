# ADR-0012: Independent Strategies, Shared Portfolio Allocation

- **Status:** Proposed (M7, 2026-12-11); owner review pending
- **Owner decision:** TF-1 and VB-1 both approved for M7 as independent strategies under one portfolio and risk architecture; signals are never combined (2026-12-11)
- **Sources:** STRATEGY_SPECIFICATIONS §1–3; G09 (risk limits); G10 §3.1 (next-open execution); ADR-0004 (layering); ADR-0011 (adjusted data)

## Context

QuantPilot will run more than one strategy. Two questions have to be answered before the backtest (M8) is built, because the answers shape it:

1. How do strategies stay separately identifiable, configurable and measurable?
2. How are portfolio limits applied when two strategies want the same capital, or the same stock, on the same day?

The owner set the constraints:

- Do not combine the signals.
- Apply the 10 % single-stock limit and the other portfolio limits to **both strategies combined**.
- Handle duplicate and overlapping signals with an explicit policy.
- Do not relax any risk control to increase the trade count.
- Do not assume an amount of capital.

## Decision

### 1. Three separate stages

```
MarketData ──► TF-1.entries / check_exit ──┐
           └─► VB-1.entries / check_exit ──┴─► allocate() ──► proposals ──► risk engine (M9) ──► execution
```

| Stage | Module | Knows about | Does not know about |
|---|---|---|---|
| Strategy | `growalgo.strategies.tf1`, `vb1` | its own rules and parameters | other strategies, capital, holdings |
| Allocation | `growalgo.portfolio.allocation` | all candidates, the book, the shared limits | why a strategy fired |
| Risk | `growalgo.risk` (M9) | proposals, portfolio state, loss limits | strategy code (import forbidden by test) |

- A strategy outputs **candidates** (`EntryCandidate`) and **exit signals** (`ExitSignal`). It does not size positions or see cash.
- The allocator outputs **proposals**. It authorises nothing; M9's risk engine has the final say. Exits never pass through the allocator, so an exit can never be blocked by an allocation rule.

### 2. Strategy identity and versions

- Each strategy has its own config file: `config/strategies/tf1.json`, `config/strategies/vb1.json`.
- Each file holds `strategy_id`, a semantic `version` and `params`.
- Parameters are validated against the approved grids. Any other value is refused at load time.
- `config_hash` is a SHA-256 of id + version + params. It is attached to every candidate, exit and allocation decision, so performance records cannot mix strategies or versions.
- Shared rules (universe, regime, ATR window) are **not** in the strategy files. They are fixed conventions in `SharedRules` (`SPEC_RULES`); tests may shorten windows, production code cannot.
- Version history today is Git history of the config files plus the hash on every record. The registry with approval history is M14 (Champion/Challenger).

### 3. Allocation policy (`config/portfolio_allocation.json`)

Applied in this order:

| # | Rule | Reason code when it rejects |
|---|---|---|
| 1 | Invalid candidate (non-finite price, stop or volume) | `INVALID_CANDIDATE` |
| 2 | Strategy not in the policy | `UNKNOWN_STRATEGY` |
| 3 | The same strategy signalled the stock twice | `DUPLICATE_SIGNAL` |
| 4 | Stock is being sold at this open | `PENDING_EXIT` |
| 5 | **One owner per stock:** stock held by any strategy | `SYMBOL_ALREADY_HELD` (detail: owner) |
| 6 | **Overlap:** another strategy was already allocated the stock today | `OVERLAP_LOWER_PRIORITY` (detail: winner) |
| 7 | Global position count (10) | `MAX_POSITIONS` |
| 8 | Per-strategy position count | `STRATEGY_MAX_POSITIONS` |
| 9 | Size below ₹50,000 | `BELOW_MIN_NOTIONAL` (with the binding cap) |

- **Ordering:** candidates are considered in `priority` order (default `tf1`, then `vb1`), then by each strategy's own score. TF-1 comes first because the owner ranked its evidence higher.
- **Overlap:** the priority strategy is tried first. If it cannot take the stock (for example its own budget is full), the next strategy may. Overlap counts are kept for M8's diversification analysis.
- **Size** = `floor(min(caps))`. The binding cap is recorded:

| Cap | Formula |
|---|---|
| `RISK` | `risk_per_trade × equity / (stop_pct × ref_price)` |
| `WEIGHT` | `max_weight × equity / sizing_price` (10 %, both strategies combined) |
| `PARTICIPATION` | `1 % × signal-day volume` |
| `CASH` | `(cash − 20 % × equity − already allocated today) / sizing_price` |
| `STRATEGY_BUDGET` | `(max_exposure × equity − strategy's current exposure) / sizing_price` |

`sizing_price` is the order's limit price when it has one (and it is above the close), else `ref_price`: the most one share can cost, which is what the risk gateway measures. **Owner decision F1, 2026-12-23** ([M9_STATUS §5](../milestones/M9_STATUS.md)). Before it, VB-1 entries sized at the 10 % cap were rejected by risk whenever their limit sat above the close.

- **Initial budgets:** 5 positions and 50 % of equity per strategy. These are neutral, not tuned. M8 measures how binding they are; the owner decides any change.
- **Pending exits** free neither cash nor slots at the same open: the sale has not settled.
- **Capital:** the allocator uses the equity of the `Book` it is given. No amount appears in any config. Paper trading and simulations will set the capital requirement (owner instruction).

Because of rules 5 and 6, no stock ever has two owners. So the 10 % cap applied at entry is the combined cap. Growth above 10 % after entry (a winner appreciating) is a portfolio-level question for M9.

### 4. Timing and prices (clarifications to the spec)

| Topic | Decision | Why |
|---|---|---|
| Sizing reference price | **raw close of the signal day** | The spec said `raw_open(t+1)`, which is unknown when the order quantity must be fixed. M8's fill simulator must **reduce**, never increase, the quantity if the fill-price notional exceeds the 10 % cap |
| VB-1 gap filter | a **limit price**: `raw close × (1 + atr_pct)` | Same effect as "skip if the open gaps > 1 ATR above the close", expressed as an order that can be placed before the open. If unfilled, the miss is recorded |
| Regime index members | universe rules **except** the 260-bar history rule | That rule exists for feature warm-up. Applying it would delay the first signal by about 260 more days |
| Exits on data problems | missing bar or unresolved corporate action → price exits not evaluated that day (`Unchecked`, reported) | A false stop on a distorted price is a needless trade. The bound: TF-1's 5-day universe exit; VB-1's time stop |
| ATR and EMA for exits | carried forward over gaps (causal) | A one-day gap restarts the recursive ATR for 20 days. Without carrying it forward, a gap would disable the stop |
| Exit levels | recomputed from the current panel using `entry_date`, never stored | A corporate action during the hold re-scales the whole adjusted series consistently, so stops stay correct |

## Consequences

- Each strategy can be backtested alone (`priority = ("tf1",)`) or combined, with the same code. That gives M8's three-way comparison (TF-1, VB-1, both).
- Adding a third strategy means one module, one config file and one budget line. The allocator does not change.
- **Cost:** two features panels in memory. Measured on 3,000 symbols × 2,520 days (10 years): about 10 s to build both strategies, 1.3 GB peak RSS. Within the 16 GB budget.
- **Known limitation, assigned to M8:** `ca_review` from `HistoryReader` marks the whole queried range of a symbol, which is a mild look-ahead over long backtests. It is conservative, because it only excludes. M8 needs a point-in-time flag.

## Alternatives rejected

- **Netting both strategies into one position per stock.** It mixes attribution: whose exit rule governs? It would also allow 20 % in one stock.
- **Splitting capital into two fixed sub-accounts.** Simple, but idle capital in one strategy cannot be used by the other, and portfolio limits would have to be enforced twice.
- **Score-based priority across strategies.** The scores are not comparable: TF-1 ranks by breakout distance in ATRs, VB-1 by volume z-score.
