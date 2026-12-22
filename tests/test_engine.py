"""The daily backtest engine (M8 step 3). Synthetic data only; no performance claims."""

from __future__ import annotations

import dataclasses
from datetime import date
from pathlib import Path
from typing import ClassVar, Literal

import numpy as np
import pytest

from growalgo.backtest.costs import CostSchedule, order_costs
from growalgo.backtest.engine import RUN_KIND, BacktestConfig, run_backtest
from growalgo.backtest.fills import FillStatus
from growalgo.domain.trading import Side
from growalgo.portfolio.allocation import AllocationPolicy, StrategyBudget
from growalgo.strategies.base import (
    EntryCandidate,
    ExitCheck,
    ExitReason,
    OpenPosition,
    Strategy,
    StrategyConfig,
)
from growalgo.strategies.common import SharedRules
from growalgo.strategies.market import MarketData
from growalgo.strategies.tf1 import TF1, TF1Config, TF1Params
from growalgo.strategies.vb1 import VB1, VB1Config
from strategy_fixtures import build, drop_bar, trend, with_cells

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


# --- a scripted strategy: buys AAA at the close of BUY_AT, exits at the close of EXIT_AT --

BUY_AT, EXIT_AT = 3, 6


class StubConfig(StrategyConfig):
    strategy_id: Literal["stub"] = "stub"


class Stub(Strategy):
    strategy_id: ClassVar[str] = "stub"
    slippage_bps_per_side: ClassVar[float] = 10.0

    def entries(self, t: int) -> list[EntryCandidate]:
        if t != BUY_AT:
            return []
        j = self.md.symbol_index("AAA")
        return [
            EntryCandidate(
                self.identity,
                "AAA",
                self.md.dates[t],
                1.0,
                0.05,
                float(self.md.close[t, j]),
                float(self.md.volume[t, j]),
            )
        ]

    def check_exit(self, position: OpenPosition, t: int) -> ExitCheck:
        if t >= EXIT_AT:
            return self._exit(position.symbol, t, [ExitReason.TIME_STOP])
        return ExitCheck()


def stub_policy() -> AllocationPolicy:
    return AllocationPolicy(priority=("stub",), budgets={"stub": StrategyBudget(10, 1.0)})


def flat(n: int = 12, factor: np.ndarray | None = None) -> MarketData:
    md = build(np.full((n, 2), 100.0), ["AAA", "BBB"], factor=factor)
    fields = {k: getattr(md, k) for k in md.__dataclass_fields__}
    fields["volume"] = np.full((n, 2), 1e6)
    return MarketData(**fields)


def run_stub(md: MarketData, schedule: CostSchedule, **kw: object):  # type: ignore[no-untyped-def]
    stub = Stub(StubConfig(version="1.0.0"), md)
    return run_backtest(md, [stub], schedule, BacktestConfig(1_000_000.0, stub_policy(), **kw))  # type: ignore[arg-type]


def test_known_answer_round_trip(schedule: CostSchedule) -> None:
    md = with_cells(flat(), open=((EXIT_AT + 1, 0), 110.0))
    r = run_stub(md, schedule)
    assert r.run_kind == RUN_KIND and r.simulated
    [trade] = r.trades
    # Sized at the close of day 3: min(risk 1,000, weight 1,000) = 1,000 shares at Rs 100.
    # Filled at the day-4 open at 100.10 (10 bps); the 10 % cap on the fill price trims
    # it to floor(100,000 / 100.10) = 999 shares.
    assert trade.entry_date == md.dates[BUY_AT + 1] and trade.exit_date == md.dates[EXIT_AT + 1]
    assert trade.entry_value == pytest.approx(999 * 100.10)
    assert trade.exit_value == pytest.approx(999 * 110.0 * 0.999)
    c_buy = order_costs(schedule, Side.BUY, 999 * 100.10, date(2020, 1, 5)).total
    c_sell = order_costs(schedule, Side.SELL, 999 * 109.89, date(2020, 1, 8)).total
    assert trade.costs == pytest.approx(c_buy + c_sell)
    assert r.equity[-1] == pytest.approx(1_000_000.0 + trade.net_pnl)
    assert r.equity[0] == 1_000_000.0 and r.open_positions == {}
    assert [d.decision.value for d in r.decisions] == ["ACCEPTED"]


def test_exit_carries_over_a_missing_bar_and_entry_is_cancelled_without_one(
    schedule: CostSchedule,
) -> None:
    md = drop_bar(flat(), EXIT_AT + 1, 0)
    r = run_stub(md, schedule)
    [trade] = r.trades
    assert trade.exit_date == md.dates[EXIT_AT + 2]
    assert [f.status for f in r.fills if f.order.side is Side.SELL] == [
        FillStatus.NO_BAR,
        FillStatus.FILLED,
    ]
    gone = drop_bar(flat(), BUY_AT + 1, 0)
    r2 = run_stub(gone, schedule)
    assert r2.trades == [] and [f.status for f in r2.cancelled_entries] == [FillStatus.NO_BAR]
    assert r2.equity[-1] == 1_000_000.0  # nothing bought, nothing paid


def test_split_during_the_hold_is_not_a_loss(schedule: CostSchedule) -> None:
    """1:5 split at row 5 (held from row 4): raw 500 -> 100; shares x5; flat value."""
    f = np.ones((12, 2))
    f[:5, 0] = 0.2
    r = run_stub(flat(factor=f), schedule)
    [trade] = r.trades
    assert trade.gross_pnl == pytest.approx(-trade.entry_value * 0.002, rel=0.01)  # slippage only
    assert np.all(np.abs(np.diff(r.equity[: EXIT_AT + 1])) < 300)  # no 80 % drop on the ex-date


