"""Feature kernels: pure, causal NumPy functions (ADR-0011 §5, ADR-0006).

Conventions every kernel follows (tested in ``tests/test_features.py``):

- Input: float64 array, 1-D (one symbol) or 2-D (dates x symbols); time is axis 0.
  Inputs are never modified.
- Output: same shape, float64. Value at index ``t`` depends only on inputs at
  indices ``<= t`` (causal). Property tests mutate the future and check this.
- Warm-up is NaN: a feature with lookback ``L`` is NaN for the first ``L - 1`` rows.
- Missing data is NaN and propagates: any window containing NaN yields NaN. A
  suspended stock yields no feature rather than a stale one. Recursive features
  (EMA, ATR) restart their warm-up after a gap.

Backtests and the live engine both call these functions; nothing else computes
features (T-30).
"""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import ArrayLike, NDArray

F64 = NDArray[np.float64]
TRADING_DAYS = 252


def _arr(x: ArrayLike) -> F64:
    a = np.asarray(x, dtype=np.float64)
    if a.ndim not in (1, 2):
        raise ValueError("expected a 1-D series or a 2-D (dates x symbols) matrix")
    return a


def _check_n(n: int) -> None:
    if not isinstance(n, int) or n < 1:
        raise ValueError("window length must be a positive integer")


CHUNK_BYTES = 16 * 1024 * 1024  # bound on temporary memory per rolling block (M10: P2 budget)


def _window_stat(w: F64, how: str, ddof: int) -> F64:
    """Statistic over the last axis of a block of windows. NaN in a window -> NaN."""
    if how == "mean":
        out: F64 = w.mean(axis=-1)
    elif how == "std":
        out = w.std(axis=-1, ddof=ddof)
    elif how == "max":
        out = w.max(axis=-1)
    elif how == "min":
        out = w.min(axis=-1)
    elif how == "median":
        out = np.median(w, axis=-1)
    elif how == "pct_rank":
        # Share of the window (current value included) at or below the current value.
        out = (w <= w[..., -1:]).mean(axis=-1)
        out[np.isnan(w).any(axis=-1)] = np.nan
    else:  # pragma: no cover - internal
        raise ValueError(how)
    return out


