# M9 — Independent Risk Engine: Plan for Approval

> **As built:** steps 1–6 done; see [M9_STATUS.md](M9_STATUS.md) for evidence and two findings for the owner (limit-price sizing, soft limit under the minimum order).
>
> **Status:** **Approved by the owner (2026-12-23)**, decisions D1–D8 as recommended (§7): daily loss 2 % with automatic clearing at the next session; drawdown soft 8 % (sizes halved), hard 15 % (halt until owner review); exits allowed in a halt except on a reconciliation mismatch.
> **Scope reminder:** no live trading, no data purchase, no capital amount. Every limit is a fraction of equity, configurable, and audited.

## 1. Objective

Build the deterministic gateway that every order must pass, in backtest, paper and (later) live alike:

- check each order intent against fixed, configured limits and return **approve or reject, with evidence** (`RuleEvaluation` per rule, already in the shared contracts);
- issue an **approval bound to that exact intent**, persisted, single-use and short-lived. Execution (M10 paper, M12 live) refuses anything else (T-39, C-09);
- hold the **lockout state** (`UNLOCKED`, `REDUCE_ONLY`, `HALTED`, already in the Control Center contract) and move it only on defined triggers: risk breaches, operator commands, data or broker health (kill switch, T-41);
- be **independent**: it imports no strategy code (`test_architecture.py` already enforces this), takes no input from any AI component, and its limits cannot be changed at run time.

## 2. Where it sits

```
strategies → allocator (sizes, proposes) → RISK GATEWAY (approves or rejects) → execution (paper | live)
                                              ▲            │
     operator commands (control.db) ──────────┤            └─► trading.db: decisions, approvals, lockout events
     data health (P1), broker and reconciliation health (M12) ┘
```

- **Library, not a process.** `growalgo.risk` is pure, layer-2 code. P2 (built in M10) calls it; the backtest engine calls it too (D5). Persistence goes through an interface (`storage/trading_db.py` implements it), the same pattern as the trial registry.
- **The allocator and the risk gateway overlap on purpose.** The allocator sizes positions inside the limits; risk checks the result independently. If they disagree, that is a bug or stale state, so the order is rejected with the reason, never silently resized (D4).
- **Approvals are issued at submission time, not at signal time.** Signals come at the close; orders go at the next open, about 17 hours later. Risk re-checks with the morning's state (lockout, data freshness, positions), then issues an approval that expires in seconds.

## 3. Controls

G09 lists 15 controls written for intraday, margin and F&O trading. This system trades **NSE cash delivery (CNC), long only, daily bars** (owner decisions: free Groww tier, horizon ≥ 15 minutes, paper first). The table maps each control.

| G09 # | Control | M9 rule (all limits configurable) | Notes |
|---|---|---|---|
| 1 | Capital allocation | Cash after the order ≥ 20 % of equity | Same floor as the allocator, checked independently |
| 2 | Position exposure | Order notional ≤ 10 % of equity; risk per trade ≤ 0.5 % | **Sector cap (25 %) deferred**: no point-in-time sector data yet (D6) |
| 3 | Daily loss | Loss since the previous close ≥ 2 % of equity → `REDUCE_ONLY` for the next session (D2) | Measured at the close with daily data; intraday MTM needs live quotes we do not have |
| 4 | Drawdown | From peak equity: soft limit halves the sizing limits; hard limit → `HALTED` for entries until the owner resumes with a written reason (D2) | Peak and equity from the portfolio record, never from a strategy |
| 5 | Stop-loss handling | Every entry intent must name its exit rule and stop distance | Groww's API lists GTT and OCO smart orders (research-backed, CONSOLIDATED_RESEARCH A10); how they behave for CNC is open Groww question 13, so they **require broker confirmation**. Until then exits run on daily closes (M7). Execution side in M12 |
| 6 | Open positions | ≤ 10 in total, ≤ the strategy budget per strategy | Counted from positions plus pending entries |
| 7 | Order frequency | ≤ 10 new entry intents per strategy per day, ≤ 20 in total | Request-rate token bucket belongs to execution (M12, T-45) |
| 8 | Duplicate orders | Deterministic intent ID from strategy, version, symbol, side and signal date; UNIQUE in `trading.db`; one live intent per symbol | Broker-side duplicate check (GA007) is a second layer |
| 9 | Stale data | Entries need the signal date to be the latest completed session and the P1 data status `current` | Tick-age rules do not apply to daily bars |
| 10 | Broker connectivity | Broker health `DEGRADED` or `UNKNOWN` → `REDUCE_ONLY` | Health is an input; produced by execution (M10 paper: always healthy, recorded as such) |
| 11 | Partial fills | — | Execution (M12) |
| 12 | Unexpected positions | Reconciliation `MISMATCH` → `HALTED`, exits included (D3) | Reconciliation itself is M12 |
| 13 | Kill switch | Three triggers: automatic breach, operator command (`LOCKOUT_NEW_ENTRIES` from `control.db`), dead-man (stale risk state or unwritable `trading.db` → refuse everything) | Cancelling working orders within 2 s is execution's half (M10/M12) |
| 14 | Reconciliation | — | M12 |
| 15 | Credentials | — | Already in `security/` (M2) |

