"""The risk gateway inside the backtest engine (M9 step 5, D5).

Synthetic data only; no performance claims. The drawdown scenario is built so
every number can be reproduced by hand (M9_PLAN §9 criterion 9).
"""

from __future__ import annotations

import dataclasses
import math
from datetime import date
from pathlib import Path
from typing import ClassVar, Literal

import numpy as np
import pytest

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.engine import BacktestConfig, BacktestResult, run_backtest
from growalgo.backtest.risk_bridge import ASSUMPTIONS, BacktestRisk, PanelCalendar
from growalgo.domain.modes import TradingMode
from growalgo.portfolio.allocation import AllocationPolicy, StrategyBudget
from growalgo.risk.limits import RiskLimits, StrategyLimit, load_risk_config
from growalgo.risk.lockout import Cause, EventKind
from growalgo.strategies.base import (
    EntryCandidate,
    ExitCheck,
    OpenPosition,
    Strategy,
    StrategyConfig,
)
from growalgo.strategies.market import MarketData
from strategy_fixtures import build
from test_engine import RULES

ROOT = Path(__file__).resolve().parent.parent
FALLING = ("AAA", "BBB", "CCC", "DDD")
SYMBOLS = [*FALLING, "EEE", "FFF", "GGG"]
STOP = 0.05
CASH = 2_000_000.0  # test capital only; nothing here approves an amount


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture(scope="module")
def limits() -> RiskLimits:
    """The approved PAPER limits, with this test's strategy enabled (10 positions)."""
    config, _ = load_risk_config(ROOT / "config" / "risk_limits.json")
    paper = config.for_mode(TradingMode.PAPER)
    extra = {"script": StrategyLimit(enabled=True, max_positions=10, max_exposure=1.0)}
    return paper.model_copy(update={"strategies": {**paper.strategies, **extra}})


class ScriptConfig(StrategyConfig):
    strategy_id: Literal["script"] = "script"


class Script(Strategy):
    """Buys the symbols listed for a row at that row's close; never exits."""

    strategy_id: ClassVar[str] = "script"
    slippage_bps_per_side: ClassVar[float] = 0.0
    plan: ClassVar[dict[int, tuple[str, ...]]] = {}
    limit_markup: ClassVar[float | None] = None

    def entries(self, t: int) -> list[EntryCandidate]:
        out = []
        for sym in self.plan.get(t, ()):
            j = self.md.symbol_index(sym)
            ref = float(self.md.close[t, j])
            limit = None if self.limit_markup is None else ref * (1 + self.limit_markup)
            out.append(
                EntryCandidate(
                    self.identity,
                    sym,
                    self.md.dates[t],
                    1.0,
                    STOP,
                    ref,
                    float(self.md.volume[t, j]),
                    limit,
                )
            )
        return out

    def check_exit(self, position: OpenPosition, t: int) -> ExitCheck:
        return ExitCheck()


def policy() -> AllocationPolicy:
    return AllocationPolicy(priority=("script",), budgets={"script": StrategyBudget(10, 1.0)})


def run(  # noqa: PLR0913 - test helper with keyword options
    md: MarketData,
    schedule: CostSchedule,
    limits: RiskLimits | None,
    plan: dict[int, tuple[str, ...]],
    *,
    markup: float | None = None,
    cash: float = CASH,
) -> BacktestResult:
    strategy_cls = type("S", (Script,), {"plan": plan, "limit_markup": markup})
    s = strategy_cls(ScriptConfig(version="1.0.0"), md)
    risk = None if limits is None else BacktestRisk(limits, "test-config")
    return run_backtest(md, [s], schedule, BacktestConfig(cash, policy(), risk=risk))


# --- the drawdown scenario ---------------------------------------------------------
#
# Rows 0-13 (calendar days; the panel is the calendar). AAA-DDD close at 100 on rows
# 0-1, then fall Rs 4 a row to 56 on row 12 and stay there. EEE-GGG stay at 100.
# Opens are the previous close, so an order from the close of row t fills at row t's
# close price.
#
# Row 0: buy AAA-DDD. Each is sized min(risk 0.5 % x 20,00,000 / (5 % x 100),
#        weight 10 % x 20,00,000 / 100) = 2,000 shares; 4 x Rs 2 lakh, filled at 100.
# Each later row of the fall costs 8,000 shares x Rs 4 = Rs 32,000: 1.6 % to 1.9 % of
# equity, below the 2 % daily-loss limit. Drawdown from the Rs 20 lakh peak is
# 1.6 % x (row - 1) plus costs:
#   row 6: 8 % + costs -> the next session is sized at 0.5x
#   row 3: ~3.2 %  -> probe EEE at full size:    floor(10 % x equity / 100) shares
#   row 8: ~11.2 % -> above the 8 % soft limit:   floor(5 % x equity / 100) shares (halved)
#   row 11: ~16 %  -> above 15 %: DRAWDOWN_HARD; HALTED from then on
#   row 12: ~17.6 % -> probe GGG is rejected by the lockout and drawdown.hard

