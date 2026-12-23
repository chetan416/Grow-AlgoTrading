"""Shared portfolio allocation across strategies (ADR-0012).

Strategies emit candidates independently; this module turns all of them into
sized **proposals** under one set of portfolio limits. The risk engine (M9)
still authorises every order; nothing here submits anything.

Policy, in the order it is applied:

1. **One owner per stock.** A stock held by any strategy is not bought again
   (no pyramiding, no second strategy adding). So the 10 % per-stock limit holds
   for both strategies combined.
2. **Pending exits are not re-entered** the same day, and their cash and slots
   are not reused at the same open (the sale has not settled yet).
3. **Same-day overlap:** if several strategies signal the same stock, the one
   earliest in ``priority`` is tried first; once a strategy is allocated the
   stock, the others are recorded as ``OVERLAP_LOWER_PRIORITY``. If the first
   strategy cannot take it (its own budget is full, say), the next may. Overlap
   counts are an M8 diversification metric.
4. **Order of filling:** by priority, then each strategy's own score.
5. **Limits:** global position count; per-strategy position count and
   exposure budget; per-stock weight; minimum cash; participation; minimum
   notional. Every candidate gets a decision with a reason code. Money caps
   are measured at the limit price of a limit order (owner decision F1, M9).

Exits never pass through here: an exit is never blocked by allocation.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from growalgo.strategies.base import EntryCandidate


class Decision(StrEnum):
    ACCEPTED = "ACCEPTED"
    INVALID_CANDIDATE = "INVALID_CANDIDATE"
    UNKNOWN_STRATEGY = "UNKNOWN_STRATEGY"
    SYMBOL_ALREADY_HELD = "SYMBOL_ALREADY_HELD"
    PENDING_EXIT = "PENDING_EXIT"
    DUPLICATE_SIGNAL = "DUPLICATE_SIGNAL"
    OVERLAP_LOWER_PRIORITY = "OVERLAP_LOWER_PRIORITY"
    MAX_POSITIONS = "MAX_POSITIONS"
    STRATEGY_MAX_POSITIONS = "STRATEGY_MAX_POSITIONS"
    BELOW_MIN_NOTIONAL = "BELOW_MIN_NOTIONAL"


class Binding(StrEnum):
    """Which cap set the share count."""

    RISK = "RISK"
    WEIGHT = "WEIGHT"
    PARTICIPATION = "PARTICIPATION"
    CASH = "CASH"
    STRATEGY_BUDGET = "STRATEGY_BUDGET"


@dataclass(frozen=True, slots=True)
class StrategyBudget:
    max_positions: int
    max_exposure: float  # fraction of equity

    def __post_init__(self) -> None:
        if self.max_positions < 1 or not 0 < self.max_exposure <= 1:
            raise ValueError("budget needs max_positions >= 1 and 0 < max_exposure <= 1")


@dataclass(frozen=True, slots=True)
class AllocationPolicy:
    """SPEC §1.3 limits plus the multi-strategy rules. Defaults are the spec values."""

    priority: tuple[str, ...]
    budgets: Mapping[str, StrategyBudget]
    max_positions: int = 10
    max_weight: float = 0.10
    risk_per_trade: float = 0.005
    min_cash_fraction: float = 0.20
    min_notional_inr: float = 50_000.0
    max_participation: float = 0.01

    def __post_init__(self) -> None:
        if not self.priority or len(set(self.priority)) != len(self.priority):
            raise ValueError("priority must list each strategy once")
        if set(self.priority) != set(self.budgets):
            raise ValueError("every strategy in priority needs a budget, and only those")
        if self.max_positions < 1:
            raise ValueError("max_positions must be >= 1")
        for name in ("max_weight", "risk_per_trade", "max_participation"):
            if not 0 < getattr(self, name) <= 1:
                raise ValueError(f"{name} must be in (0, 1]")
        if not 0 <= self.min_cash_fraction < 1:
            raise ValueError("min_cash_fraction must be in [0, 1)")
        if self.min_notional_inr <= 0:
            raise ValueError("min_notional_inr must be positive")

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> AllocationPolicy:
        raw = dict(data)
        budgets = raw.pop("budgets")
        priority = raw.pop("priority")
        if not isinstance(budgets, Mapping) or not isinstance(priority, list):
            raise ValueError("budgets must be an object and priority a list")
        return cls(
            priority=tuple(str(p) for p in priority),
            budgets={str(k): StrategyBudget(**v) for k, v in budgets.items()},
            **raw,  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class Holding:
    symbol: str
    strategy_id: str
    shares: int
    mark_price: float  # raw, latest close


@dataclass(frozen=True, slots=True)
class Book:
    """The portfolio as allocation sees it. Capital is whatever the book holds:
    nothing here assumes an amount (the owner has not approved one)."""

    cash: float
    holdings: tuple[Holding, ...] = ()
    pending_exits: frozenset[str] = field(default_factory=frozenset)

    @property
    def equity(self) -> float:
        return self.cash + sum(h.shares * h.mark_price for h in self.holdings)


@dataclass(frozen=True, slots=True)
class AllocationDecision:
    candidate: EntryCandidate
    decision: Decision
    shares: int = 0
    notional: float = 0.0
    binding: Binding | None = None
    detail: str = ""

    @property
    def accepted(self) -> bool:
        return self.decision is Decision.ACCEPTED


def _valid(c: EntryCandidate) -> bool:
    values = (c.ref_price, c.stop_pct, c.day_volume)
    return all(math.isfinite(v) for v in values) and c.ref_price > 0 and c.stop_pct > 0


def _sizing_price(c: EntryCandidate) -> float:
    """The most one share can cost: the limit when set (and above the close)."""
    if c.max_entry_price is not None and math.isfinite(c.max_entry_price):
        return max(c.max_entry_price, c.ref_price)
    return c.ref_price


def allocate(
    candidates: Sequence[EntryCandidate], book: Book, policy: AllocationPolicy
) -> list[AllocationDecision]:
    """One decision per candidate, in the order they were considered."""
    rank = {sid: i for i, sid in enumerate(policy.priority)}
    known = [c for c in candidates if c.identity.strategy_id in rank]
    ordered = sorted(known, key=lambda c: (rank[c.identity.strategy_id], -c.score, c.symbol))
    out = [
        AllocationDecision(c, Decision.UNKNOWN_STRATEGY, detail=c.identity.strategy_id)
        for c in candidates
        if c.identity.strategy_id not in rank
    ]

    equity = book.equity
    owner = {h.symbol: h.strategy_id for h in book.holdings}
    positions = len(book.holdings)
    per_strategy_count = dict.fromkeys(rank, 0)
    per_strategy_exposure = dict.fromkeys(rank, 0.0)
    for h in book.holdings:
        if h.strategy_id in rank:
            per_strategy_count[h.strategy_id] += 1
            per_strategy_exposure[h.strategy_id] += h.shares * h.mark_price
    spendable = book.cash - policy.min_cash_fraction * equity
    claimed: dict[str, str] = {}  # symbol -> strategy that was allocated it today
    seen: set[tuple[str, str]] = set()

    for c in ordered:
        sid, sym = c.identity.strategy_id, c.symbol
        budget = policy.budgets[sid]
        if (sid, sym) in seen:
            out.append(AllocationDecision(c, Decision.DUPLICATE_SIGNAL))
            continue
        seen.add((sid, sym))
        if not _valid(c):
            out.append(AllocationDecision(c, Decision.INVALID_CANDIDATE))
        elif sym in book.pending_exits:
            out.append(AllocationDecision(c, Decision.PENDING_EXIT))
        elif sym in owner:
            out.append(AllocationDecision(c, Decision.SYMBOL_ALREADY_HELD, detail=owner[sym]))
        elif sym in claimed:
            out.append(AllocationDecision(c, Decision.OVERLAP_LOWER_PRIORITY, detail=claimed[sym]))
        elif positions >= policy.max_positions:
            out.append(AllocationDecision(c, Decision.MAX_POSITIONS))
        elif per_strategy_count[sid] >= budget.max_positions:
            out.append(AllocationDecision(c, Decision.STRATEGY_MAX_POSITIONS))
        else:
            # Money caps use the most the order can cost: its limit price if it has
            # one, else the signal close (owner decision F1, M9_STATUS §5). The risk
            # cap uses the stop distance from the close, as the risk gateway does.
            price = _sizing_price(c)
            caps = {
                Binding.RISK: policy.risk_per_trade * equity / (c.stop_pct * c.ref_price),
                Binding.WEIGHT: policy.max_weight * equity / price,
                Binding.PARTICIPATION: policy.max_participation * c.day_volume,
                Binding.CASH: max(spendable, 0.0) / price,
                Binding.STRATEGY_BUDGET: max(
                    budget.max_exposure * equity - per_strategy_exposure[sid], 0.0
                )
                / price,
            }
            binding = min(caps, key=lambda b: caps[b])
            shares = math.floor(caps[binding])
            notional = shares * price
            if notional < policy.min_notional_inr:
                out.append(
                    AllocationDecision(c, Decision.BELOW_MIN_NOTIONAL, shares, notional, binding)
                )
                continue
            out.append(AllocationDecision(c, Decision.ACCEPTED, shares, notional, binding))
            claimed[sym] = sid
            positions += 1
            per_strategy_count[sid] += 1
            per_strategy_exposure[sid] += notional
            spendable -= notional
    return out