**Added from CLAUDE.md §5C and §11:**

| Rule | Check |
|---|---|
| Instrument | NSE, CASH segment, CNC product, EQ series, not on a surveillance list, not under corporate-action review. Anything else is refused, which also rules out MIS, F&O and short selling |
| Market hours | The order's session is a trading day in the NSE calendar (`domain/calendar.py`); submission inside the order window |
| Price sanity | Limit within ±10 % of the reference close; quantity > 0; notional ≤ the position cap (fat-finger guard) |
| Mode | The approval carries the mode (PAPER or LIVE). Execution in one mode refuses an approval for the other. LIVE approvals additionally need the live-readiness checks (ADR-0003), which stay failing in M9 |
| Strategy state | The strategy and version are enabled in configuration; a disabled one gets nothing |

## 4. Lockout state

Current state = the most restrictive active cause. Causes are append-only events in `trading.db`, so the state survives restarts and can be replayed.

| State | New entries | Exits | Entered by | Cleared by |
|---|---|---|---|---|
| `UNLOCKED` | yes | yes | — | — |
| `REDUCE_ONLY` | no | yes | daily loss, operator lockout, stale data, broker degraded | daily loss: automatically at the next session (D2); others: when the cause clears, or operator `RESUME` for the operator's own lockout |
| `HALTED` | no | **only if D3 allows** | hard drawdown, reconciliation mismatch, dead-man | operator `RESUME` with a reason, after the cause has cleared; never automatically |

- `RESUME` lifts only operator lockouts and acknowledged halts. It can never clear an active automatic cause (the Control Center contract already says so).
- On start-up, until the state has been read and verified, the gateway refuses everything (fail closed).

## 5. Approvals (C-09)

- `RiskApproval`: approval ID, SHA-256 of the canonical intent (strategy identity, symbol, side, quantity, limit, session, mode), the risk config hash, issued at, expires at, rule evaluations.
- Written to `trading.db` **before** it is returned. Execution must find it, match the hash, check the expiry and the mode, and record its consumption (single use, UNIQUE). Missing, mismatched, expired, reused or wrong-mode approvals are refused (T-39 tests).
- TTL **60 seconds** (D4). G09's 2 seconds suits intraday HFT-style flows; ours are a handful of orders at the open.
- No HMAC: risk and execution run in the same process (C-09); persistence and binding are what protect. Revisit if they ever separate.

## 6. Configuration and audit

- `config/risk_limits.json`: every limit, with its source (G09 row or owner decision) and a version hash recorded with every decision.
- Loaded once at start-up. There is **no API, command or AI path that changes a limit**. A change means editing the file, restarting, and an audit event recording the old and new hash. P3 shows limits read-only.
- Looser limits in LIVE than in PAPER are refused at load time.

