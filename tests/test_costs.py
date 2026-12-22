"""Per-leg cost model (M8 T-34). Hand-computed values; rates from config/costs."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from growalgo.backtest.costs import CostSchedule, order_costs, round_trip_bps
from growalgo.domain.trading import Side

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "config" / "costs" / "nse_cash_delivery.json"
DAY = date(2026, 12, 10)


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    return CostSchedule.load(TABLE)[0]


def test_buy_of_one_lakh_leg_by_leg(schedule: CostSchedule) -> None:
    c = order_costs(schedule, Side.BUY, 100_000.0, DAY)
    assert c.brokerage == 20.0  # min(0.1 % = 100, cap 20)
    assert c.stt == pytest.approx(100.0)
    assert c.exchange == pytest.approx(3.07)  # 307 per crore
    assert c.sebi == pytest.approx(0.10)
    assert c.stamp == pytest.approx(15.0)  # 0.015 % on buys
    assert c.dp == 0.0
    assert c.gst == pytest.approx(0.18 * (20 + 3.07 + 0.10))
    assert c.total == pytest.approx(142.3406)


def test_sell_adds_dp_and_drops_stamp(schedule: CostSchedule) -> None:
    c = order_costs(schedule, Side.SELL, 100_000.0, DAY)
    assert (c.stamp, c.dp) == (0.0, 20.0)
    assert c.gst == pytest.approx(0.18 * (20 + 3.07 + 0.10 + 20))
    assert c.total == pytest.approx(150.9406)
    second = order_costs(schedule, Side.SELL, 100_000.0, DAY, dp_charge=False)
    assert second.dp == 0.0 and second.total < c.total


def test_round_trip_matches_the_specification_estimate(schedule: CostSchedule) -> None:
    # STRATEGY_SPECIFICATIONS §1.4: "about 29 bps round trip at Rs 1 lakh plus DP".
    assert round_trip_bps(schedule, 100_000.0, DAY) == pytest.approx(29.33, abs=0.01)


def test_brokerage_minimum_and_percentage_on_small_orders(schedule: CostSchedule) -> None:
    assert order_costs(schedule, Side.BUY, 3_000.0, DAY).brokerage == 5.0  # 0.1 % = 3 -> min 5
    assert order_costs(schedule, Side.BUY, 12_000.0, DAY).brokerage == pytest.approx(12.0)


def test_small_orders_cost_relatively_more(schedule: CostSchedule) -> None:
    """Why the spec has a Rs 50,000 minimum order: the flat DP charge dominates small sells."""
    assert round_trip_bps(schedule, 10_000.0, DAY) > 1.4 * round_trip_bps(schedule, 100_000.0, DAY)


def test_dates_before_the_table_are_refused(schedule: CostSchedule) -> None:
    with pytest.raises(ValueError, match="no cost rates for 2025-06-02"):
        order_costs(schedule, Side.BUY, 100_000.0, date(2025, 6, 2))


def test_rates_change_on_their_effective_date(tmp_path: Path) -> None:
    data = json.loads(TABLE.read_text())
    later = {**data["periods"][0], "effective_from": "2027-01-01", "exchange_per_crore_inr": 300.0}
    later["status"] = {**later["status"], "exchange": "VERIFIED: test"}
    data["periods"].append(later)
    path = tmp_path / "t.json"
    path.write_text(json.dumps(data))
    s, version = CostSchedule.load(path)
    assert order_costs(s, Side.BUY, 1e7, date(2026, 12, 31)).exchange == pytest.approx(307.0)
    assert order_costs(s, Side.BUY, 1e7, date(2027, 1, 1)).exchange == pytest.approx(300.0)
    assert version != CostSchedule.load(TABLE)[1]  # a changed table is a new version


def test_unverified_legs_are_listed_for_reports(schedule: CostSchedule) -> None:
    open_items = schedule.unverified(date(2026, 3, 1), DAY)
    assert "2026-03-01:brokerage" in open_items and "2026-03-01:dp" in open_items
    assert "2026-03-01:exchange" not in open_items  # NSE circular


@pytest.mark.parametrize(
    ("change", "msg"),
    [
        ({"brokerage_pct": 0.05}, "less than or equal"),
        ({"brokerage_min_inr": 50.0}, "minimum exceeds the cap"),
        ({"status": {"brokerage": "x"}}, "status missing"),
        ({"surprise": 1}, "Extra inputs"),
    ],
)
def test_table_validation(change: dict[str, object], msg: str) -> None:
    data = json.loads(TABLE.read_text())
    data["periods"][0] = {**data["periods"][0], **change}
    with pytest.raises(ValidationError, match=msg):
        CostSchedule.model_validate(data)


def test_periods_must_be_ordered() -> None:
    data = json.loads(TABLE.read_text())
    data["periods"] = [data["periods"][0], data["periods"][0]]
    with pytest.raises(ValidationError, match="date order"):
        CostSchedule.model_validate(data)


def test_order_needs_a_positive_notional(schedule: CostSchedule) -> None:
    with pytest.raises(ValueError, match="positive"):
        order_costs(schedule, Side.BUY, 0.0, DAY)
