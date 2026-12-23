"""The event envelope: one immutable, correlated record per important action.

Every service appends events to the ``events`` table of the database it owns
(ADR-0002). The Control Center reconstructs a workflow by merging events that
share a ``trace_id`` (docs/architecture/DATA_FLOW.md §1).

Events carry **structured decision evidence** (inputs, rule results, outputs)
in ``payload``. They never carry LLM chain-of-thought, credentials, or raw
broker tokens.

This module is a shared contract: it is exported to
``shared/contracts/event_envelope.schema.json`` for the frontend track.
Changing a field is a contract change (see PARALLEL_DEVELOPMENT_PROTOCOL.md).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, model_validator

from growalgo.domain.modes import TradingMode
from growalgo.observability.ids import ULID_PATTERN, new_id

SCHEMA_VERSION: Literal["1"] = "1"

Ulid = Annotated[str, Field(pattern=ULID_PATTERN, description="26-char Crockford base32 ULID")]
ServiceId = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9-]{1,47}$", description="Registered service identifier")
]


class EventCategory(StrEnum):
    MARKET_DATA = "MARKET_DATA"
    STRATEGY = "STRATEGY"
    RISK = "RISK"
    EXECUTION = "EXECUTION"
    RECONCILIATION = "RECONCILIATION"
    SYSTEM = "SYSTEM"
    AUDIT = "AUDIT"


class EventType(StrEnum):
    # MARKET_DATA
    DATA_FETCHED = "DATA_FETCHED"
    BAR_CLOSED = "BAR_CLOSED"
    DATA_REJECTED = "DATA_REJECTED"
    FEED_STALE = "FEED_STALE"
    FEED_RECOVERED = "FEED_RECOVERED"
    UNIVERSE_REFRESHED = "UNIVERSE_REFRESHED"
    # STRATEGY
    FEATURES_COMPUTED = "FEATURES_COMPUTED"
    STRATEGY_EVALUATED = "STRATEGY_EVALUATED"
    SIGNAL_GENERATED = "SIGNAL_GENERATED"
    # RISK
    SIGNAL_VALIDATED = "SIGNAL_VALIDATED"
    SIGNAL_REJECTED = "SIGNAL_REJECTED"
    RISK_APPROVED = "RISK_APPROVED"
    RISK_REJECTED = "RISK_REJECTED"
    LOCKOUT_ENTERED = "LOCKOUT_ENTERED"
    LOCKOUT_CLEARED = "LOCKOUT_CLEARED"
    # EXECUTION
    ORDER_INTENT_PERSISTED = "ORDER_INTENT_PERSISTED"
    ORDER_SUBMITTED = "ORDER_SUBMITTED"
    BROKER_RESPONSE = "BROKER_RESPONSE"
    ORDER_UNKNOWN = "ORDER_UNKNOWN"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    # RECONCILIATION
    ORDER_RECONCILED = "ORDER_RECONCILED"
    TRADE_RECORDED = "TRADE_RECORDED"
    POSITION_MISMATCH = "POSITION_MISMATCH"
    PORTFOLIO_UPDATED = "PORTFOLIO_UPDATED"
    # SYSTEM
    SERVICE_STARTED = "SERVICE_STARTED"
    SERVICE_STOPPED = "SERVICE_STOPPED"
    HEARTBEAT = "HEARTBEAT"
    PREFLIGHT_FAILED = "PREFLIGHT_FAILED"
    TASK_STARTED = "TASK_STARTED"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    # AUDIT
    OPERATOR_COMMAND = "OPERATOR_COMMAND"
    CONFIG_CHANGED = "CONFIG_CHANGED"
    MODE_CHANGED = "MODE_CHANGED"
    STRATEGY_VERSION_CHANGED = "STRATEGY_VERSION_CHANGED"


EVENT_CATEGORY: dict[EventType, EventCategory] = {
    **dict.fromkeys(
        [
            EventType.DATA_FETCHED,
            EventType.BAR_CLOSED,
            EventType.DATA_REJECTED,
            EventType.FEED_STALE,
            EventType.FEED_RECOVERED,
            EventType.UNIVERSE_REFRESHED,
        ],
        EventCategory.MARKET_DATA,
    ),
    **dict.fromkeys(
        [EventType.FEATURES_COMPUTED, EventType.STRATEGY_EVALUATED, EventType.SIGNAL_GENERATED],
        EventCategory.STRATEGY,
    ),
    **dict.fromkeys(
        [
            EventType.SIGNAL_VALIDATED,
            EventType.SIGNAL_REJECTED,
            EventType.RISK_APPROVED,
            EventType.RISK_REJECTED,
            EventType.LOCKOUT_ENTERED,
            EventType.LOCKOUT_CLEARED,
        ],
        EventCategory.RISK,
    ),
    **dict.fromkeys(
        [
            EventType.ORDER_INTENT_PERSISTED,
            EventType.ORDER_SUBMITTED,
            EventType.BROKER_RESPONSE,
            EventType.ORDER_UNKNOWN,
            EventType.ORDER_CANCELLED,
        ],
        EventCategory.EXECUTION,
    ),
    **dict.fromkeys(
        [
            EventType.ORDER_RECONCILED,
            EventType.TRADE_RECORDED,
            EventType.POSITION_MISMATCH,
            EventType.PORTFOLIO_UPDATED,
        ],
        EventCategory.RECONCILIATION,
    ),
    **dict.fromkeys(
        [
            EventType.SERVICE_STARTED,
            EventType.SERVICE_STOPPED,
            EventType.HEARTBEAT,
            EventType.PREFLIGHT_FAILED,
            EventType.TASK_STARTED,
            EventType.TASK_COMPLETED,
            EventType.TASK_FAILED,
        ],
        EventCategory.SYSTEM,
    ),
    **dict.fromkeys(
        [
            EventType.OPERATOR_COMMAND,
            EventType.CONFIG_CHANGED,
            EventType.MODE_CHANGED,
            EventType.STRATEGY_VERSION_CHANGED,
        ],
        EventCategory.AUDIT,
    ),
}


class Outcome(StrEnum):
    """What happened, from the emitting service's point of view."""

    INFO = "INFO"
    OK = "OK"
    REJECTED = "REJECTED"
    ERROR = "ERROR"


