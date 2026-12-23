"""VB-1: volatility squeeze breakout (STRATEGY_SPECIFICATIONS §3).

Entry at the close of ``t``: universe, regime on, not a locked bar, and

- compression on ``t-1``: ``pct_rank(atr_pct, 120) <= q``;
- breakout on ``t``: ``adj_close > EMA20 + k_band x ATR20``;
- volume: ``volume_zscore(adj_volume, 20) >= 1.0`` (adjusted volume, so a split
  is not mistaken for a volume spike).

Buy at the next open with a limit of ``raw close x (1 + atr_pct)``: an open more
than 1 ATR above the signal close is not chased. Ranked by volume z-score.
Sizing stop distance: ``2 x max(atr_pct, 1.5 %)`` (volatility floor).

Exit at the close of ``t`` (sell at the next open), any of:

- trailing stop: ``adj_close < highest adj_close since entry - 2 x ATR20(signal day)``;
- time stop: the position has been held for ``t_max`` sessions;
- ``adj_close < EMA20``.

The time stop needs no price, so it fires even on a day without a bar. Price
exits are skipped (``Unchecked``) on a missing bar or after an unresolved
corporate action; the time stop bounds how long that can last.
"""

from __future__ import annotations

from typing import ClassVar, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, field_validator

from growalgo.features import kernels as k
from growalgo.strategies.base import (
    EntryCandidate,
    ExitCheck,
    ExitReason,
    OpenPosition,
    Strategy,
    StrategyConfig,
    Unchecked,
    check_grid,
)
from growalgo.strategies.common import (
    SPEC_RULES,
    SharedRules,
    atr_pct,
    ffill,
    locked_bars,
    regime,
    universe,
)
from growalgo.strategies.market import MarketData

Q_GRID = (0.1, 0.2, 0.3)
K_BAND_GRID = (1.5, 2.0)
T_MAX_GRID = (10, 20)

# Fixed conventions (SPEC §3), not parameters.
EMA_WINDOW = 20
PERCENTILE_WINDOW = 120
MIN_VOLUME_Z = 1.0
VOL_FLOOR = 0.015
STOP_ATR = 2.0
GAP_ATR = 1.0


class VB1Params(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    q: float = 0.2
    k_band: float = 2.0
    t_max: int = 20

    @field_validator("q")
    @classmethod
    def _q(cls, v: float) -> float:
        return check_grid("q", v, Q_GRID)

    @field_validator("k_band")
    @classmethod
    def _k(cls, v: float) -> float:
        return check_grid("k_band", v, K_BAND_GRID)

    @field_validator("t_max")
    @classmethod
    def _t(cls, v: int) -> int:
        check_grid("t_max", v, T_MAX_GRID)
        return v


class VB1Config(StrategyConfig):
    strategy_id: Literal["vb1"] = "vb1"
    params: VB1Params = VB1Params()


class VB1(Strategy):
    strategy_id: ClassVar[str] = "vb1"
    slippage_bps_per_side: ClassVar[float] = 20.0

    def __init__(self, config: VB1Config, md: MarketData, rules: SharedRules = SPEC_RULES) -> None:
        super().__init__(config, md, rules)
        p = config.params
        self.params = p
        self.atr, self.atr_pct = atr_pct(md, rules)
        self.ema = k.ema(md.adj_close, EMA_WINDOW)
        self.ema_held = ffill(self.ema)
        self.band = self.ema + p.k_band * self.atr
        self.pct_rank = k.rolling_percentile(self.atr_pct, PERCENTILE_WINDOW)
        self.volume_z = k.volume_zscore(md.adj_volume, 20)
        self.universe = universe(md, rules)
        self.regime = regime(md, rules)
        with np.errstate(invalid="ignore"):
            compressed = k.lag(self.pct_rank, 1) <= p.q
            breakout = md.adj_close > self.band
            loud = self.volume_z >= MIN_VOLUME_Z
        self.signal = (
            self.universe
            & self.regime.on[:, None]
            & compressed
            & breakout
            & loud
            & ~locked_bars(md)
            & np.isfinite(self.atr_pct)
        )

    def entries(self, t: int) -> list[EntryCandidate]:
        md = self.md
        out = []
        for j in np.flatnonzero(self.signal[t]):
            pct = float(self.atr_pct[t, j])
            close = float(md.close[t, j])
            out.append(
                EntryCandidate(
                    identity=self.identity,
                    symbol=str(md.symbols[j]),
                    signal_date=md.dates[t],
                    score=float(self.volume_z[t, j]),
                    stop_pct=STOP_ATR * max(pct, VOL_FLOOR),
                    ref_price=close,
                    day_volume=float(md.volume[t, j]),
                    max_entry_price=close * (1.0 + GAP_ATR * pct),
                )
            )
        return sorted(out, key=lambda c: (-c.score, c.symbol))

    def check_exit(self, position: OpenPosition, t: int) -> ExitCheck:
        j, s, e = self._position_rows(position, t)
        reasons: list[ExitReason] = []
        unchecked = self._unchecked(j, s, t)
        if unchecked is None:
            close = float(self.md.adj_close[t, j])
            highest = float(np.nanmax(self.md.adj_close[e : t + 1, j]))
            if close < highest - STOP_ATR * float(self.atr[s, j]):
                reasons.append(ExitReason.TRAILING_STOP)
            if close < float(self.ema_held[t, j]):
                reasons.append(ExitReason.BELOW_EMA)
        if t - e + 1 >= self.params.t_max:
            reasons.append(ExitReason.TIME_STOP)
        if reasons:
            return self._exit(position.symbol, t, reasons)
        return ExitCheck(unchecked=unchecked)

    def _unchecked(self, j: int, s: int, t: int) -> Unchecked | None:
        if np.isnan(self.md.adj_close[t, j]):
            return Unchecked.NO_BAR
        if self.md.ca_review[s : t + 1, j].any():
            return Unchecked.CA_REVIEW
        if np.isnan(self.atr[s, j]) or np.isnan(self.ema_held[t, j]):
            return Unchecked.NO_ATR
        return None
