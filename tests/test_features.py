"""M6 part 2: feature kernels — causality (T-31), shared-code determinism (T-30),
warm-up, NaN gaps, reference values, panel shape and speed (ADR-0011 §5)."""

from __future__ import annotations

import time
import tracemalloc

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from growalgo.features import kernels as k
from growalgo.features.panel import to_panel
from growalgo.features.specs import FEATURES, compute

F = np.ndarray


def _ohlcv(rng: np.random.Generator, n: int, cols: int | None = None) -> dict[str, F]:
    shape = (n,) if cols is None else (n, cols)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, shape), axis=0))
    spread = np.abs(rng.normal(0, 0.01, shape)) * close
    return {
        "close": close,
        "high": close + spread,
        "low": close - spread,
        "volume": rng.integers(1_000, 100_000, shape).astype(float),
    }


def _compute(name: str, bars: dict[str, F], **params: int) -> F:
    return compute(name, bars, **params)


ALL = sorted(FEATURES)


# --- causality: changing the future never changes the past (T-31) ---------------------


@pytest.mark.parametrize("name", ALL)
@settings(max_examples=40, deadline=None)
@given(seed=st.integers(0, 2**32 - 1), n=st.integers(30, 120), cut=st.floats(0.05, 0.95))
def test_future_mutation_does_not_change_past(name: str, seed: int, n: int, cut: float) -> None:
    rng = np.random.default_rng(seed)
    bars = _ohlcv(rng, n)
    t = int(cut * (n - 1))
    before = _compute(name, bars)
    mutated = {c: v.copy() for c, v in bars.items()}
    for v in mutated.values():
        v[t + 1 :] = v[t + 1 :] * rng.uniform(0.2, 5.0, n - t - 1)  # wild future
    mutated["high"] = np.maximum.reduce([mutated["high"], mutated["close"], mutated["low"]])
    after = _compute(name, mutated)
    np.testing.assert_array_equal(before[: t + 1], after[: t + 1])


# --- shared-code determinism and purity (T-30) -----------------------------------------


@pytest.mark.parametrize("name", ALL)
def test_deterministic_and_inputs_untouched(name: str) -> None:
    bars = _ohlcv(np.random.default_rng(1), 300)
    copies = {c: v.copy() for c, v in bars.items()}
    a, b = _compute(name, bars), _compute(name, bars)
    np.testing.assert_array_equal(a, b)
    assert a.dtype == np.float64 and a.shape == bars["close"].shape
    for c in bars:
        np.testing.assert_array_equal(bars[c], copies[c])


@pytest.mark.parametrize("name", ALL)
def test_matrix_equals_column_by_column(name: str) -> None:
    bars = _ohlcv(np.random.default_rng(2), 200, cols=7)
    whole = _compute(name, bars)
    for j in range(7):
        col = _compute(name, {c: v[:, j] for c, v in bars.items()})
        np.testing.assert_allclose(whole[:, j], col, rtol=1e-12, equal_nan=True)


# --- warm-up matches each spec's declared lookback -------------------------------------


@pytest.mark.parametrize("name", ALL)
def test_warmup_matches_spec_lookback(name: str) -> None:
    bars = _ohlcv(np.random.default_rng(3), 300)
    out = _compute(name, bars)
    need = FEATURES[name].rows_needed()
    assert np.isnan(out[: need - 1]).all()
    assert not np.isnan(out[need - 1])


def test_unknown_parameter_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown"):
        FEATURES["sma"].rows_needed(window=5)


# --- missing data ----------------------------------------------------------------------


def test_gap_propagates_and_recursive_features_rewarm() -> None:
    x = np.arange(1.0, 41.0)
    x[20] = np.nan  # a suspended day
    s = k.sma(x, 5)
    assert np.isnan(s[20:25]).all() and not np.isnan(s[25])
    e = k.ema(x, 5)
    assert not np.isnan(e[19])
    assert np.isnan(e[20:25]).all()  # restart: 5 valid values needed again
    assert e[25] == pytest.approx(np.mean(x[21:26]))


def test_bad_inputs_are_refused() -> None:
    with pytest.raises(ValueError, match="positive"):
        k.sma([1.0, 2.0], 0)
    with pytest.raises(ValueError, match="future"):
        k.lag([1.0, 2.0], -1)
    with pytest.raises(ValueError, match="1-D"):
        k.sma(np.zeros((2, 2, 2)), 2)
    assert np.isnan(k.simple_returns([0.0, 1.0])[1])  # division by zero is not a return


# --- reference values ------------------------------------------------------------------


def test_rolling_kernels_match_pandas() -> None:
    x = _ohlcv(np.random.default_rng(4), 250)["close"]
    s = pd.Series(x)
    np.testing.assert_allclose(k.sma(x, 20), s.rolling(20).mean(), equal_nan=True)
    np.testing.assert_allclose(k.rolling_std(x, 20), s.rolling(20).std(), equal_nan=True)
    np.testing.assert_allclose(k.rolling_max(x, 20), s.rolling(20).max(), equal_nan=True)
    np.testing.assert_allclose(k.rolling_min(x, 20), s.rolling(20).min(), equal_nan=True)
    np.testing.assert_allclose(k.log_returns(x), np.log(s / s.shift(1)), equal_nan=True)


