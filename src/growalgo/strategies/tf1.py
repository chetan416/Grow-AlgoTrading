"""TF-1: Donchian trend following (STRATEGY_SPECIFICATIONS §2).

Entry at the close of ``t``: universe, regime on, ``adj_close > previous N-day
high``, and not a locked bar. Buy at the next open. Ranked by
``(adj_close - channel) / ATR20``.

Exit at the close of ``t`` (sell at the next open), any of:

- trailing stop: ``adj_close < highest adj_close since entry - k_stop x ATR20(t)``;
- out of the universe for 5 consecutive sessions since entry.

Hold-time data problems (SPEC §1.1 and ADR-0012): with no bar, or with an
unresolved corporate action since the signal, the price stop is not evaluated
that day (``Unchecked``) and the universe rule is left to end the position.
ATR for the stop is carried forward over gaps so a data gap never disables it.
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

N_GRID = (20, 55, 100)
K_STOP_GRID = (2.5, 3.0, 3.5)
UNIVERSE_EXIT_DAYS = 5


class TF1Params(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    n_breakout: int = 55
    k_stop: float = 3.0

    @field_validator("n_breakout")
    @classmethod
    def _n(cls, v: int) -> int:
        check_grid("n_breakout", v, N_GRID)
        return v

    @field_validator("k_stop")
    @classmethod
    def _k(cls, v: float) -> float:
        return check_grid("k_stop", v, K_STOP_GRID)


class TF1Config(StrategyConfig):
    strategy_id: Literal["tf1"] = "tf1"
    params: TF1Params = TF1Params()


class TF1(Strategy):
    strategy_id: ClassVar[str] = "tf1"
    slippage_bps_per_side: ClassVar[float] = 10.0

    def __init__(self, config: TF1Config, md: MarketData, rules: SharedRules = SPEC_RULES) -> None:
        super().__init__(config, md, rules)
        p = config.params
        self.params = p
        self.atr, self.atr_pct = atr_pct(md, rules)
        self.atr_held = ffill(self.atr)
        self.channel = k.lag(k.rolling_max(md.adj_high, p.n_breakout), 1)
        self.universe = universe(md, rules)
        self.regime = regime(md, rules)
        with np.errstate(invalid="ignore", divide="ignore"):
            self.score = (md.adj_close - self.channel) / self.atr
            breakout = md.adj_close > self.channel
        self.signal = (
            self.universe
            & self.regime.on[:, None]
            & breakout
            & ~locked_bars(md)
            & np.isfinite(self.atr_pct)
            & np.isfinite(self.score)
        )

    def entries(self, t: int) -> list[EntryCandidate]:
        md = self.md
        rows = np.flatnonzero(self.signal[t])
        out = [
            EntryCandidate(
                identity=self.identity,
                symbol=str(md.symbols[j]),
                signal_date=md.dates[t],
                score=float(self.score[t, j]),
                stop_pct=self.params.k_stop * float(self.atr_pct[t, j]),
                ref_price=float(md.close[t, j]),
                day_volume=float(md.volume[t, j]),
            )
            for j in rows
        ]
        return sorted(out, key=lambda c: (-c.score, c.symbol))

    def check_exit(self, position: OpenPosition, t: int) -> ExitCheck:
        j, s, e = self._position_rows(position, t)
        reasons: list[ExitReason] = []
        first = t - UNIVERSE_EXIT_DAYS + 1
        if first >= e and not self.universe[first : t + 1, j].any():
            reasons.append(ExitReason.LEFT_UNIVERSE)
        unchecked = self._unchecked(j, s, t)
        if unchecked is None:
            highest = float(np.nanmax(self.md.adj_close[e : t + 1, j]))
            stop = highest - self.params.k_stop * float(self.atr_held[t, j])
            if float(self.md.adj_close[t, j]) < stop:
                reasons.insert(0, ExitReason.TRAILING_STOP)
        if reasons:
            return self._exit(position.symbol, t, reasons)
        return ExitCheck(unchecked=unchecked)

    def _unchecked(self, j: int, s: int, t: int) -> Unchecked | None:
        if np.isnan(self.md.adj_close[t, j]):
            return Unchecked.NO_BAR
        if self.md.ca_review[s : t + 1, j].any():
            return Unchecked.CA_REVIEW
        if np.isnan(self.atr_held[t, j]):
            return Unchecked.NO_ATR
        return None
