"""Fill simulation and the simulated portfolio (M8 T-35, M8_PLAN §3.2)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pytest

from growalgo.backtest.costs import CostSchedule, order_costs
from growalgo.backtest.fills import FillRules, FillStatus, SimOrder, fill_order
from growalgo.backtest.portfolio import SimPortfolio
from growalgo.domain.trading import Side
from growalgo.strategies.base import ExitReason, StrategyIdentity
from growalgo.strategies.market import MarketData
from strategy_fixtures import build, drop_bar, with_cells

ROOT = Path(__file__).resolve().parent.parent
TF = StrategyIdentity("tf1", "1.0.0", "a" * 16)
RULES = FillRules()
T = 3  # the session after the signal


def flat(n: int = 10, price: float = 100.0, factor: np.ndarray | None = None) -> MarketData:
    md = build(np.full((n, 2), price), ["AAA", "BBB"], factor=factor)
    vol = np.full((n, 2), 1e6)  # exact volume: participation cap = 10,000 shares
    return _set(md, "volume", vol)


def _set(md: MarketData, name: str, value: np.ndarray) -> MarketData:
    fields = {k: getattr(md, k) for k in md.__dataclass_fields__}
    fields[name] = value
    return MarketData(**fields)


def buy(qty: int = 1000, limit: float | None = None, slip: float = 10.0) -> SimOrder:
    return SimOrder(TF, "AAA", Side.BUY, qty, np.datetime64("2020-01-03"), slip, limit)


def sell(qty: int = 1000, slip: float = 10.0) -> SimOrder:
    return SimOrder(
        TF,
        "AAA",
        Side.SELL,
        qty,
        np.datetime64("2020-01-03"),
        slip,
        None,
        (ExitReason.TRAILING_STOP,),
    )


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


# --- fills ---------------------------------------------------------------------------


def test_buy_and_sell_fill_at_the_open_with_slippage_against_us() -> None:
    md = flat()
    b = fill_order(md, buy(slip=10.0), T, RULES)
    s = fill_order(md, sell(slip=10.0), T, RULES)
    assert (b.status, b.quantity, b.raw_open) == (FillStatus.FILLED, 1000, 100.0)
    assert b.price == pytest.approx(100.10) and s.price == pytest.approx(99.90)
    assert b.simulated and s.simulated


def test_cost_stress_scales_slippage() -> None:
    f = fill_order(flat(), buy(slip=20.0), T, FillRules(cost_stress=1.5))
    assert f.slippage_bps == pytest.approx(30.0) and f.price == pytest.approx(100.30)


def test_gap_through_a_stop_fills_at_the_gap_open() -> None:
    md = with_cells(flat(), open=((T, 0), 80.0), low=((T, 0), 79.0))
    f = fill_order(md, sell(slip=10.0), T, RULES)
    assert f.status is FillStatus.FILLED and f.price == pytest.approx(80.0 * 0.999)


def test_limit_entry_is_skipped_above_the_limit_and_never_pays_more() -> None:
    md = flat()
    assert (
        fill_order(md, buy(limit=99.0, slip=20.0), T, RULES).status is FillStatus.LIMIT_NOT_REACHED
    )
    f = fill_order(md, buy(limit=100.05, slip=20.0), T, RULES)
    assert f.status is FillStatus.FILLED and f.price == pytest.approx(100.05)


def test_locked_open_and_missing_bar_do_not_fill() -> None:
    locked = with_cells(flat(), high=((T, 0), 100.0), low=((T, 0), 100.0))
    assert fill_order(locked, buy(slip=10.0), T, RULES).status is FillStatus.LOCKED
    gone = drop_bar(flat(), T, 0)
    assert fill_order(gone, sell(slip=10.0), T, RULES).status is FillStatus.NO_BAR


def test_participation_caps_quantity_exits_partly_entries_need_the_minimum() -> None:
    md = with_cells(flat(), volume=((T, 0), 20_000.0))  # 1 % = 200 shares
    part = fill_order(md, sell(slip=10.0), T, RULES)
    assert (part.status, part.quantity, part.remaining) == (FillStatus.PARTIAL, 200, 800)
    # 200 x Rs 100 = Rs 20,000 < Rs 50,000 minimum: the entry is cancelled.
    assert fill_order(md, buy(slip=10.0), T, RULES).status is FillStatus.BELOW_MIN_NOTIONAL
    none = with_cells(flat(), volume=((T, 0), 0.0))
    assert fill_order(none, sell(slip=10.0), T, RULES).status is FillStatus.NO_VOLUME


def test_entry_quantity_is_reduced_to_respect_the_weight_cap() -> None:
    f = fill_order(flat(), buy(slip=10.0), T, RULES, max_notional=60_000.0)
    assert f.quantity == 599 and f.quantity * f.price <= 60_000.0  # floor(60,000 / 100.10)


def test_fill_rules_validation() -> None:
    with pytest.raises(ValueError, match="participation"):
        FillRules(max_participation=0.0)
    with pytest.raises(ValueError, match="stress"):
        FillRules(cost_stress=0.5)


# --- portfolio --------------------------------------------------------------------------


def test_round_trip_gross_and_net_pnl_to_the_paisa(schedule: CostSchedule) -> None:
    md = with_cells(flat(), open=((7, 0), 110.0))
    pf = SimPortfolio(1_000_000.0, schedule)
    b = fill_order(md, buy(slip=10.0), T, RULES)
    pf.apply(md, b, T)
    s = fill_order(md, sell(slip=10.0), 7, RULES)
    pf.apply(md, s, 7)
    [trade] = pf.trades
    c_buy = order_costs(schedule, Side.BUY, 100_100.0, date(2020, 1, 4)).total
    c_sell = order_costs(schedule, Side.SELL, 109_890.0, date(2020, 1, 8)).total
    assert trade.entry_value == pytest.approx(100_100.0)  # 1,000 x 100.10
    assert trade.exit_value == pytest.approx(109_890.0)  # 1,000 x 109.89
    assert trade.gross_pnl == pytest.approx(9_790.0)
    assert trade.net_pnl == pytest.approx(9_790.0 - c_buy - c_sell)
    assert pf.cash == pytest.approx(1_000_000.0 + trade.net_pnl)
    assert pf.costs_paid == pytest.approx(c_buy + c_sell)
    assert trade.exit_reasons == (ExitReason.TRAILING_STOP,) and trade.simulated
    assert pf.positions == {}


def test_split_while_held_rescales_shares_and_keeps_value(schedule: CostSchedule) -> None:
    """1:5 split at row 5: raw price 500 -> 100, adj/raw 0.2 -> 1.0, shares x5."""
    f = np.ones((10, 2))
    f[:5, 0] = 0.2
    md = flat(factor=f)
    assert md.close[4, 0] == pytest.approx(500.0) and md.close[5, 0] == pytest.approx(100.0)
    pf = SimPortfolio(1_000_000.0, schedule)
    pf.apply(md, fill_order(md, buy(200, slip=0.0), T, RULES), T)  # 200 x 500 = Rs 1 lakh
    before = pf.equity(md, 4)
    for t in range(4, 7):
        pf.apply_corporate_actions(md, t)
    assert pf.positions["AAA"].shares == pytest.approx(1000.0)
    assert pf.equity(md, 6) == pytest.approx(before)  # no fake loss from the split


def test_partial_exits_close_one_trade_with_two_dp_charges(schedule: CostSchedule) -> None:
    md = flat()
    pf = SimPortfolio(1_000_000.0, schedule)
    pf.apply(md, fill_order(md, buy(slip=0.0), T, RULES), T)
    pf.apply(md, fill_order(md, sell(600, slip=0.0), 5, RULES), 5)
    assert pf.trades == [] and pf.positions["AAA"].shares == 400
    pf.apply(md, fill_order(md, sell(400, slip=0.0), 6, RULES), 6)
    [trade] = pf.trades
    assert trade.exit_value == pytest.approx(100_000.0)
    dp_and_gst = 2 * 20.0 * 1.18
    assert trade.costs > dp_and_gst and trade.gross_pnl == pytest.approx(0.0)


def test_equity_uses_the_last_close_when_a_bar_is_missing(schedule: CostSchedule) -> None:
    md = drop_bar(flat(), 6, 0)
    pf = SimPortfolio(1_000_000.0, schedule)
    pf.apply(md, fill_order(md, buy(slip=0.0), T, RULES), T)
    assert pf.equity(md, 6) == pytest.approx(pf.equity(md, 5))


def test_portfolio_refuses_impossible_bookings(schedule: CostSchedule) -> None:
    with pytest.raises(ValueError, match="starting cash"):
        SimPortfolio(0.0, schedule)
    md = flat()
    pf = SimPortfolio(1_000_000.0, schedule)
    pf.apply(md, fill_order(md, buy(slip=0.0), T, RULES), T)
    with pytest.raises(ValueError, match="one owner per stock"):
        pf.apply(md, fill_order(md, buy(slip=0.0), 4, RULES), 4)
    with pytest.raises(ValueError, match="only 1000"):
        pf.apply(md, fill_order(md, sell(2000, slip=0.0), 5, FillRules(max_participation=1.0)), 5)


def test_dates_before_the_rate_table_are_refused() -> None:
    real, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    md = flat()
    pf = SimPortfolio(1_000_000.0, real)
    with pytest.raises(ValueError, match="no cost rates for 2020"):
        pf.apply(md, fill_order(md, buy(slip=0.0), T, RULES), T)