def test_ema_and_atr_by_hand() -> None:
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    e = k.ema(x, 3)  # seed mean(1,2,3)=2; alpha=0.5 -> 3, 4
    np.testing.assert_allclose(e, [np.nan, np.nan, 2.0, 3.0, 4.0], equal_nan=True)
    high = np.array([10.0, 11.0, 12.0, 15.0])
    low = np.array([9.0, 10.0, 10.0, 14.0])
    close = np.array([9.5, 10.5, 11.0, 14.5])
    tr = k.true_range(high, low, close)
    np.testing.assert_allclose(tr, [1.0, 1.5, 2.0, 4.0])  # gap up: |15 - 11| = 4
    a = k.atr(high, low, close, 2)  # seed (1 + 1.5)/2 = 1.25; Wilder: 1.25 + (2-1.25)/2
    np.testing.assert_allclose(a, [np.nan, 1.25, 1.625, 2.8125], equal_nan=True)


def test_volume_zscore_excludes_today_from_baseline() -> None:
    v = np.array([100.0, 110.0, 90.0, 100.0, 1000.0])
    z = k.volume_zscore(v, 4)
    base = v[:4]
    assert z[4] == pytest.approx((1000 - base.mean()) / base.std(ddof=1))
    assert np.isnan(k.volume_zscore(np.full(10, 5.0), 3)[-1])  # no dispersion


def test_volatility_is_annualised_log_return_std() -> None:
    x = _ohlcv(np.random.default_rng(5), 60)["close"]
    r = np.log(x[1:] / x[:-1])
    assert k.volatility(x, 20)[-1] == pytest.approx(r[-20:].std(ddof=1) * np.sqrt(252))


# --- panel -----------------------------------------------------------------------------


def test_panel_marks_missing_days_nan_and_refuses_duplicates() -> None:
    p = to_panel(["2026-12-10", "2026-12-09", "2026-12-09"], ["B", "A", "B"], [3.0, 1.0, 2.0])
    assert list(p.symbols) == ["A", "B"]
    np.testing.assert_array_equal(p.values, [[1.0, 2.0], [np.nan, 3.0]])
    np.testing.assert_array_equal(p.column("B"), [2.0, 3.0])
    with pytest.raises(KeyError):
        p.column("C")
    with pytest.raises(ValueError, match="duplicate"):
        to_panel(["2026-12-09"] * 2, ["A", "A"], [1.0, 2.0])


# --- speed on the real universe size ---------------------------------------------------


@pytest.mark.parametrize(
    ("name", "budget_s"),
    [("sma", 2.0), ("rolling_max", 2.0), ("ema", 3.0), ("atr", 4.0), ("volatility", 3.0)],
)
def test_full_universe_ten_years_fits_budget(name: str, budget_s: float) -> None:
    """~3,000 symbols x 2,520 days (10 years): the scale M8 needs."""
    bars = _ohlcv(np.random.default_rng(6), 2520, cols=3000)
    start = time.perf_counter()
    out = compute(name, bars)
    elapsed = time.perf_counter() - start
    assert out.shape == (2520, 3000)
    assert elapsed < budget_s, f"{name} took {elapsed:.2f}s"


def test_median_percentile_and_history_count() -> None:
    x = np.array([5.0, 1.0, 4.0, 2.0, 3.0, np.nan, 9.0])
    np.testing.assert_allclose(
        k.rolling_median(x, 3), [np.nan, np.nan, 4, 2, 3, np.nan, np.nan], equal_nan=True
    )
    np.testing.assert_allclose(
        k.rolling_percentile(x, 3),
        [np.nan, np.nan, 2 / 3, 2 / 3, 2 / 3, np.nan, np.nan],  # window [1, 4, 2]: 2 of 3 <= 2
        equal_nan=True,
    )
    np.testing.assert_array_equal(k.valid_count(x), [1, 2, 3, 4, 5, 5, 6])
    s = pd.Series(_ohlcv(np.random.default_rng(7), 200)["volume"])
    np.testing.assert_allclose(
        k.rolling_median(s.to_numpy(), 20), s.rolling(20).median(), equal_nan=True
    )


def test_long_windows_on_full_universe_stay_within_memory_budget() -> None:
    """std/median/rank over 260 days x 3,000 symbols would need ~15 GB unchunked."""
    x = _ohlcv(np.random.default_rng(8), 1000, cols=3000)["close"]
    tracemalloc.start()
    try:
        for fn in (k.rolling_std, k.rolling_median, k.rolling_percentile):
            fn(x, 260)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 400 * 1024 * 1024, f"peak {peak / 1e6:.0f} MB"