PLAN = {0: FALLING, 3: ("EEE",), 8: ("FFF",), 12: ("GGG",)}


def falling_market() -> MarketData:
    rows = np.arange(14)
    fall = 100.0 - 4.0 * np.clip(rows - 1, 0, 11)
    adj = np.full((14, len(SYMBOLS)), 100.0)
    adj[:, :4] = fall[:, None]
    return build(adj, SYMBOLS)


def test_soft_drawdown_halves_sizes_and_the_hard_limit_stops_entries(
    schedule: CostSchedule, limits: RiskLimits
) -> None:
    r = run(falling_market(), schedule, limits, PLAN)
    assert r.risk is not None
    bought = {t.symbol: t for t in r.trades}
    assert bought == {}  # nothing exits; positions are still open
    held = r.open_positions
    assert set(held) == {*FALLING, "EEE", "FFF"}

    for sym in FALLING:
        assert held[sym] == 2_000
    # Hand calculation: the drawdown is ~3.2 % at row 3 and ~11.2 % at row 8.
    dd = 1 - r.equity / np.maximum.accumulate(np.r_[CASH, r.equity])[1:]
    assert 0.03 < dd[3] < 0.04 and 0.11 < dd[8] < 0.12 and dd[11] > 0.15 > dd[10]
    assert held["EEE"] == math.floor(r.equity[3] * 0.10 / 100)  # full size
    assert held["FFF"] == math.floor(r.equity[8] * 0.10 * 0.5 / 100)  # halved
    sessions_halved = sorted(r.risk.size_factors)
    assert set(r.risk.size_factors.values()) == {0.5}
    assert sessions_halved[0] == r.dates[7].astype("datetime64[D]").item()  # dd > 8 % at row 6

    hard = [
        e for e in r.risk.events if e.kind is EventKind.ENTER and e.cause is Cause.DRAWDOWN_HARD
    ]
    assert [e.session for e in hard] == [r.dates[11].astype("datetime64[D]").item()]
    [rejected] = r.risk.rejected
    assert rejected.intent.symbol == "GGG"
    assert {e.rule_id for e in rejected.failed} >= {"lockout.entries", "drawdown.hard"}
    assert ASSUMPTIONS in r.known_biases


def test_without_risk_the_same_scenario_buys_full_size_and_keeps_buying(
    schedule: CostSchedule,
) -> None:
    r = run(falling_market(), schedule, None, PLAN)
    assert r.risk is None and ASSUMPTIONS not in r.known_biases
    assert set(r.open_positions) == {*FALLING, "EEE", "FFF", "GGG"}
    assert r.open_positions["FFF"] == math.floor(r.equity[8] * 0.10 / 100)


def test_risk_agrees_with_the_allocator_when_nothing_binds(
    schedule: CostSchedule, limits: RiskLimits
) -> None:
    flat = build(np.full((8, len(SYMBOLS)), 100.0), SYMBOLS)
    with_risk = run(flat, schedule, limits, {1: ("AAA", "BBB")})
    without = run(flat, schedule, None, {1: ("AAA", "BBB")})
    assert with_risk.risk is not None
    assert with_risk.risk.rejected == [] and with_risk.risk.approved == 2
    assert with_risk.open_positions == without.open_positions
    np.testing.assert_allclose(with_risk.equity, without.equity)