def test_open_positions_at_the_end_are_reported(schedule: CostSchedule) -> None:
    r = run_stub(flat(), schedule, last_row=EXIT_AT)
    assert r.trades == [] and r.open_positions == {"AAA": pytest.approx(999.0)}


def test_configuration_is_validated(schedule: CostSchedule) -> None:
    md = flat()
    stub = Stub(StubConfig(version="1.0.0"), md)
    with pytest.raises(ValueError, match="initial_cash"):
        BacktestConfig(0.0, stub_policy())
    other = AllocationPolicy(priority=("tf1",), budgets={"tf1": StrategyBudget(5, 0.5)})
    with pytest.raises(ValueError, match="exactly the strategies"):
        run_backtest(md, [stub], schedule, BacktestConfig(1e6, other))
    with pytest.raises(ValueError, match="different panel"):
        run_backtest(flat(), [stub], schedule, BacktestConfig(1e6, stub_policy()))
    with pytest.raises(ValueError, match="inside the panel"):
        run_backtest(md, [stub], schedule, BacktestConfig(1e6, stub_policy(), last_row=99))


def test_unverified_costs_and_known_biases_are_reported(schedule: CostSchedule) -> None:
    md = dataclasses.replace(flat(), surveillance=None)
    r = run_stub(md, schedule)
    assert "2000-01-01:brokerage" in r.unverified_costs
    assert any("surveillance" in b for b in r.known_biases)
    assert any("dividends" in b for b in r.known_biases)


# --- TF-1 and VB-1 together on a random market: invariants, not results ---------------

RULES = SharedRules(
    min_history_bars=150,
    turnover_window=5,
    min_median_turnover_inr=1e7,
    ca_review_lookback=150,
    regime_sma=20,
    min_index_members=1,
    atr_window=20,
)
N_SYM, N_DAYS = 30, 320


def random_market(seed: int = 3) -> MarketData:
    cols = [trend(N_DAYS, 100.0, 0.0008, 0.02, seed=seed + i) for i in range(N_SYM)]
    return build(np.column_stack(cols), [f"S{i:02d}" for i in range(N_SYM)], seed=seed)


def both(md: MarketData, schedule: CostSchedule):  # type: ignore[no-untyped-def]
    tf = TF1(TF1Config(version="1.0.0", params=TF1Params(n_breakout=20)), md, RULES)
    vb = VB1(VB1Config(version="1.0.0"), md, RULES)
    policy = AllocationPolicy(
        priority=("tf1", "vb1"),
        budgets={"tf1": StrategyBudget(5, 0.5), "vb1": StrategyBudget(5, 0.5)},
    )
    return run_backtest(md, [tf, vb], schedule, BacktestConfig(2_000_000.0, policy))


def test_combined_run_respects_shared_limits(schedule: CostSchedule) -> None:
    md = random_market()
    r = both(md, schedule)
    assert len(r.trades) > 5  # the scenario exercises the engine
    assert np.all(r.cash >= 0)
    # One owner per stock: no symbol is bought again while it is held.
    for t in r.trades:
        overlapping = [
            x
            for x in r.trades
            if x is not t
            and x.symbol == t.symbol
            and x.entry_date < t.exit_date
            and x.exit_date > t.entry_date
        ]
        assert overlapping == []
    # The 10 % cap at the fill price, against equity at the previous close.
    eq = dict(zip(r.dates.tolist(), r.equity.tolist(), strict=True))
    days = r.dates.tolist()
    for f in r.fills:
        if f.order.side is Side.BUY and f.quantity:
            prev = eq[days[days.index(f.session) - 1]]
            assert f.quantity * f.price <= 0.10 * prev + 1e-6


def test_equity_reconciles_with_cash_trades_and_holdings(schedule: CostSchedule) -> None:
    md = random_market()
    r = both(md, schedule)
    if r.open_positions:
        closed_cash = r.cash[-1] + sum(  # value of what is still held at the last close
            shares * md.close[-1, md.symbol_index(sym)] for sym, shares in r.open_positions.items()
        )
        assert r.equity[-1] == pytest.approx(closed_cash)
    else:
        assert r.equity[-1] == pytest.approx(2_000_000.0 + sum(t.net_pnl for t in r.trades))
    assert r.costs_paid >= sum(t.costs for t in r.trades) - 1e-6


def test_runs_are_deterministic(schedule: CostSchedule) -> None:
    a, b = both(random_market(), schedule), both(random_market(), schedule)
    assert np.array_equal(a.equity, b.equity) and a.trades == b.trades


@pytest.mark.parametrize("t", [200, 260])
def test_engine_decisions_do_not_depend_on_the_future(schedule: CostSchedule, t: int) -> None:
    md = random_market()
    rng = np.random.default_rng(9)
    fields = {k: getattr(md, k).copy() for k in md.__dataclass_fields__}
    for name in ("open", "high", "low", "close", "adj_open", "adj_high", "adj_low", "adj_close"):
        fields[name][t + 1 :] *= rng.uniform(0.5, 2.0, fields[name][t + 1 :].shape)
    for name in ("volume", "adj_volume", "turnover"):
        fields[name][t + 1 :] *= rng.uniform(0.0, 5.0, fields[name][t + 1 :].shape)
    a, b = both(md, schedule), both(MarketData(**fields), schedule)
    assert np.array_equal(a.equity[: t + 1], b.equity[: t + 1])
    upto = md.dates[t]
    assert [d for d in a.decisions if d.candidate.signal_date <= upto] == [
        d for d in b.decisions if d.candidate.signal_date <= upto
    ]