def _rolling(x: ArrayLike, n: int, how: str, ddof: int = 0) -> F64:
    """Rolling statistic, computed in row blocks.

    ``sliding_window_view`` is free (a view), but statistics such as std, median
    and rank materialise ``rows x symbols x n`` temporaries. For the full universe
    (2,520 x 3,000) at n = 260 that would be about 15 GB, so the work is split
    into blocks of at most ``CHUNK_BYTES`` (16 GB machine, ADR-0006).
    """
    a = _arr(x)
    _check_n(n)
    out = np.full(a.shape, np.nan)
    if a.shape[0] < n:
        return out
    w = sliding_window_view(a, n, axis=0)  # shape (T-n+1, [S,] n)
    row_bytes = max(1, int(np.prod(a.shape[1:], dtype=np.int64)) * n * 8)
    step = max(1, CHUNK_BYTES // row_bytes)
    for start in range(0, w.shape[0], step):
        stop = min(start + step, w.shape[0])
        out[n - 1 + start : n - 1 + stop] = _window_stat(w[start:stop], how, ddof)
    return out


def lag(x: ArrayLike, k: int = 1) -> F64:
    """Value from ``k`` rows earlier (NaN for the first ``k``). ``k >= 0``."""
    a = _arr(x)
    if k < 0:
        raise ValueError("lag must be >= 0: a negative lag would look into the future")
    out = np.full(a.shape, np.nan)
    if k == 0:
        out[:] = a
    elif k < a.shape[0]:
        out[k:] = a[:-k]
    return out


def simple_returns(close: ArrayLike) -> F64:
    """``close[t] / close[t-1] - 1``. Use adjusted closes (ADR-0011 §3)."""
    a = _arr(close)
    out = np.full(a.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        out[1:] = a[1:] / a[:-1] - 1.0
    out[~np.isfinite(out)] = np.nan
    return out


def log_returns(close: ArrayLike) -> F64:
    a = _arr(close)
    out = np.full(a.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        out[1:] = np.log(a[1:] / a[:-1])
    out[~np.isfinite(out)] = np.nan
    return out


def sma(x: ArrayLike, n: int) -> F64:
    return _rolling(x, n, "mean")


def rolling_std(x: ArrayLike, n: int, ddof: int = 1) -> F64:
    if n <= ddof:
        raise ValueError("window must be longer than ddof")
    return _rolling(x, n, "std", ddof)


def rolling_max(x: ArrayLike, n: int) -> F64:
    """Highest value over the last ``n`` rows, current row included.

    A breakout rule "close above the previous n-day high" must compare with
    ``lag(rolling_max(high, n), 1)``; comparing with the unlagged value can never
    be exceeded by the same bar's high.
    """
    return _rolling(x, n, "max")


def rolling_min(x: ArrayLike, n: int) -> F64:
    return _rolling(x, n, "min")


def rolling_median(x: ArrayLike, n: int) -> F64:
    """Median of the last ``n`` rows, current included (robust to one-day spikes)."""
    return _rolling(x, n, "median")


def rolling_percentile(x: ArrayLike, n: int) -> F64:
    """Where today's value sits in its last ``n`` values: share at or below it, in (0, 1].

    1.0 = highest of the window; 1/n = lowest. Used for volatility compression.
    """
    return _rolling(x, n, "pct_rank")


def valid_count(x: ArrayLike) -> F64:
    """Number of non-missing values up to and including each row (history length)."""
    a = _arr(x)
    out: F64 = np.cumsum(~np.isnan(a), axis=0).astype(np.float64)
    return out


def _recursive(x: ArrayLike, n: int, alpha: float) -> F64:
    """``s[t] = s[t-1] + alpha * (x[t] - s[t-1])``, seeded with the mean of the first
    ``n`` consecutive valid values. A NaN resets the state; warm-up starts again."""
    a = _arr(x)
    _check_n(n)
    two_d = a.reshape(a.shape[0], -1)
    out = np.full(two_d.shape, np.nan)
    cols = two_d.shape[1]
    state = np.full(cols, np.nan)
    run = np.zeros(cols, dtype=np.int64)
    acc = np.zeros(cols)
    for t in range(two_d.shape[0]):
        v = two_d[t]
        valid = ~np.isnan(v)
        vz = np.where(valid, v, 0.0)
        run = np.where(valid, run + 1, 0)
        acc = np.where(valid, np.where(run == 1, vz, acc + vz), 0.0)
        seeded = ~np.isnan(state)
        state = np.where(seeded & valid, state + alpha * (vz - state), state)
        state = np.where(~seeded & valid & (run == n), acc / n, state)
        state = np.where(valid, state, np.nan)
        out[t] = state
    return out.reshape(a.shape)


def ema(x: ArrayLike, n: int) -> F64:
    """Exponential moving average, ``alpha = 2 / (n + 1)``, SMA-seeded."""
    return _recursive(x, n, 2.0 / (n + 1.0))


def true_range(high: ArrayLike, low: ArrayLike, close: ArrayLike) -> F64:
    """``max(h - l, |h - c[t-1]|, |l - c[t-1]|)``; ``h - l`` on the first row."""
    h, lo, c = _arr(high), _arr(low), _arr(close)
    if not (h.shape == lo.shape == c.shape):
        raise ValueError("high, low and close must have the same shape")
    prev = lag(c, 1)
    tr = h - lo
    tr[1:] = np.maximum(tr[1:], np.maximum(np.abs(h - prev), np.abs(lo - prev))[1:])
    return tr


def atr(high: ArrayLike, low: ArrayLike, close: ArrayLike, n: int = 14) -> F64:
    """Average true range with Wilder's smoothing (``alpha = 1 / n``)."""
    return _recursive(true_range(high, low, close), n, 1.0 / n)


def volatility(close: ArrayLike, n: int = 20, periods: int = TRADING_DAYS) -> F64:
    """Annualised rolling standard deviation of log returns over ``n`` returns.

    Lookback is ``n + 1`` closes.
    """
    out: F64 = rolling_std(log_returns(close), n) * np.sqrt(periods)
    return out


def volume_zscore(volume: ArrayLike, n: int = 20) -> F64:
    """How unusual today's volume is versus the **previous** ``n`` days.

    Today's volume is excluded from its own baseline, so a spike is not diluted.
    Lookback ``n + 1``. Zero dispersion gives NaN (no information), not infinity.
    """
    v = _arr(volume)
    base = lag(v, 1)
    mean, std = sma(base, n), rolling_std(base, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (v - mean) / std
    z[~np.isfinite(z)] = np.nan
    return z