## 7. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| **D1** | Scope: daily NSE cash delivery, long only. Intraday, margin, F&O and short controls (G09 #1 margin form, #11, the MIS parts of #3 and #13) are out of scope; such orders are refused at the instrument check | **Yes** |
| **D2** | Loss limits. Daily loss: 1.5 % or 2 % of equity (G09 range), and whether `REDUCE_ONLY` clears automatically at the next session or needs `RESUME`. Drawdown: soft and hard levels (G09: soft 8 %, hard 12–15 %) | **Daily 2 %, automatic clear next session. Drawdown soft 8 % (sizes halved), hard 15 % (halt, owner review).** Trend-following drawdowns of 12 % may be routine, so a 12 % halt could fire often; that is a judgement, not evidence. The M8 engine will report how often each level would have fired, **as information, not to tune the levels** |
| **D3** | Exits during `HALTED` | **Allowed, except when the halt is a reconciliation mismatch** (the true position is unknown, so selling could go short or double-sell). Blocking all exits would leave positions without protection, because broker-side stops are not available yet |
| **D4** | Approvals: bound to the intent hash, single use, 60 s TTL, issued at submission time; risk rejects and never resizes | **Yes** |
| **D5** | Run the same gateway inside the backtest engine, so daily-loss and drawdown rules shape backtest results the way they would shape paper and live | **Yes.** Live-only inputs (broker, reconciliation) are fed as "healthy" in a backtest and listed in the report as an assumption |
| **D6** | Sector concentration cap | **Defer**: needs point-in-time sector classification (a data question). Recorded as a known gap |
| **D7** | Order-count and price-sanity limits (10 entries per strategy per day, 20 total, limit within ±10 % of the reference close) | **Yes**; values are conservative guards, not trading parameters |
| **D8** | `trading.db` schema now (risk decisions, approvals, consumptions, lockout events, all append-only), owned by P2 | **Yes**; the order tables follow in M10 |

## 8. Failure modes this design guards against

| Failure | Guard |
|---|---|
| A strategy, the allocator or an AI suggestion bypasses risk | Execution accepts only a persisted approval bound to the intent; risk imports no strategy code; no AI input |
| An approval reused or applied to a changed order | Intent hash plus single-use consumption |
| A stale approval used hours later | 60 s expiry; approvals issued at submission |
| The engine restarts and forgets a halt | Lockout causes are persisted events; start-up refuses until state is read |
| An operator "resume" overrides a live breach | `RESUME` cannot clear an active automatic cause |
| Limits loosened quietly | File only, restart, audit event with both hashes; LIVE may not be looser than PAPER |
| Missing or inconsistent inputs | Any missing field rejects (fail closed), with the reason |
| Paper and live approvals mixed | Mode is part of the hash and checked by execution |

## 9. Acceptance criteria

1. Every rule in §3: a test at, just below and just above its limit (T-40).
2. Missing, mismatched, expired, reused and wrong-mode approvals are refused (T-39).
3. Lockout transitions, including restart recovery and `RESUME` not clearing an active cause.
4. Kill switch: each of the three triggers blocks new entries (T-41, engine half).
5. Fail closed: removing any input field gives a rejection that names it.
6. Determinism: the same inputs give the same decision and the same evidence.
7. Risk never increases a quantity (property test).
8. Independence: no import of strategies, network, credentials or AI modules (architecture test).
9. Backtest integration: a scenario where the drawdown rule halves sizes and the hard limit stops entries, reproduced by hand.
10. `make check` green.

## 10. Order of work

1. Types, config file and loader (with the LIVE-not-looser check).
2. Rule evaluations and the decision function.
3. Lockout state machine and its event log.
4. Approvals and `trading.db` (schema, append-only triggers, consumption).
5. Backtest integration (D5) and the risk section of the gate report.
6. Status document, matrix rows T-39 to T-41.

Each step is tested and committed separately.

## Sources

- G09 (risk specification) §1–2; G08 Engine 7; consolidated research C-09; CLAUDE.md §5C, §8, §11.
- Contracts already in the repo: `RuleEvaluation`, `RISK_APPROVED`, `RISK_REJECTED`, `LOCKOUT_ENTERED`, `LOCKOUT_CLEARED` (`observability/events.py`); lockout states and operator commands (`controlcenter/schemas.py`, SYSTEM_ARCHITECTURE §6).
- Broker-side stop orders: GTT/OCO listed in the API (CONSOLIDATED_RESEARCH A10, research-backed); CNC mechanics **REQUIRE BROKER CONFIRMATION** (G14 question 13).