class EntityRefs(BaseModel):
    """Typed links to domain entities, used for filtering and trace reconstruction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument: str | None = Field(default=None, max_length=64)
    strategy_id: str | None = Field(default=None, max_length=64)
    strategy_version: str | None = Field(default=None, max_length=64)
    signal_id: Ulid | None = None
    risk_decision_id: Ulid | None = None
    order_ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{8,20}$")
    broker_order_id: str | None = Field(default=None, max_length=64)
    trade_id: str | None = Field(default=None, max_length=64)


class ErrorInfo(BaseModel):
    """Error details. Messages must already be redacted."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: str = Field(max_length=64, description="e.g. NETWORK, BROKER, VALIDATION, INTERNAL")
    code: str | None = Field(default=None, max_length=64)
    message: str = Field(max_length=1000)
    retryable: bool = Field(
        default=False,
        description="Safe to retry a read. Never means an order may be resubmitted (CLAUDE.md §8).",
    )


class RuleEvaluation(BaseModel):
    """One rule check inside a decision (risk, signal validation, data validation).

    Stored as a list under ``payload["rule_evaluations"]`` so the Control Center
    can explain exactly which rule passed or failed, with numbers.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str = Field(pattern=r"^[a-z][a-z0-9_.]{1,63}$")
    passed: bool
    threshold: float | str | None = None
    actual: float | str | None = None
    message: str = Field(max_length=300)


class EventEnvelope(BaseModel):
    """One immutable event. ``event_id`` is the deduplication key."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1"] = SCHEMA_VERSION
    event_id: Ulid
    trace_id: Ulid | None = Field(
        default=None, description="Shared by every event of one trading workflow"
    )
    parent_event_id: Ulid | None = None
    task_id: Ulid | None = None
    occurred_at: AwareDatetime = Field(description="UTC timestamp of the action")
    source: ServiceId
    sequence: int = Field(ge=0, description="Monotonic per-source counter; orders same-ms events")
    category: EventCategory
    type: EventType
    mode: TradingMode
    outcome: Outcome = Outcome.INFO
    summary: str = Field(max_length=500, description="One-line human-readable description")
    refs: EntityRefs = EntityRefs()
    duration_ms: float | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0)
    error: ErrorInfo | None = None
    payload: dict[str, JsonValue] = Field(
        default_factory=dict, description="Structured decision evidence: inputs, rules, outputs"
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> EventEnvelope:
        expected = EVENT_CATEGORY[self.type]
        if self.category is not expected:
            raise ValueError(f"event type {self.type} belongs to {expected}, not {self.category}")
        if self.occurred_at.utcoffset() != UTC.utcoffset(None):
            raise ValueError("occurred_at must be in UTC")
        if self.outcome is Outcome.ERROR and self.error is None:
            raise ValueError("outcome ERROR requires error details")
        if self.parent_event_id is not None and self.parent_event_id == self.event_id:
            raise ValueError("an event cannot be its own parent")
        return self


def make_event(  # noqa: PLR0913 - keyword-only builder mirroring the contract
    *,
    source: str,
    sequence: int,
    type: EventType,  # noqa: A002 - mirrors the contract field name
    mode: TradingMode,
    summary: str,
    trace_id: str | None = None,
    parent_event_id: str | None = None,
    task_id: str | None = None,
    outcome: Outcome = Outcome.INFO,
    refs: EntityRefs | None = None,
    duration_ms: float | None = None,
    retry_count: int = 0,
    error: ErrorInfo | None = None,
    payload: dict[str, JsonValue] | None = None,
    occurred_at: datetime | None = None,
) -> EventEnvelope:
    """Build a validated event with a fresh ID and the correct category."""
    return EventEnvelope(
        event_id=new_id(),
        trace_id=trace_id,
        parent_event_id=parent_event_id,
        task_id=task_id,
        occurred_at=occurred_at or datetime.now(UTC),
        source=source,
        sequence=sequence,
        category=EVENT_CATEGORY[type],
        type=type,
        mode=mode,
        outcome=outcome,
        summary=summary,
        refs=refs or EntityRefs(),
        duration_ms=duration_ms,
        retry_count=retry_count,
        error=error,
        payload=payload or {},
    )
