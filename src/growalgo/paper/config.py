"""Paper trading configuration (M10_PLAN D3, ADR-0014).

``config/paper.json`` names the files paper trading runs on and the schedule.
Paper capital is the owner's number: ``null`` means "not set", and P2 refuses
to start (:func:`PaperSetup.require_capital`). Nothing here assumes an amount.

The loader also refuses an allocator configured looser than the PAPER risk
limits: risk would then reject sized orders every day, which is a setup error
to report at start, not a stream of daily rejections.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from growalgo.backtest.costs import CostSchedule
from growalgo.domain.modes import TradingMode
from growalgo.portfolio.allocation import AllocationPolicy
from growalgo.risk.limits import RiskConfig, RiskLimits, load_risk_config
from growalgo.strategies.base import StrategyConfig
from growalgo.strategies.registry import load_config


class PaperNotConfiguredError(RuntimeError):
    """A required owner setting is missing; paper trading does not start."""


def _hhmm(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not HH:MM") from exc


class Schedule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    evening: tuple[str, ...] = Field(min_length=1)
    morning: str
    submit_by: str

    @field_validator("evening")
    @classmethod
    def _evening(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        for x in v:
            _hhmm(x)
        return v

    @model_validator(mode="after")
    def _order(self) -> Schedule:
        if not _hhmm(self.morning) < _hhmm(self.submit_by) <= time(9, 15):
            raise ValueError("morning run must start before submit_by, and submit_by <= 09:15")
        return self

    @property
    def morning_at(self) -> time:
        return _hhmm(self.morning)

    @property
    def submit_deadline(self) -> time:
        return _hhmm(self.submit_by)


class PaperFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str
    capital_inr: float | None = Field(default=None, gt=0)
    capital_note: str = ""
    strategies: tuple[str, ...] = Field(min_length=1)
    allocation: str
    risk_limits: str
    costs: str
    panel_calendar_days: int = Field(ge=400, le=4000)  # >= 260 sessions plus margin
    schedule_ist: Schedule


@dataclass(frozen=True, slots=True)
class PaperSetup:
    file: PaperFile
    strategies: tuple[StrategyConfig, ...]
    policy: AllocationPolicy
    risk: RiskConfig
    risk_hash: str
    limits: RiskLimits  # the PAPER section
    costs: CostSchedule
    cost_version: str

    def require_capital(self) -> float:
        if self.file.capital_inr is None:
            raise PaperNotConfiguredError(
                "paper capital is not set: write capital_inr in config/paper.json"
                " (an owner decision, M10_PLAN D3)"
            )
        return self.file.capital_inr


def allocator_looser_than_risk(policy: AllocationPolicy, limits: RiskLimits) -> list[str]:
    """Every way the allocator would size past what risk will approve."""
    out = []
    if policy.max_weight > limits.max_position_weight:
        out.append(f"max_weight {policy.max_weight} > risk {limits.max_position_weight}")
    if policy.risk_per_trade > limits.max_risk_per_trade:
        out.append(f"risk_per_trade {policy.risk_per_trade} > risk {limits.max_risk_per_trade}")
    if policy.min_cash_fraction < limits.min_cash_fraction:
        out.append(
            f"min_cash_fraction {policy.min_cash_fraction} < risk {limits.min_cash_fraction}"
        )
    if policy.max_positions > limits.max_positions:
        out.append(f"max_positions {policy.max_positions} > risk {limits.max_positions}")
    for sid, budget in policy.budgets.items():
        lim = limits.strategies.get(sid)
        if lim is None or not lim.enabled:
            out.append(f"{sid}: not enabled in the PAPER risk limits")
            continue
        if budget.max_positions > lim.max_positions:
            out.append(f"{sid}: max_positions {budget.max_positions} > risk {lim.max_positions}")
        if budget.max_exposure > lim.max_exposure:
            out.append(f"{sid}: max_exposure {budget.max_exposure} > risk {lim.max_exposure}")
    return out


def load_paper_setup(root: Path, path: Path | None = None) -> PaperSetup:
    """Load ``config/paper.json`` and every file it names, relative to ``root``."""
    f = PaperFile.model_validate(
        json.loads((path or root / "config" / "paper.json").read_text(encoding="utf-8"))
    )
    strategies = tuple(load_config(root / p) for p in f.strategies)
    ids = [s.strategy_id for s in strategies]
    if len(set(ids)) != len(ids):
        raise ValueError(f"a strategy is listed twice: {ids}")
    policy = AllocationPolicy.from_dict(
        json.loads((root / f.allocation).read_text(encoding="utf-8"))
    )
    if set(policy.priority) != set(ids):
        raise ValueError(f"allocation priority {policy.priority} must list exactly {ids}")
    risk, risk_hash = load_risk_config(root / f.risk_limits)
    limits = risk.for_mode(TradingMode.PAPER)
    looser = allocator_looser_than_risk(policy, limits)
    if looser:
        raise ValueError("allocation is looser than the PAPER risk limits: " + "; ".join(looser))
    costs, cost_version = CostSchedule.load(root / f.costs)
    return PaperSetup(f, strategies, policy, risk, risk_hash, limits, costs, cost_version)
