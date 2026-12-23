"""Rules shared by every strategy: universe, regime filter, locked bars (SPEC §1).

All functions are causal: the value for row ``t`` uses rows ``<= t`` only. They
are fixed conventions chosen before any data was seen (STRATEGY_SPECIFICATIONS
§0); none of them is a tuning parameter. ``SharedRules`` exists so tests can
build tiny scenarios, not so the rules can be loosened in production: the
strategy configs do not expose it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from growalgo.features import kernels as k
from growalgo.strategies.market import BOOL, F64, MarketData


@dataclass(frozen=True, slots=True)
class SharedRules:
    min_history_bars: int = 260
    turnover_window: int = 20
    min_median_turnover_inr: float = 1e8  # Rs 10 crore
    min_close_inr: float = 50.0
    ca_review_lookback: int = 260
    regime_sma: int = 200
    min_index_members: int = 20  # data-quality guard for the universe index
    atr_window: int = 20
    # Policy P1/P6 (ADR-0013): exchange surveillance lists are required. Only a
    # historical backtest without point-in-time lists may set False, and must
    # report it as a known bias.
    require_surveillance: bool = True

    def __post_init__(self) -> None:
        for name in ("min_history_bars", "turnover_window", "ca_review_lookback", "regime_sma"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be >= 1")
        if self.min_index_members < 1:
            raise ValueError("min_index_members must be >= 1")


SPEC_RULES = SharedRules()


def ffill(x: F64) -> F64:
    """Carry the last valid value forward along time (causal). Leading NaN stay NaN."""
    a = np.asarray(x, dtype=np.float64)
    idx = np.where(~np.isnan(a), np.arange(a.shape[0]).reshape(-1, *([1] * (a.ndim - 1))), 0)
    np.maximum.accumulate(idx, axis=0, out=idx)
    out: F64 = np.take_along_axis(a, idx, axis=0)
    return out


def locked_bars(md: MarketData) -> BOOL:
    """``open = high = low = close``: proxy for a stock locked at its circuit limit."""
    out: BOOL = (md.open == md.high) & (md.high == md.low) & (md.low == md.close)
    return out


def _liquid_and_priced(md: MarketData, rules: SharedRules) -> BOOL:
    median_turnover = k.rolling_median(md.turnover, rules.turnover_window)
    with np.errstate(invalid="ignore"):
        out: BOOL = (median_turnover >= rules.min_median_turnover_inr) & (
            md.close >= rules.min_close_inr
        )
    return out


class SurveillanceUnavailableError(ValueError):
    """Surveillance lists are required but the panel has none."""


def universe(md: MarketData, rules: SharedRules = SPEC_RULES) -> BOOL:
    """SPEC §1.1 at each row: EQ bar, history, liquidity, price, no ``ca_review``,
    not on an exchange surveillance list (ADR-0013).

    A missing day inside the 20-day turnover window makes the median NaN, so the
    stock is out until it has 20 consecutive bars again: conservative by design.
    """
    history = k.valid_count(md.adj_close) >= rules.min_history_bars
    review = k.rolling_max(md.ca_review.astype(np.float64), rules.ca_review_lookback)
    no_review = review == 0.0  # NaN (not enough rows yet) compares False
    out: BOOL = md.present & history & _liquid_and_priced(md, rules) & no_review
    if md.surveillance is not None:
        out &= ~md.surveillance
    elif rules.require_surveillance:
        raise SurveillanceUnavailableError(
            "no surveillance lists in the panel; only a historical backtest may run without"
            " them (SharedRules(require_surveillance=False)), reported as a known bias"
        )
    return out


@dataclass(frozen=True, slots=True)
class Regime:
    level: F64  # equal-weight universe index, starts at 1.0
    members: F64  # stocks whose return entered the index that day
    sma: F64
    on: BOOL  # new entries allowed (index above its SMA, enough members)


def regime(md: MarketData, rules: SharedRules = SPEC_RULES) -> Regime:
    """SPEC §1.2: equal-weight index of universe returns; entries only above its SMA.

    The return of day ``t`` counts for a stock that was liquid and priced at the
    close of ``t-1`` (investable then) and has clean bars on ``t-1`` and ``t``.
    The 260-bar history rule is not applied to index members: it exists for
    feature warm-up, not for measuring the market, and applying it would delay
    the first signal by a further 260 days.
    """
    r = k.simple_returns(md.adj_close)
    eligible_prev = k.lag(_liquid_and_priced(md, rules).astype(np.float64), 1) == 1.0
    clean = ~md.ca_review & ~np.roll(md.ca_review, 1, axis=0)
    member = eligible_prev & clean & ~np.isnan(r)
    member[0] = False
    count = member.sum(axis=1).astype(np.float64)
    total = np.where(member, r, 0.0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(count > 0, total / np.maximum(count, 1.0), 0.0)
    level = np.cumprod(1.0 + mean)
    sma = k.sma(level, rules.regime_sma)
    enough = k.rolling_min(count, rules.regime_sma) >= rules.min_index_members
    on: BOOL = (level > sma) & enough
    return Regime(level, count, sma, on)


def atr_pct(md: MarketData, rules: SharedRules = SPEC_RULES) -> tuple[F64, F64]:
    """(ATR on adjusted prices, ATR / adjusted close). The ratio is scale-invariant."""
    a = k.atr(md.adj_high, md.adj_low, md.adj_close, rules.atr_window)
    with np.errstate(invalid="ignore", divide="ignore"):
        pct = a / md.adj_close
    pct[~np.isfinite(pct) | (pct <= 0)] = np.nan
    return a, pct


def next_open(md: MarketData, symbol: str, t: int) -> tuple[int, float] | None:
    """Row and raw open of the first bar after row ``t``: where a signal at ``t`` fills.

    Fills happen at that open whatever the stop level was: a gap through a stop
    is filled at the gap price, never at the stop (SPEC §1.4).
    """
    j = md.symbol_index(symbol)
    after = np.flatnonzero(~np.isnan(md.open[t + 1 :, j]))
    if len(after) == 0:
        return None
    row = t + 1 + int(after[0])
    return row, float(md.open[row, j])
