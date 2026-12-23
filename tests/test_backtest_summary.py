"""Run summaries, attribution and benchmarks (M8 step 4). Synthetic data only."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from growalgo.backtest.benchmarks import (
    buy_and_hold,
    random_runs,
    randomised,
    share_beaten,
)
from growalgo.backtest.costs import CostSchedule, order_costs
from growalgo.backtest.engine import BacktestConfig
from growalgo.backtest.summary import summarize
from growalgo.domain.trading import Side
from growalgo.portfolio.allocation import AllocationPolicy, StrategyBudget
from growalgo.strategies.base import Strategy
from growalgo.strategies.common import SharedRules
from growalgo.strategies.market import MarketData
from growalgo.strategies.tf1 import TF1, TF1Config, TF1Params
from growalgo.strategies.vb1 import VB1, VB1Config
from strategy_fixtures import build, with_cells
from test_engine import ROOT, RULES, both, flat, random_market, run_stub


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


def test_attribution_sums_to_equity_every_day(schedule: CostSchedule) -> None:
    r = both(random_market(), schedule)
    total = sum(r.strategy_pnl.values())
    assert np.allclose(total, r.equity - r.initial_cash, atol=1e-6)
    assert np.allclose(sum(r.strategy_costs.values()), r.costs_cum, atol=1e-6)
    s = summarize(r, ruin_paths=200)
    assert s.simulated and s.run_kind == "BACKTEST"
    assert sum(x.net_pnl for x in s.strategies.values()) == pytest.approx(
        r.equity[-1] - r.initial_cash
    )
    assert set(s.correlations) == {"tf1|vb1"}
    for x in s.strategies.values():
        assert x.gross_pnl == pytest.approx(x.net_pnl + x.costs)
        assert sum(x.decisions.values()) >= x.trades_net.count


def test_gross_is_net_with_costs_added_back(schedule: CostSchedule) -> None:
    md = with_cells(flat(), open=((7, 0), 110.0))
    r = run_stub(md, schedule)
    s = summarize(r, ruin_paths=100)
    [t] = r.trades
    assert s.gross.total_return - s.net.total_return == pytest.approx(t.costs / 1e6)
    assert s.trades_gross.total - s.trades_net.total == pytest.approx(t.costs)
    assert s.cost_share_of_gross_pnl == pytest.approx(t.costs / t.gross_pnl)
    assert s.trades_net.count == 1 and s.open_positions == 0
    # one trade held from the open of row 4 to the open of row 7: in the market
    # at the closes of rows 4, 5 and 6 out of 12
    assert s.exposure_time == pytest.approx(3 / 12)
    assert s.turnover == pytest.approx(
        252 / 11 * (t.entry_value / 1e6 + t.exit_value / float(r.equity[6]))
    )
    assert sum(s.strategies["stub"].binding.values()) == 1  # one accepted entry


def test_short_run_has_no_ruin_estimate(schedule: CostSchedule) -> None:
    assert summarize(run_stub(flat(), schedule)).ruin is None


# --- equal-weight buy-and-hold -------------------------------------------------------

BH_RULES = SharedRules(
    min_history_bars=1,
    turnover_window=1,
    min_median_turnover_inr=1e7,
    ca_review_lookback=1,
    regime_sma=1,
    min_index_members=1,
)


def test_buy_and_hold_known_answer(schedule: CostSchedule) -> None:
    adj = np.column_stack([[100.0, 100.0, 200.0, 200.0], [100.0] * 4])
    md = build(adj, ["AAA", "BBB"])
    b = buy_and_hold(md, schedule, 1_000_000.0, BH_RULES)
    c = order_costs(schedule, Side.BUY, 500_000.0, date(2020, 1, 2)).total
    units_a = units_b = (500_000.0 - c) / 100.0  # bought at the row-1 open = 100
    final = units_a * 200 + units_b * 100
    sell = sum(
        order_costs(schedule, Side.SELL, v, date(2020, 1, 4)).total
        for v in (units_a * 200, units_b * 100)
    )
    assert b.members == 2 and b.simulated
    assert b.equity[0] == 1_000_000.0
    assert b.equity[-1] == pytest.approx(final - sell)
    assert b.costs == pytest.approx(2 * c + sell)
    assert b.gross_equity[-1] == pytest.approx(final + 2 * c)


def test_buy_and_hold_holds_a_stopped_stock_at_its_last_value(schedule: CostSchedule) -> None:
    adj = np.column_stack([[100.0, 100.0, 120.0, np.nan], [100.0] * 4])
    b = buy_and_hold(build(adj, ["AAA", "BBB"]), schedule, 1_000_000.0, BH_RULES)
    assert b.equity[-2] < b.gross_equity[-2]
    assert b.gross_equity[-1] == pytest.approx(b.gross_equity[-2])  # AAA marked at 120


# --- random entries, same exits ------------------------------------------------------


def strategies(md: MarketData) -> list[Strategy]:
    return [
        TF1(TF1Config(version="1.0.0", params=TF1Params(n_breakout=20)), md, RULES),
        VB1(VB1Config(version="1.0.0"), md, RULES),
    ]


def test_random_entries_keep_days_count_and_stops(schedule: CostSchedule) -> None:
    md = random_market()
    for base in strategies(md):
        rnd = randomised(base, seed=1)
        assert rnd.strategy_id == base.strategy_id
        assert rnd.identity.config_hash.startswith("random-1-")
        for t in range(150, len(md.dates)):
            real, fake = base.entries(t), rnd.entries(t)
            assert len(fake) == len(real)
            assert sorted(c.stop_pct for c in fake) == sorted(c.stop_pct for c in real)
            assert all(rnd.universe[t, md.symbol_index(c.symbol)] for c in fake)
        assert rnd.entries(200) == randomised(base, seed=1).entries(200)  # deterministic


def test_random_runs_are_labelled_and_seeded(schedule: CostSchedule) -> None:
    md = random_market()
    policy = AllocationPolicy(
        priority=("tf1", "vb1"),
        budgets={"tf1": StrategyBudget(5, 0.5), "vb1": StrategyBudget(5, 0.5)},
    )
    cfg = BacktestConfig(2_000_000.0, policy)
    runs = random_runs(md, strategies(md), schedule, cfg, seeds=[1, 2, 1])
    assert runs[0].trades == runs[2].trades
    assert any(t.identity.config_hash.startswith("random-") for t in runs[0].trades)
    assert all(t.exit_reasons for r in runs for t in r.trades)  # exits came from the base
    assert len(runs[0].trades) > 0


def test_share_beaten() -> None:
    assert share_beaten(5.0, [1.0, 2.0, 5.0, 9.0]) == pytest.approx(2.5 / 4)
    with pytest.raises(ValueError):
        share_beaten(1.0, [])
