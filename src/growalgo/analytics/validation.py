"""Validation statistics (M8_PLAN §3.4, T-36). Pure functions; standard library + NumPy.

**Deflated Sharpe Ratio** (Bailey and López de Prado, 2014). The probability that
the true Sharpe ratio exceeds what the best of N unskilled trials would show by
luck. Inputs are *per period* (daily, not annualised) and the kurtosis is the
**raw** kurtosis (3 for a normal distribution). G10 calls it "excess kurtosis";
that is a defect in G10 (C-08): with excess kurtosis the formula overstates the
DSR.

    SR0 = sqrt(V) * ((1 - g) * Z(1 - 1/N) + g * Z(1 - 1/(N e)))     g = Euler-Mascheroni
    DSR = Phi( (SR - SR0) * sqrt(T - 1) / sqrt(1 - skew * SR + (kurt - 1) / 4 * SR^2) )

N counts every registered trial of the strategy (all versions). Trials on one
grid are correlated, so the number of *independent* trials is smaller: using
the raw count is conservative (it lowers the DSR).

**Probability of Backtest Overfitting** (Bailey, Borwein, López de Prado, Zhu,
2015), by combinatorially symmetric cross-validation (CSCV). The returns of N
trials are cut into S equal blocks. For every way of choosing S/2 blocks as
"in-sample": take the best trial in-sample, find its rank out-of-sample. PBO is
the share of splits where that trial lands in the bottom half out-of-sample
(logit <= 0, so a tie at the median counts as overfit: conservative).

**Walk-forward efficiency**: annualised out-of-sample return of the parameters
chosen in-sample, over their annualised in-sample return. Undefined (None)
when the in-sample return is not positive: there is nothing to be efficient about.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np

EULER_GAMMA = 0.5772156649015329
_N = NormalDist()


# --- splits ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Segment:
    name: str
    first_row: int
    last_row: int  # inclusive

    @property
    def rows(self) -> int:
        return self.last_row - self.first_row + 1


def chronological_split(
    first_row: int, last_row: int, fractions: tuple[float, float, float] = (0.5, 0.3, 0.2)
) -> tuple[Segment, Segment, Segment]:
    """Discovery, walk-forward and holdout, in time order, no overlap (D5)."""
    if abs(sum(fractions) - 1.0) > 1e-9 or min(fractions) <= 0:
        raise ValueError("fractions must be positive and sum to 1")
    n = last_row - first_row + 1
    a = round(n * fractions[0])
    b = round(n * (fractions[0] + fractions[1]))
    if min(a, b - a, n - b) < 2:
        raise ValueError("too few rows for a three-way split")
    return (
        Segment("discovery", first_row, first_row + a - 1),
        Segment("walk_forward", first_row + a, first_row + b - 1),
        Segment("holdout", first_row + b, last_row),
    )


def walk_forward_folds(
    train_start: int, segment: Segment, n_folds: int = 3
) -> list[tuple[Segment, Segment]]:
    """Anchored (expanding) windows: train on ``train_start .. test start - 1``,
    test on the next slice of ``segment``. Every test row lies inside ``segment``."""
    if n_folds < 1 or segment.rows < 2 * n_folds:
        raise ValueError("segment too short for that many folds")
    if train_start >= segment.first_row:
        raise ValueError("training must start before the walk-forward segment")
    edges = np.linspace(segment.first_row, segment.last_row + 1, n_folds + 1).round().astype(int)
    return [
        (
            Segment(f"train_{k}", train_start, int(edges[k]) - 1),
            Segment(f"test_{k}", int(edges[k]), int(edges[k + 1]) - 1),
        )
        for k in range(n_folds)
    ]


# --- Sharpe ratio statistics -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class SharpeMoments:
    sharpe: float  # per period
    skew: float
    kurtosis: float  # raw: 3 for a normal distribution
    observations: int


def moments(daily_returns: np.ndarray) -> SharpeMoments:
    r = np.asarray(daily_returns, dtype=np.float64)
    if len(r) < 3:
        raise ValueError("need at least three returns")
    mu, sd = float(r.mean()), float(r.std(ddof=1))
    z = (r - mu) / float(r.std(ddof=0)) if r.std(ddof=0) > 0 else np.zeros_like(r)
    return SharpeMoments(
        sharpe=mu / sd if sd > 1e-12 else 0.0,
        skew=float(np.mean(z**3)),
        kurtosis=float(np.mean(z**4)) if r.std(ddof=0) > 0 else 3.0,
        observations=len(r),
    )


def probabilistic_sharpe(
    sharpe: float, observations: int, skew: float, kurtosis: float, benchmark: float = 0.0
) -> float:
    """P(true SR > benchmark), all per period, ``kurtosis`` raw."""
    var = 1.0 - skew * sharpe + (kurtosis - 1.0) / 4.0 * sharpe**2
    if var <= 0 or observations < 2:
        raise ValueError("moments give a non-positive variance; check the inputs")
    return _N.cdf((sharpe - benchmark) * math.sqrt(observations - 1) / math.sqrt(var))


def expected_max_sharpe(n_trials: int, sharpe_variance: float) -> float:
    """SR0: the highest per-period Sharpe expected from ``n_trials`` skill-less trials."""
    if n_trials < 1 or sharpe_variance < 0:
        raise ValueError("need n_trials >= 1 and a non-negative variance")
    if n_trials == 1:
        return 0.0  # nothing was selected
    z1 = _N.inv_cdf(1.0 - 1.0 / n_trials)
    z2 = _N.inv_cdf(1.0 - 1.0 / (n_trials * math.e))
    return math.sqrt(sharpe_variance) * ((1 - EULER_GAMMA) * z1 + EULER_GAMMA * z2)


@dataclass(frozen=True, slots=True)
class DeflatedSharpe:
    dsr: float
    sharpe: float  # per period
    benchmark: float  # SR0, per period
    n_trials: int
    sharpe_variance: float
    skew: float
    kurtosis: float
    observations: int


def deflated_sharpe(
    daily_returns: np.ndarray, n_trials: int, sharpe_variance: float
) -> DeflatedSharpe:
    """DSR of the selected trial. ``sharpe_variance`` is the variance of the
    per-period Sharpe ratios across the trials it was selected from."""
    m = moments(daily_returns)
    sr0 = expected_max_sharpe(n_trials, sharpe_variance)
    dsr = probabilistic_sharpe(m.sharpe, m.observations, m.skew, m.kurtosis, sr0)
    return DeflatedSharpe(
        dsr, m.sharpe, sr0, n_trials, sharpe_variance, m.skew, m.kurtosis, m.observations
    )


# --- PBO by CSCV -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PBOResult:
    pbo: float
    splits: int
    blocks: int
    trials: int
    logits: np.ndarray


def pbo_cscv(trial_returns: np.ndarray, blocks: int = 16) -> PBOResult:
    """``trial_returns``: one column per trial, one row per period (same dates).
    Performance on a set of blocks is the per-period Sharpe ratio. Rows that do
    not fill a whole block are dropped from the start (the oldest)."""
    m = np.asarray(trial_returns, dtype=np.float64)
    if m.ndim != 2 or m.shape[1] < 2:
        raise ValueError("need a periods x trials matrix with at least two trials")
    if blocks < 2 or blocks % 2:
        raise ValueError("blocks must be even and >= 2")
    t, n = m.shape
    size = t // blocks
    if size < 2:
        raise ValueError("too few periods for that many blocks")
    m = m[t - size * blocks :].reshape(blocks, size, n)
    s1, s2 = m.sum(axis=1), (m**2).sum(axis=1)  # per block and trial
    logits = []
    for chosen in itertools.combinations(range(blocks), blocks // 2):
        mask = np.zeros(blocks, dtype=bool)
        mask[list(chosen)] = True
        is_perf, oos_perf = _sharpe(s1[mask], s2[mask], size), _sharpe(s1[~mask], s2[~mask], size)
        best = int(np.argmax(is_perf))
        # rank 1 = worst; ties share the average rank
        below = np.sum(oos_perf < oos_perf[best])
        equal = np.sum(oos_perf == oos_perf[best])
        omega = (below + (equal + 1) / 2) / (n + 1)
        logits.append(math.log(omega / (1 - omega)))
    lam = np.array(logits)
    return PBOResult(float(np.mean(lam <= 0)), len(lam), blocks, n, lam)


def _sharpe(s1: np.ndarray, s2: np.ndarray, size: int) -> np.ndarray:
    k = s1.shape[0] * size
    mean = s1.sum(axis=0) / k
    var = (s2.sum(axis=0) - k * mean**2) / (k - 1)
    sd = np.sqrt(np.maximum(var, 0.0))
    out: np.ndarray = np.where(sd > 1e-12, mean / np.where(sd > 1e-12, sd, 1.0), 0.0)
    return out


# --- walk-forward efficiency ------------------------------------------------------


def annualised_mean(daily_returns: np.ndarray) -> float:
    return float(np.mean(daily_returns)) * 252


def walk_forward_efficiency(in_sample: list[float], out_of_sample: list[float]) -> float | None:
    """Mean annualised OOS return over mean annualised IS return, across folds."""
    if len(in_sample) != len(out_of_sample) or not in_sample:
        raise ValueError("need one in-sample and one out-of-sample value per fold")
    mean_is = float(np.mean(in_sample))
    if mean_is <= 0:
        return None
    return float(np.mean(out_of_sample)) / mean_is
