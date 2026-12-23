"""Performance metrics (M8_PLAN §3.3, T-38). Pure functions over arrays.

Definitions follow G10 §4, spot-checked in RESEARCH_INVENTORY (G10 row):

- ``r_t = E_t / E_{t-1} - 1`` on the equity series given (pass net equity for
  net metrics and gross equity for gross metrics: the caller decides, and the
  report always shows both);
- annualisation ``A = 252`` sessions;
- the risk-free rate is an explicit argument, recorded with the result. The
  default is 0, which is a stated convention, not a market assumption;
- Sharpe uses the sample standard deviation (``ddof = 1``); Sortino's
  denominator is ``sqrt(mean(min(0, r - tau)^2))`` over every period;
- drawdown is measured from the running peak; duration counts sessions spent
  below a previous peak.

A ratio whose denominator is zero (no losing trade, no volatility, no drawdown)
is ``None``: undefined, never infinite and never a made-up number. Small
samples are not flagged here; the report shows the trade count next to every
trade statistic so the reader can judge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

A = 252  # sessions per year (G10 §4)
TINY = 1e-12


def returns(equity: np.ndarray) -> np.ndarray:
    e = np.asarray(equity, dtype=np.float64)
    if e.ndim != 1 or len(e) < 2:
        raise ValueError("need an equity series of at least two values")
    if not np.all(np.isfinite(e)) or np.any(e <= 0):
        raise ValueError("equity must be finite and positive")
    return e[1:] / e[:-1] - 1.0


def daily_rate(rf_annual: float) -> float:
    return float((1.0 + rf_annual) ** (1.0 / A) - 1.0)


@dataclass(frozen=True, slots=True)
class Drawdown:
    series: np.ndarray  # DD_t in [0, 1)
    max: float
    max_duration: int  # longest run of sessions below a previous peak
    peak_index: int  # where the deepest drawdown started
    trough_index: int


def drawdown(equity: np.ndarray) -> Drawdown:
    e = np.asarray(equity, dtype=np.float64)
    peak = np.maximum.accumulate(e)
    dd = (peak - e) / peak
    trough = int(np.argmax(dd))
    start = int(np.argmax(e[: trough + 1])) if trough else 0
    longest = run = 0
    for under in dd > 1e-12:
        run = run + 1 if under else 0
        longest = max(longest, run)
    return Drawdown(dd, float(dd.max()), longest, start, trough)


@dataclass(frozen=True, slots=True)
class ReturnStats:
    sessions: int  # number of returns T
    total_return: float
    cagr: float
    ann_volatility: float
    sharpe: float | None
    sortino: float | None
    max_drawdown: float
    max_drawdown_sessions: int
    calmar: float | None
    rf_annual: float


def return_stats(equity: np.ndarray, *, rf_annual: float = 0.0, tau: float = 0.0) -> ReturnStats:
    r = returns(equity)
    e = np.asarray(equity, dtype=np.float64)
    t = len(r)
    excess = r - daily_rate(rf_annual)
    sd = float(np.std(excess, ddof=1)) if t > 1 else 0.0
    # Rounding leaves ~1e-15 of "volatility" in a perfectly steady series: below
    # TINY the ratio is undefined, not astronomically large.
    sharpe = float(np.mean(excess)) / sd * math.sqrt(A) if sd > TINY else None
    down = math.sqrt(float(np.mean(np.minimum(0.0, r - tau) ** 2)))
    sortino = float(np.mean(r - tau)) / down * math.sqrt(A) if down > TINY else None
    growth = float(e[-1] / e[0])
    cagr = growth ** (A / t) - 1.0
    dd = drawdown(e)
    return ReturnStats(
        sessions=t,
        total_return=growth - 1.0,
        cagr=cagr,
        ann_volatility=float(np.std(r, ddof=1)) * math.sqrt(A) if t > 1 else 0.0,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=dd.max,
        max_drawdown_sessions=dd.max_duration,
        calmar=cagr / dd.max if dd.max > 0 else None,
        rf_annual=rf_annual,
    )


@dataclass(frozen=True, slots=True)
class TradeStats:
    """Per closed trade P&L ``P_k`` (pass net for net, gross for gross). A trade with
    ``P_k = 0`` is neither a win nor a loss but counts in ``count``."""

    count: int
    win_rate: float | None
    avg_win: float | None
    avg_loss: float | None  # positive number
    payoff_ratio: float | None  # avg_win / avg_loss
    profit_factor: float | None
    expectancy: float | None  # mean P_k (equals p*W - (1-p)*L, G10 §4.9)
    tail_loss_p99: float | None  # loss at the 1st percentile of P_k, positive; None if not a loss
    total: float


def trade_stats(pnl: np.ndarray) -> TradeStats:
    p = np.asarray(pnl, dtype=np.float64)
    k = len(p)
    if k == 0:
        return TradeStats(0, None, None, None, None, None, None, None, 0.0)
    wins, losses = p[p > 0], -p[p < 0]
    avg_win = float(wins.mean()) if len(wins) else None
    avg_loss = float(losses.mean()) if len(losses) else None
    q = float(np.quantile(p, 0.01))
    return TradeStats(
        count=k,
        win_rate=len(wins) / k,
        avg_win=avg_win,
        avg_loss=avg_loss,
        payoff_ratio=avg_win / avg_loss if avg_win is not None and avg_loss else None,
        profit_factor=float(wins.sum() / losses.sum()) if len(losses) else None,
        expectancy=float(p.mean()),
        tail_loss_p99=-q if q < 0 else None,
        total=float(p.sum()),
    )


def min_payoff_ratio(win_rate: float, avg_loss: float, avg_cost: float) -> float:
    """G10 §5: the payoff ratio below which expectancy is negative at this win rate."""
    if not 0 < win_rate <= 1 or avg_loss <= 0:
        raise ValueError("need 0 < win_rate <= 1 and a positive average loss")
    return (1 - win_rate) / win_rate + avg_cost / (win_rate * avg_loss)


def turnover(traded: np.ndarray, equity: np.ndarray) -> float:
    """Annualised: ``A/T * sum_t traded_t / E_{t-1}`` (G10 §4.10). ``traded[0]`` is
    ignored: there is no previous close to measure it against."""
    tr, e = np.asarray(traded, dtype=np.float64), np.asarray(equity, dtype=np.float64)
    t = len(e) - 1
    if t < 1:
        raise ValueError("need at least two sessions")
    return A / t * float(np.sum(tr[1:] / e[:-1]))


def exposure(market_value: np.ndarray, equity: np.ndarray) -> tuple[float, float]:
    """(share of sessions with any position, average market value / equity) at closes."""
    mv, e = np.asarray(market_value, dtype=np.float64), np.asarray(equity, dtype=np.float64)
    return float(np.mean(mv > 1e-9)), float(np.mean(mv / e))


def correlation(a: np.ndarray, b: np.ndarray) -> float | None:
    """Pearson correlation; None with fewer than three points or a constant series."""
    x, y = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    if len(x) < 3 or np.std(x) <= TINY or np.std(y) <= TINY:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def ruin_binomial(edge: float, risk_fraction: float, ruin: float) -> float:
    """G10 §4.12 analytical approximation for symmetric 1R trades:
    ``((1 - e) / (1 + e)) ** (ruin / f)``, and 1 when there is no edge."""
    if not 0 < risk_fraction < 1 or not 0 < ruin <= 1:
        raise ValueError("risk_fraction and ruin must be fractions")
    if edge <= 0:
        return 1.0
    if edge >= 1:
        return 0.0
    return float(((1 - edge) / (1 + edge)) ** (ruin / risk_fraction))


@dataclass(frozen=True, slots=True)
class RuinEstimate:
    """Share of bootstrap paths that hit a drawdown, by threshold. Simulated."""

    thresholds: tuple[float, ...]
    from_start: tuple[float, ...]  # P(min E <= (1 - D) E_0), G10's definition
    from_peak: tuple[float, ...]  # P(max drawdown from running peak >= D)
    paths: int
    block: int
    horizon: int
    seed: int


def ruin_bootstrap(  # noqa: PLR0913 - every knob is recorded in the result
    daily_returns: np.ndarray,
    *,
    thresholds: tuple[float, ...] = (0.12, 0.25, 0.50),
    paths: int = 10_000,
    block: int = 20,
    horizon: int | None = None,
    seed: int = 0,
) -> RuinEstimate:
    """Circular block bootstrap of daily returns (blocks keep short-range
    autocorrelation, G10 §4.12). Daily portfolio returns are used rather than
    trade returns because positions overlap. Paths are built 1,000 at a time so
    memory stays at a few tens of MB."""
    r = np.asarray(daily_returns, dtype=np.float64)
    n = len(r)
    if n < block or block < 1:
        raise ValueError("need at least one full block of returns")
    h = n if horizon is None else horizon
    rng = np.random.default_rng(seed)
    hit_start = np.zeros(len(thresholds))
    hit_peak = np.zeros(len(thresholds))
    blocks = math.ceil(h / block)
    offsets = np.arange(block)
    log_r = np.log1p(r)
    done = 0
    while done < paths:
        m = min(1_000, paths - done)
        starts = rng.integers(0, n, size=(m, blocks))
        idx = ((starts[:, :, None] + offsets) % n).reshape(m, -1)[:, :h]
        level = np.exp(np.cumsum(log_r[idx], axis=1))  # equity / E_0
        low = np.minimum(level.min(axis=1), 1.0)
        peak = np.maximum(np.maximum.accumulate(level, axis=1), 1.0)
        worst_dd = (1.0 - level / peak).max(axis=1)
        for i, d in enumerate(thresholds):
            hit_start[i] += np.count_nonzero(low <= 1.0 - d)
            hit_peak[i] += np.count_nonzero(worst_dd >= d)
        done += m
    return RuinEstimate(
        thresholds=thresholds,
        from_start=tuple(float(x / paths) for x in hit_start),
        from_peak=tuple(float(x / paths) for x in hit_peak),
        paths=paths,
        block=block,
        horizon=h,
        seed=seed,
    )
