"""What a strategy produces, and the contract every strategy follows.

A strategy is bound to one ``MarketData`` and computes its features once,
vectorised. It then answers two questions for any row ``t``:

- ``entries(t)``: which stocks qualify for a buy at the next open?
- ``check_exit(position, t)``: should this open position be sold at the next open?

Strategies propose; they never size, allocate or authorise. The allocator
(``growalgo.portfolio.allocation``) applies the shared portfolio limits across
all strategies combined, and the risk engine (M9) has the final say.

Identity: every output carries ``strategy_id``, ``version`` and ``config_hash``
so performance records can never mix two strategies or two versions.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from growalgo.strategies.common import SPEC_RULES, SharedRules
from growalgo.strategies.market import MarketData

VERSION_PATTERN = r"^\d+\.\d+\.\d+$"


class StrategyConfig(BaseModel):
    """Identity and parameters of one strategy version. Subclasses fix ``params``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    version: str = Field(pattern=VERSION_PATTERN)
    description: str = ""

    @property
    def config_hash(self) -> str:
        """Stable digest of id, version and params: a changed parameter changes it."""
        body = self.model_dump(mode="json", exclude={"description"})
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def check_grid(name: str, value: float, grid: Sequence[float]) -> float:
    """Parameters are limited to the grid the owner approved (SPEC §2, §3)."""
    if not any(abs(value - g) < 1e-12 for g in grid):
        raise ValueError(f"{name}={value} is outside the approved grid {list(grid)}")
    return value


@dataclass(frozen=True, slots=True)
class StrategyIdentity:
    strategy_id: str
    version: str
    config_hash: str


@dataclass(frozen=True, slots=True)
class EntryCandidate:
    """A buy proposal for the open after ``signal_date``. Not an order."""

    identity: StrategyIdentity
    symbol: str
    signal_date: np.datetime64
    score: float  # ranking within this strategy only; higher first
    stop_pct: float  # stop distance as a fraction of price, for sizing
    ref_price: float  # raw close at the signal: the causal price used for sizing
    day_volume: float  # raw shares traded on the signal day, for the participation cap
    max_entry_price: float | None = None  # limit: don't buy above this open


class ExitReason(StrEnum):
    TRAILING_STOP = "TRAILING_STOP"
    TIME_STOP = "TIME_STOP"
    BELOW_EMA = "BELOW_EMA"
    LEFT_UNIVERSE = "LEFT_UNIVERSE"


class Unchecked(StrEnum):
    """Why a held position's price exits could not be evaluated on a day."""

    NO_BAR = "NO_BAR"  # no EQ bar today (suspension, data gap)
    CA_REVIEW = "CA_REVIEW"  # an unresolved corporate action distorts adjusted prices
    NO_ATR = "NO_ATR"  # volatility not yet measurable


@dataclass(frozen=True, slots=True)
class OpenPosition:
    """A position as the strategy needs to know it. Adjusted levels are not stored:
    they are recomputed from the current panel, so a corporate action during the
    hold changes nothing."""

    strategy_id: str
    symbol: str
    signal_date: np.datetime64
    entry_date: np.datetime64  # the session whose open filled the buy


@dataclass(frozen=True, slots=True)
class ExitSignal:
    identity: StrategyIdentity
    symbol: str
    signal_date: np.datetime64
    reasons: tuple[ExitReason, ...]


@dataclass(frozen=True, slots=True)
class ExitCheck:
    """Outcome of one position check: an exit, a hold, or a hold that needs attention."""

    exit: ExitSignal | None = None
    unchecked: Unchecked | None = None


class Strategy(ABC):
    strategy_id: ClassVar[str]
    slippage_bps_per_side: ClassVar[float]  # SPEC §1.4, used by M8 fill simulation

    def __init__(
        self, config: StrategyConfig, md: MarketData, rules: SharedRules = SPEC_RULES
    ) -> None:
        if config.strategy_id != self.strategy_id:
            raise ValueError(f"config is for {config.strategy_id}, not {self.strategy_id}")
        self.config = config
        self.md = md
        self.rules = rules
        self.identity = StrategyIdentity(config.strategy_id, config.version, config.config_hash)

    @abstractmethod
    def entries(self, t: int) -> list[EntryCandidate]:
        """Candidates at the close of row ``t``, best first by this strategy's score."""

    @abstractmethod
    def check_exit(self, position: OpenPosition, t: int) -> ExitCheck:
        """Should ``position`` be sold at the open after row ``t``?"""

    def _position_rows(self, position: OpenPosition, t: int) -> tuple[int, int, int]:
        if position.strategy_id != self.strategy_id:
            raise ValueError(f"{position.symbol} belongs to {position.strategy_id}")
        j = self.md.symbol_index(position.symbol)
        e = self.md.date_index(position.entry_date)
        s = self.md.date_index(position.signal_date)
        if not s < e <= t:
            raise ValueError("expected signal_date < entry_date <= row t")
        return j, s, e

    def _exit(self, symbol: str, t: int, reasons: list[ExitReason]) -> ExitCheck:
        return ExitCheck(exit=ExitSignal(self.identity, symbol, self.md.dates[t], tuple(reasons)))
