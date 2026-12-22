"""Metrics for one backtest run, always gross and net (M8_PLAN §3.3).

**Gross** here means the same trades with every explicit cost added back:
``gross equity_t = net equity_t + costs paid up to t``. It is not a re-run at
zero cost, which would size positions differently; it answers "what did the
costs take from these trades". Slippage is inside the fill prices in both.

Attribution: each strategy's net P&L to date is marked at every close. Their sum
equals equity minus starting cash on every day (tested), because nothing else
moves the account in a backtest: no dividends, no interest on cash.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from growalgo.analytics.metrics import (
    ReturnStats,
    RuinEstimate,
    TradeStats,
    correlation,
    exposure,
    return_stats,
    returns,
    ruin_bootstrap,
    trade_stats,
    turnover,
)
from growalgo.backtest.engine import BacktestResult


@dataclass(frozen=True, slots=True)
class StrategySummary:
    strategy_id: str
    net_pnl: float  # realised plus open positions marked at the last close
    costs: float
    gross_pnl: float
    net_return_on_initial: float
    trades_net: TradeStats  # closed trades only
    trades_gross: TradeStats
    decisions: dict[str, int]  # allocator decision -> count
    binding: dict[str, int]  # which cap set the size of accepted entries


@dataclass(frozen=True, slots=True)
class RunSummary:
    run_kind: str
    simulated: bool
    initial_cash: float
    first_date: str
    last_date: str
    net: ReturnStats
    gross: ReturnStats
    trades_net: TradeStats
    trades_gross: TradeStats
    costs_paid: float
    cost_share_of_gross_pnl: float | None  # None when gross P&L is not positive
    turnover: float
    exposure_time: float
    exposure_avg: float
    ruin: RuinEstimate | None  # None if shorter than one bootstrap block or ruin_paths=0
    strategies: dict[str, StrategySummary]
    correlations: dict[str, float | None]  # "a|b" -> correlation of daily P&L
    open_positions: int
    cancelled_entries: int
    unchecked: dict[str, int]
    unverified_costs: dict[str, str]
    known_biases: list[str]


def summarize(
    result: BacktestResult,
    *,
    rf_annual: float = 0.0,
    ruin_paths: int = 10_000,
    ruin_seed: int = 0,
) -> RunSummary:
    net_eq = result.equity
    gross_eq = result.equity + result.costs_cum
    gross_pnl = float(gross_eq[-1] - result.initial_cash)
    exp_time, exp_avg = exposure(result.exposure, net_eq)
    block = 20
    ruin = (
        ruin_bootstrap(returns(net_eq), paths=ruin_paths, block=block, seed=ruin_seed)
        if len(net_eq) > block and ruin_paths > 0
        else None
    )
    per = {sid: _strategy(result, sid) for sid in result.strategy_pnl}
    ids = sorted(result.strategy_pnl)
    corr = {
        f"{a}|{b}": correlation(np.diff(result.strategy_pnl[a]), np.diff(result.strategy_pnl[b]))
        for i, a in enumerate(ids)
        for b in ids[i + 1 :]
    }
    return RunSummary(
        run_kind=result.run_kind,
        simulated=result.simulated,
        initial_cash=result.initial_cash,
        first_date=str(result.dates[0]),
        last_date=str(result.dates[-1]),
        net=return_stats(net_eq, rf_annual=rf_annual),
        gross=return_stats(gross_eq, rf_annual=rf_annual),
        trades_net=trade_stats(np.array([t.net_pnl for t in result.trades])),
        trades_gross=trade_stats(np.array([t.gross_pnl for t in result.trades])),
        costs_paid=result.costs_paid,
        cost_share_of_gross_pnl=result.costs_paid / gross_pnl if gross_pnl > 0 else None,
        turnover=turnover(result.traded, net_eq),
        exposure_time=exp_time,
        exposure_avg=exp_avg,
        ruin=ruin,
        strategies=per,
        correlations=corr,
        open_positions=len(result.open_positions),
        cancelled_entries=len(result.cancelled_entries),
        unchecked={k.value: v for k, v in result.unchecked.items()},
        unverified_costs=result.unverified_costs,
        known_biases=result.known_biases,
    )


def _strategy(result: BacktestResult, sid: str) -> StrategySummary:
    trades = [t for t in result.trades if t.identity.strategy_id == sid]
    mine = [d for d in result.decisions if d.candidate.identity.strategy_id == sid]
    net, costs = float(result.strategy_pnl[sid][-1]), float(result.strategy_costs[sid][-1])
    return StrategySummary(
        strategy_id=sid,
        net_pnl=net,
        costs=costs,
        gross_pnl=net + costs,
        net_return_on_initial=net / result.initial_cash,
        trades_net=trade_stats(np.array([t.net_pnl for t in trades])),
        trades_gross=trade_stats(np.array([t.gross_pnl for t in trades])),
        decisions=dict(Counter(d.decision.value for d in mine)),
        binding=dict(Counter(d.binding.value for d in mine if d.accepted and d.binding)),
    )
