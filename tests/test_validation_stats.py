"""Validation statistics (T-36): published DSR references, constructed PBO cases."""

from __future__ import annotations

import math

import numpy as np
import pytest

from growalgo.analytics.validation import (
    Segment,
    chronological_split,
    deflated_sharpe,
    expected_max_sharpe,
    moments,
    pbo_cscv,
    probabilistic_sharpe,
    walk_forward_efficiency,
    walk_forward_folds,
)

# --- Deflated Sharpe Ratio -----------------------------------------------------------
# Reference: Bailey and López de Prado (2014), worked example (also in López de
# Prado's 2015 Nomura conference slides): annualised SR 2.5 on 5 years of daily
# returns (T = 1,250), variance of the trials' annualised SR 0.5, skew -3,
# raw kurtosis 10. N = 100 -> DSR 0.9004; N = 46 -> DSR 0.9505.

SR = 2.5 / math.sqrt(250)
V = 0.5 / 250


@pytest.mark.parametrize(("n", "sr0", "dsr"), [(100, 0.1132, 0.9004), (46, 0.1004, 0.9505)])
def test_dsr_reproduces_the_published_example(n: int, sr0: float, dsr: float) -> None:
    benchmark = expected_max_sharpe(n, V)
    assert benchmark == pytest.approx(sr0, abs=5e-5)
    assert probabilistic_sharpe(SR, 1250, -3.0, 10.0, benchmark) == pytest.approx(dsr, abs=5e-5)


def test_excess_kurtosis_would_overstate_the_dsr() -> None:
    """C-08: G10's wording ("excess kurtosis") inflates the DSR; raw is correct."""
    sr0 = expected_max_sharpe(100, V)
    raw = probabilistic_sharpe(SR, 1250, -3.0, 10.0, sr0)
    excess = probabilistic_sharpe(SR, 1250, -3.0, 7.0, sr0)
    assert excess > raw


def test_more_trials_lower_the_dsr_and_one_trial_has_no_selection() -> None:
    assert expected_max_sharpe(1, V) == 0.0
    vals = [expected_max_sharpe(n, V) for n in (2, 10, 100, 1000)]
    assert vals == sorted(vals)


def test_psr_of_normal_returns_at_its_own_sharpe_is_one_half() -> None:
    assert probabilistic_sharpe(0.1, 500, 0.0, 3.0, 0.1) == pytest.approx(0.5)


def test_moments_use_raw_kurtosis() -> None:
    r = np.random.default_rng(0).normal(0.001, 0.01, 200_000)
    m = moments(r)
    assert m.kurtosis == pytest.approx(3.0, abs=0.05)
    assert m.skew == pytest.approx(0.0, abs=0.02)
    assert m.sharpe == pytest.approx(0.1, abs=0.01)


def test_deflated_sharpe_from_returns() -> None:
    r = np.random.default_rng(3).normal(0.0005, 0.01, 1_000)
    one = deflated_sharpe(r, 1, 0.001)
    many = deflated_sharpe(r, 50, 0.001)
    assert many.dsr < one.dsr and many.n_trials == 50 and many.benchmark > 0


# --- PBO (CSCV) ------------------------------------------------------------------------


def _two_block(first: list[float], second: list[float]) -> np.ndarray:
    """Two blocks of 4 rows; each trial's block has mean ``m`` and a small spread."""
    wiggle = np.array([0.01, -0.01, 0.01, -0.01])
    top = np.column_stack([m + wiggle for m in first])
    bottom = np.column_stack([m + wiggle for m in second])
    return np.vstack([top, bottom])


def test_pbo_is_one_when_the_in_sample_winner_always_loses() -> None:
    # Block A: trial 0 best, trial 1 worst. Block B: trial 1 best, trial 0 worst.
    m = _two_block([0.03, -0.03, 0.0], [-0.03, 0.03, 0.0])
    r = pbo_cscv(m, blocks=2)
    assert r.splits == 2 and r.pbo == 1.0


def test_pbo_is_zero_when_the_winner_keeps_winning() -> None:
    m = _two_block([0.03, -0.03, 0.0], [0.03, -0.03, 0.0])
    assert pbo_cscv(m, blocks=2).pbo == 0.0


def test_pbo_of_pure_noise_is_near_one_half() -> None:
    m = np.random.default_rng(11).normal(0.0, 0.01, (1_600, 12))
    r = pbo_cscv(m, blocks=16)
    assert r.splits == math.comb(16, 8)
    assert 0.25 < r.pbo < 0.75


def test_pbo_of_a_real_edge_is_near_zero() -> None:
    m = np.random.default_rng(12).normal(0.0, 0.01, (1_600, 12))
    m[:, 5] += 0.004  # one trial with a large, persistent edge
    assert pbo_cscv(m, blocks=16).pbo < 0.05


def test_pbo_input_checks() -> None:
    with pytest.raises(ValueError):
        pbo_cscv(np.zeros((100, 1)))
    with pytest.raises(ValueError):
        pbo_cscv(np.zeros((100, 3)), blocks=3)
    with pytest.raises(ValueError):
        pbo_cscv(np.zeros((10, 3)), blocks=16)


# --- splits and walk-forward ---------------------------------------------------------


def test_chronological_split() -> None:
    d, w, h = chronological_split(100, 1099)
    assert (d.first_row, d.last_row) == (100, 599)
    assert (w.first_row, w.last_row) == (600, 899)
    assert (h.first_row, h.last_row) == (900, 1099)
    assert d.rows + w.rows + h.rows == 1000
    with pytest.raises(ValueError):
        chronological_split(0, 99, (0.5, 0.5, 0.0))


def test_walk_forward_folds_are_anchored_and_cover_the_segment() -> None:
    seg = Segment("walk_forward", 600, 899)
    folds = walk_forward_folds(100, seg, 3)
    assert [(tr.first_row, tr.last_row) for tr, _ in folds] == [(100, 599), (100, 699), (100, 799)]
    assert [(te.first_row, te.last_row) for _, te in folds] == [(600, 699), (700, 799), (800, 899)]
    for train, test in folds:
        assert train.last_row < test.first_row  # never trains on its own test rows
    with pytest.raises(ValueError):
        walk_forward_folds(700, seg, 3)


def test_walk_forward_efficiency() -> None:
    assert walk_forward_efficiency([0.2, 0.1], [0.1, 0.05]) == pytest.approx(0.5)
    assert walk_forward_efficiency([-0.1, 0.05], [0.1, 0.1]) is None  # IS not positive
    with pytest.raises(ValueError):
        walk_forward_efficiency([0.1], [])
