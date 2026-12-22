"""What the risk gateway receives and returns (M9_PLAN §2 to §5).

The gateway is independent of strategy code (it may not import
``growalgo.strategies``), so an intent carries the strategy's identity as plain
strings. Prices are floats in rupees: risk works with ratios, and the execution
layer converts an approved intent into a ``Decimal`` ``OrderRequest``.

Two hashes, two purposes:

- ``intent_id``: strategy, version, symbol, side and signal date. The same
  signal always gives the same ID, so a second attempt is a duplicate (G09 #8).
  20 hex characters: a valid Groww ``order_reference_id`` (8-20 alphanumeric).
- ``content_hash(mode)``: every field plus the mode. An approval is bound to it,
  so changing the quantity, the price or the mode invalidates the approval.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Exchange, Product, Segment, Side
from growalgo.observability.events import RuleEvaluation


class Health(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNKNOWN = "UNKNOWN"


class Reconciliation(StrEnum):
    MATCHED = "MATCHED"
    MISMATCH = "MISMATCH"
    UNKNOWN = "UNKNOWN"


class DataStatus(StrEnum):
    CURRENT = "CURRENT"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class LockoutState(StrEnum):
    """Same values as the Control Center contract (``SystemStatus.lockout``)."""

    UNLOCKED = "UNLOCKED"
    REDUCE_ONLY = "REDUCE_ONLY"
    HALTED = "HALTED"


@dataclass(frozen=True, slots=True)
class LockoutView:
    state: LockoutState
    causes: tuple[str, ...] = ()
    exits_allowed: bool = True  # False only while positions are uncertain (D3)
    size_factor: float = 1.0  # < 1 under the soft drawdown limit


@dataclass(frozen=True, slots=True)
class OrderIntent:
    strategy_id: str
    strategy_version: str
    strategy_config_hash: str
    symbol: str
    side: Side
    quantity: int
    reference_price: float  # raw close at the signal: the causal sizing price
    signal_date: date
    session: date  # the trading day the order is for
    limit_price: float | None = None  # None: market order at the open
    stop_pct: float | None = None  # entries: stop distance as a fraction of price
    exit_rule: str | None = None  # entries: how the position will be closed
    exchange: Exchange = Exchange.NSE
    segment: Segment = Segment.CASH
    product: Product = Product.CNC
    series: str = "EQ"

    @property
    def is_entry(self) -> bool:
        return self.side is Side.BUY

    @property
    def notional(self) -> float:
        """At the limit if there is one, else at the reference close."""
        return self.quantity * (self.limit_price or self.reference_price)

    @property
    def intent_id(self) -> str:
        key = "|".join(
            (
                self.strategy_id,
                self.strategy_version,
                self.symbol,
                self.side.value,
                self.signal_date.isoformat(),
            )
        )
        return hashlib.sha256(key.encode()).hexdigest()[:20]

    def content_hash(self, mode: TradingMode) -> str:
        body = {k: _plain(v) for k, v in asdict(self).items()}
        body["mode"] = mode.value
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


def _plain(v: object) -> object:
    if isinstance(v, StrEnum):
        return v.value
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return repr(v)  # exact: 0.1 and 0.10000000000000002 differ
    return v


@dataclass(frozen=True, slots=True)
class Holding:
    symbol: str
    strategy_id: str
    shares: int
    mark_price: float  # latest raw close

    @property
    def value(self) -> float:
        return self.shares * self.mark_price


@dataclass(frozen=True, slots=True)
class PendingEntry:
    """An approved entry not yet filled or cancelled: it already uses budget."""

    intent_id: str
    symbol: str
    strategy_id: str
    notional: float


class TradingCalendar(Protocol):
    def is_trading_day(self, d: date) -> bool: ...

    def is_verified(self, year: int) -> bool: ...


@dataclass(frozen=True, slots=True)
class RiskContext:
    """Everything the gateway knows when it decides. Built by the caller from the
    portfolio record, P1's data status, execution's health and the lockout log;
    never from a strategy."""

    mode: TradingMode
    now: datetime  # timezone-aware
    equity: float
    cash: float
    peak_equity: float
    lockout: LockoutView
    holdings: tuple[Holding, ...] = ()
    pending_entries: tuple[PendingEntry, ...] = ()
    entries_today: Mapping[str, int] = field(default_factory=dict)  # approved, per strategy
    intents_approved: frozenset[str] = frozenset()  # intent IDs that already hold an approval
    latest_session: date | None = None  # newest complete session in market data
    data_status: DataStatus = DataStatus.UNKNOWN
    restricted: frozenset[str] = frozenset()  # surveillance or corporate-action review
    broker: Health = Health.UNKNOWN
    reconciliation: Reconciliation = Reconciliation.UNKNOWN


class Verdict(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class RiskDecision:
    intent: OrderIntent
    mode: TradingMode
    verdict: Verdict
    evaluations: tuple[RuleEvaluation, ...]
    config_hash: str
    decided_at: datetime

    @property
    def approved(self) -> bool:
        return self.verdict is Verdict.APPROVED

    @property
    def failed(self) -> tuple[RuleEvaluation, ...]:
        return tuple(e for e in self.evaluations if not e.passed)
