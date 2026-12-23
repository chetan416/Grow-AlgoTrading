"""Metric definitions (T-38): G10 §5 worked examples and hand-computed values."""

from __future__ import annotations

import math

import numpy as np
import pytest

from growalgo.analytics.metrics import (
    correlation,
    drawdown,
    exposure,
    min_payoff_ratio,
    return_stats,
    returns,
    ruin_binomial,
    ruin_bootstrap,
    trade_stats,
    turnover,
)

# --- G10 §5: a win rate alone says nothing ---------------------------------------


def test_g10_ninety_percent_win_rate_trap() -> None:
    s = trade_stats(np.array([1_000.0] * 9 + [-11_000.0]))
    assert s.win_rate == pytest.approx(0.90)
    assert s.expectancy == pytest.approx(-200.0)
    assert s.profit_factor == pytest.approx(9_000 / 11_000)  # G10: 0.82
    assert round(s.profit_factor or 0, 2) == 0.82
    assert s.payoff_ratio == pytest.approx(1_000 / 11_000)


def test_g10_thirty_five_percent_trend_system() -> None:
    s = trade_stats(np.array([3_200.0] * 7 + [-1_000.0] * 13))
    assert s.win_rate == pytest.approx(0.35)
    assert s.expectancy == pytest.approx(470.0)
    assert round(s.profit_factor or 0, 2) == 1.72  # G10: 1.72
    assert s.avg_win == 3_200 and s.avg_loss == 1_000 and s.count == 20


def test_min_payoff_ratio_makes_expectancy_zero() -> None:
    # 0.65 / 0.35 + 50 / 350 = 2.0: winners must be twice the losers once costs bite.
    b = min_payoff_ratio(0.35, 1_000.0, 50.0)
    assert b == pytest.approx(2.0)
    assert 0.35 * b * 1_000 - 0.65 * 1_000 - 50 == pytest.approx(0.0)
    with pytest.raises(ValueError):
        min_payoff_ratio(0.0, 1_000.0, 0.0)


def test_undefined_trade_ratios_are_none_not_infinite() -> None:
    only_wins = trade_stats(np.array([10.0, 20.0]))
    assert only_wins.profit_factor is None and only_wins.payoff_ratio is None
    assert only_wins.tail_loss_p99 is None
    empty = trade_stats(np.array([]))
    assert empty.count == 0 and empty.expectancy is None and empty.win_rate is None
    flat = trade_stats(np.array([0.0, 5.0, -5.0]))
    assert flat.win_rate == pytest.approx(1 / 3)  # the zero trade is neither


# --- return statistics by hand -------------------------------------------------------

EQ = np.array([100.0, 110.0, 99.0, 108.9])  # returns +10 %, -10 %, +10 %


def test_return_stats_known_answer() -> None:
    s = return_stats(EQ)
    # mean = 1/30, sample variance = 1/75
    assert s.sharpe == pytest.approx(math.sqrt(75) / 30 * math.sqrt(252))
    # downside: sqrt(mean(min(0, r)^2)) = sqrt(0.01 / 3)
    assert s.sortino == pytest.approx((1 / 30) / math.sqrt(0.01 / 3) * math.sqrt(252))
    assert s.max_drawdown == pytest.approx(0.10)  # 110 -> 99
    assert s.max_drawdown_sessions == 2  # 99 and 108.9 are both below 110
    assert s.total_return == pytest.approx(0.089)
    assert s.cagr == pytest.approx(1.089 ** (252 / 3) - 1)
    assert s.calmar == pytest.approx(s.cagr / 0.10)
    assert s.ann_volatility == pytest.approx(math.sqrt(1 / 75) * math.sqrt(252))


def test_risk_free_rate_is_explicit_and_subtracted() -> None:
    s0, s6 = return_stats(EQ), return_stats(EQ, rf_annual=0.06)
    assert s6.rf_annual == 0.06 and s0.rf_annual == 0.0
    assert s6.sharpe is not None and s0.sharpe is not None and s6.sharpe < s0.sharpe


def test_no_volatility_or_drawdown_gives_none() -> None:
    s = return_stats(100.0 * 1.001 ** np.arange(10))
    assert s.sharpe is None and s.calmar is None and s.max_drawdown == 0.0
    assert s.sortino is None


def test_drawdown_locates_peak_and_trough() -> None:
    d = drawdown(np.array([100.0, 120.0, 90.0, 100.0, 130.0, 125.0]))
    assert d.max == pytest.approx(0.25) and (d.peak_index, d.trough_index) == (1, 2)
    assert d.max_duration == 2


def test_equity_must_be_positive() -> None:
    with pytest.raises(ValueError):
        returns(np.array([100.0, 0.0]))
    with pytest.raises(ValueError):
        returns(np.array([100.0]))


# --- activity ------------------------------------------------------------------------


def test_turnover_and_exposure() -> None:
    eq = np.full(4, 100.0)
    # day 0 has no previous close and is ignored; 100 traded over 3 sessions
    assert turnover(np.array([999.0, 50.0, 0.0, 50.0]), eq) == pytest.approx(252 / 3 * 1.0)
    assert exposure(np.array([0.0, 50.0, 50.0, 0.0]), eq) == (0.5, 0.25)


def test_correlation_edge_cases() -> None:
    assert correlation(np.array([1.0, 2.0]), np.array([1.0, 2.0])) is None
    assert correlation(np.ones(5), np.arange(5.0)) is None
    assert correlation(np.arange(5.0), -np.arange(5.0)) == pytest.approx(-1.0)


# --- risk of ruin --------------------------------------------------------------------


def test_ruin_binomial() -> None:
    assert ruin_binomial(0.0, 0.01, 0.25) == 1.0
    assert ruin_binomial(0.2, 0.25, 0.25) == pytest.approx(0.8 / 1.2)  # one unit to ruin
    assert ruin_binomial(0.1, 0.01, 0.25) == pytest.approx((0.9 / 1.1) ** 25)


def test_ruin_bootstrap_extremes_and_determinism() -> None:
    up = ruin_bootstrap(np.full(100, 0.001), paths=500)
    assert up.from_start == (0.0, 0.0, 0.0) and up.from_peak == (0.0, 0.0, 0.0)
    down = ruin_bootstrap(np.full(100, -0.01), paths=500)  # 0.99^100 = 0.37
    assert down.from_start == (1.0, 1.0, 1.0)
    rng = np.random.default_rng(1)
    r = rng.normal(0.0003, 0.012, 500)
    a, b = ruin_bootstrap(r, paths=2_000, seed=4), ruin_bootstrap(r, paths=2_000, seed=4)
    assert a == b
    assert all(p >= s for p, s in zip(a.from_peak, a.from_start, strict=True))
    assert list(a.from_peak) == sorted(a.from_peak, reverse=True)
    with pytest.raises(ValueError):
        ruin_bootstrap(np.zeros(5), block=20)
