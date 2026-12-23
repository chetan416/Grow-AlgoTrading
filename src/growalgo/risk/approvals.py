"""Approvals bound to one intent (M9_PLAN §5, C-09, T-39).

An approval exists only as a persisted row: ``authorize`` decides and then has
the store write the decision and, if approved, the approval **in one
transaction before anything is returned**. If the write fails, no approval
exists, and execution has nothing to consume: an unwritable risk store stops
every order (the dead-man half of the kill switch).

Execution consumes an approval through the store, which checks atomically:

- it exists (``MISSING``);
- its hash equals the hash of the intent being sent, in that mode (``MISMATCH``);
- its mode is the execution's mode and the store's (``WRONG_MODE``);
- ``issued_at <= now <= expires_at`` (``EXPIRED``, ``NOT_YET_VALID``);
- it was not consumed before (``CONSUMED``).

Any failure refuses the order and is itself recorded.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from growalgo.domain.modes import TradingMode
from growalgo.risk.gateway import decide
from growalgo.risk.limits import RiskLimits
from growalgo.risk.lockout import RiskEvent
from growalgo.risk.model import OrderIntent, RiskContext, RiskDecision, TradingCalendar


class Refusal(StrEnum):
    MISSING = "MISSING"
    MISMATCH = "MISMATCH"
    WRONG_MODE = "WRONG_MODE"
    EXPIRED = "EXPIRED"
    NOT_YET_VALID = "NOT_YET_VALID"
    CONSUMED = "CONSUMED"


class ApprovalRefusedError(RuntimeError):
    def __init__(self, approval_id: str, reasons: Sequence[Refusal]) -> None:
        self.approval_id = approval_id
        self.reasons = tuple(reasons)
        super().__init__(f"approval {approval_id} refused: {', '.join(r.value for r in reasons)}")


@dataclass(frozen=True, slots=True)
class RiskApproval:
    approval_id: str
    decision_id: str
    intent_id: str
    content_hash: str
    mode: TradingMode
    config_hash: str
    issued_at: datetime
    expires_at: datetime


def approval_for(
    decision: RiskDecision, *, decision_id: str, approval_id: str, ttl_seconds: int
) -> RiskApproval:
    if not decision.approved:
        raise ValueError("only an approved decision can carry an approval")
    return RiskApproval(
        approval_id=approval_id,
        decision_id=decision_id,
        intent_id=decision.intent.intent_id,
        content_hash=decision.intent.content_hash(decision.mode),
        mode=decision.mode,
        config_hash=decision.config_hash,
        issued_at=decision.decided_at,
        expires_at=decision.decided_at + timedelta(seconds=ttl_seconds),
    )


def problems(
    approval: RiskApproval | None,
    intent: OrderIntent,
    mode: TradingMode,
    now: datetime,
    *,
    consumed: bool,
) -> list[Refusal]:
    """Every reason ``approval`` cannot authorise ``intent`` now (pure; the store
    adds atomicity)."""
    if approval is None:
        return [Refusal.MISSING]
    out = []
    if approval.mode is not mode:
        out.append(Refusal.WRONG_MODE)
    if approval.content_hash != intent.content_hash(mode):
        out.append(Refusal.MISMATCH)
    if now < approval.issued_at:
        out.append(Refusal.NOT_YET_VALID)
    if now > approval.expires_at:
        out.append(Refusal.EXPIRED)
    if consumed:
        out.append(Refusal.CONSUMED)
    return out


class RiskStore(Protocol):
    """Persistence the risk gateway needs. ``storage.trading_db.TradingDB`` implements it."""

    @property
    def mode(self) -> TradingMode: ...

    def record_decision(
        self, decision: RiskDecision, *, ttl_seconds: int
    ) -> tuple[str, RiskApproval | None]: ...

    def consume(
        self, approval_id: str, intent: OrderIntent, *, now: datetime, consumer: str
    ) -> RiskApproval: ...

    def append_risk_events(self, events: Sequence[RiskEvent]) -> None: ...

    def risk_events(self) -> list[RiskEvent]: ...


@dataclass(frozen=True, slots=True)
class Authorization:
    decision_id: str
    decision: RiskDecision
    approval: RiskApproval | None


def authorize(  # noqa: PLR0913 - the gateway's inputs plus where to persist
    store: RiskStore,
    intent: OrderIntent,
    *,
    context: RiskContext,
    limits: RiskLimits,
    config_hash: str,
    calendar: TradingCalendar,
) -> Authorization:
    """Decide, persist, then return. Nothing is returned that was not written."""
    if context.mode is not store.mode:
        raise ValueError(
            f"a {context.mode.value} decision cannot go into a {store.mode.value} store"
        )
    decision = decide(intent, context, limits, config_hash, calendar)
    decision_id, approval = store.record_decision(decision, ttl_seconds=limits.approval_ttl_seconds)
    return Authorization(decision_id, decision, approval)