def test_a_limit_order_is_sized_at_its_limit_so_risk_agrees(
    schedule: CostSchedule, limits: RiskLimits
) -> None:
    """Owner decision F1 (M9_STATUS §5): the allocator sizes a limit order at the
    limit, the price risk measures it at. 10 % x Rs 20 lakh / Rs 102 = 1,960 shares,
    not the 2,000 a close-based size would give (which risk would reject at 10.2 %)."""
    flat = build(np.full((6, len(SYMBOLS)), 100.0), SYMBOLS)
    r = run(flat, schedule, limits, {1: ("AAA",)}, markup=0.02)
    assert r.risk is not None and r.risk.rejected == [] and r.risk.approved == 1
    assert r.open_positions == {"AAA": 1_960}
    [d] = r.decisions
    assert d.shares == 1_960 and d.notional == pytest.approx(1_960 * 102.0)


def test_daily_loss_blocks_the_next_session_only(
    schedule: CostSchedule, limits: RiskLimits
) -> None:
    """Row 2: AAA-DDD fall 10 % (4 % of equity). Entries proposed at the close of
    row 2 are for row 3, the blocked session; those from row 3 go ahead."""
    adj = np.full((8, len(SYMBOLS)), 100.0)
    adj[2:, :4] = 90.0
    r = run(build(adj, SYMBOLS), schedule, limits, {0: FALLING, 2: ("EEE",), 3: ("FFF",)})
    assert r.risk is not None
    assert "EEE" not in r.open_positions and "FFF" in r.open_positions
    [rejected] = r.risk.rejected
    assert "lockout.entries" in {e.rule_id for e in rejected.failed}
    kinds = [(e.kind, e.cause) for e in r.risk.events if e.cause is Cause.DAILY_LOSS]
    assert kinds == [(EventKind.ENTER, Cause.DAILY_LOSS), (EventKind.CLEAR, Cause.DAILY_LOSS)]


def test_panel_calendar() -> None:
    cal = PanelCalendar(np.array(["2024-01-01", "2024-01-03"], dtype="datetime64[D]"))
    assert cal.is_trading_day(date(2024, 1, 3)) and not cal.is_trading_day(date(2024, 1, 2))
    assert cal.is_verified(1990)


def test_below_rs_10_lakh_a_halved_size_is_under_the_minimum_order(
    schedule: CostSchedule, limits: RiskLimits
) -> None:
    """A finding, not a tuning target: halved, the 10 % cap is 5 % of equity, under
    the allocator's Rs 50,000 minimum notional whenever equity < Rs 10 lakh. The
    soft limit then stops entries rather than halving them."""
    r = run(falling_market(), schedule, limits, PLAN, cash=1_000_000.0)
    assert set(r.open_positions) == {*FALLING, "EEE"}
    late = {d.candidate.symbol: d.decision.value for d in r.decisions}
    assert late["FFF"] == late["GGG"] == "BELOW_MIN_NOTIONAL"
    assert r.risk is not None and r.risk.rejected == []  # the allocator stopped them first


def test_gate_report_shows_the_risk_gateway(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    from growalgo.backtest.gates import evaluate, render_markdown  # noqa: PLC0415
    from test_gates import FIRST_ROW, LENIENT, recorder, rising_market  # noqa: PLC0415
    from test_trials import CONFIG, GRID  # noqa: PLC0415

    md = rising_market()
    cfg = dataclasses.replace(CONFIG, risk=BacktestRisk(limits, "test-config"))
    r = evaluate(
        md,
        "tf1@1.0.0",
        GRID,
        schedule=schedule,
        config=cfg,
        rules=RULES,
        recorder=recorder(tmp_path, md),
        first_row=FIRST_ROW,
        data_label="SYNTHETIC",
        thresholds=LENIENT,
        spend_holdout=True,
    )
    assert r.risk_applied
    text = render_markdown(r)
    assert "## Risk gateway (M9)" in text and "not a target to tune" in text
    assert ASSUMPTIONS in r.known_biases
    for run_ in r.discovery:  # protocol runs keep counts only
        assert run_.result.risk is not None and run_.result.risk.rejected == []
        assert all(e.kind is not EventKind.MARK for e in run_.result.risk.events)
    assert r.holdout is not None and r.holdout.result.risk is not None
    assert len(r.holdout.result.risk.rejected) == r.holdout.result.risk.rejected_total

    plain = evaluate(
        md,
        "tf1@1.0.0",
        GRID,
        schedule=schedule,
        config=CONFIG,
        rules=RULES,
        recorder=recorder(tmp_path / "b", md),
        first_row=FIRST_ROW,
        data_label="SYNTHETIC",
        thresholds=LENIENT,
    )
    assert "Not applied: orders were limited by the allocator only" in render_markdown(plain)
