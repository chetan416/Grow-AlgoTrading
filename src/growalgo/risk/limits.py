"""Risk limits: one file, loaded once, never changed at run time (M9_PLAN §6).

``config/risk_limits.json`` holds a PAPER and a LIVE section. Every limit is a
fraction of equity or a count, so no capital amount is assumed. The file's
SHA-256 (``version hash``) is recorded with every risk decision.

Load-time checks (fail closed, the process does not start):

- every value inside its sane range, soft drawdown below hard;
- **LIVE may not be looser than PAPER** on any limit, and may not enable a
  strategy that PAPER disables;
- RESEARCH (which covers backtests) uses the PAPER limits.

There is deliberately no setter, no API and no command that changes a limit.
"""

from __future__ import annotations

import hashlib
import json
from datetime import time
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from growalgo.domain.modes import TradingMode


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StrategyLimit(_Frozen):
    enabled: bool
    max_positions: int = Field(ge=0)
    max_exposure: float = Field(ge=0, le=1)


class RiskLimits(_Frozen):
    max_position_weight: float = Field(gt=0, le=1)
    max_risk_per_trade: float = Field(gt=0, le=0.05)
    min_cash_fraction: float = Field(ge=0, lt=1)
    max_positions: int = Field(ge=0)
    daily_loss_limit: float = Field(gt=0, lt=1)
    daily_loss_clears_next_session: bool
    drawdown_soft: float = Field(gt=0, lt=1)
    drawdown_soft_size_factor: float = Field(gt=0, le=1)
    drawdown_hard: float = Field(gt=0, lt=1)
    max_entries_per_strategy_per_day: int = Field(ge=0)
    max_entries_per_day: int = Field(ge=0)
    max_limit_deviation: float = Field(gt=0, le=0.5)
    approval_ttl_seconds: int = Field(gt=0, le=600)
    order_window_ist: tuple[time, time]
    strategies: dict[str, StrategyLimit]

    @field_validator("order_window_ist", mode="before")
    @classmethod
    def _times(cls, v: object) -> object:
        if isinstance(v, list | tuple) and all(isinstance(x, str) for x in v):
            return tuple(time.fromisoformat(x) for x in v)
        return v

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.drawdown_soft >= self.drawdown_hard:
            raise ValueError("drawdown_soft must be below drawdown_hard")
        start, end = self.order_window_ist
        if start >= end:
            raise ValueError("order window must start before it ends")
        if self.max_entries_per_strategy_per_day > self.max_entries_per_day:
            raise ValueError("per-strategy entry cap cannot exceed the total cap")
        return self


# Direction of "stricter" for each limit: "max" means a lower value is stricter.
_STRICTER_IS_LOWER = (
    "max_position_weight",
    "max_risk_per_trade",
    "max_positions",
    "daily_loss_limit",
    "drawdown_soft",
    "drawdown_soft_size_factor",
    "drawdown_hard",
    "max_entries_per_strategy_per_day",
    "max_entries_per_day",
    "max_limit_deviation",
    "approval_ttl_seconds",
)
_STRICTER_IS_HIGHER = ("min_cash_fraction",)


def looser_than(candidate: RiskLimits, reference: RiskLimits) -> list[str]:
    """Every way ``candidate`` is looser than ``reference``; empty if it is not."""
    out = [
        f"{name}: {getattr(candidate, name)} > {getattr(reference, name)}"
        for name in _STRICTER_IS_LOWER
        if getattr(candidate, name) > getattr(reference, name)
    ]
    out += [
        f"{name}: {getattr(candidate, name)} < {getattr(reference, name)}"
        for name in _STRICTER_IS_HIGHER
        if getattr(candidate, name) < getattr(reference, name)
    ]
    if candidate.daily_loss_clears_next_session and not reference.daily_loss_clears_next_session:
        out.append("daily_loss_clears_next_session: automatic where the reference is manual")
    c_start, c_end = candidate.order_window_ist
    r_start, r_end = reference.order_window_ist
    if c_start < r_start or c_end > r_end:
        out.append("order_window_ist: wider than the reference")
    for sid, lim in candidate.strategies.items():
        ref = reference.strategies.get(sid)
        if ref is None:
            if lim.enabled:
                out.append(f"strategies.{sid}: enabled but absent from the reference")
            continue
        if lim.enabled and not ref.enabled:
            out.append(f"strategies.{sid}: enabled where the reference disables it")
        if lim.max_positions > ref.max_positions:
            out.append(f"strategies.{sid}.max_positions: {lim.max_positions} > {ref.max_positions}")
        if lim.max_exposure > ref.max_exposure:
            out.append(f"strategies.{sid}.max_exposure: {lim.max_exposure} > {ref.max_exposure}")
    return out


class RiskConfig(_Frozen):
    version: str
    approved: str
    sources: dict[str, str]
    modes: dict[TradingMode, RiskLimits]

    @model_validator(mode="after")
    def _modes(self) -> Self:
        if set(self.modes) != {TradingMode.PAPER, TradingMode.LIVE}:
            raise ValueError("risk limits need exactly a PAPER and a LIVE section")
        problems = looser_than(self.modes[TradingMode.LIVE], self.modes[TradingMode.PAPER])
        if problems:
            raise ValueError("LIVE limits are looser than PAPER: " + "; ".join(problems))
        missing = set(RiskLimits.model_fields) - set(self.sources) - {"strategies"}
        missing.discard("daily_loss_clears_next_session")
        missing.discard("drawdown_soft_size_factor")
        if missing:
            raise ValueError(f"limits without a recorded source: {sorted(missing)}")
        return self

    def for_mode(self, mode: TradingMode) -> RiskLimits:
        """RESEARCH (backtests) uses PAPER limits."""
        return self.modes[TradingMode.LIVE if mode is TradingMode.LIVE else TradingMode.PAPER]


def load_risk_config(path: Path) -> tuple[RiskConfig, str]:
    """Parse and validate the file; return it with the SHA-256 of its bytes."""
    raw = path.read_bytes()
    config = RiskConfig.model_validate(json.loads(raw))
    return config, hashlib.sha256(raw).hexdigest()[:16]
