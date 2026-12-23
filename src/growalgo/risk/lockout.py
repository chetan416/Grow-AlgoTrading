"""Lockout state: an append-only list of risk events, folded into the current state
(M9_PLAN §4). Pure functions: the caller persists the events they return.

Causes and how they clear:

- ``DAILY_LOSS`` (REDUCE_ONLY, exits allowed): clears after the blocked session
  (automatic, D2), or by ``RESUME`` if the limits say manual.
- ``OPERATOR`` (REDUCE_ONLY): operator ``RESUME``.
- ``STALE_DATA``, ``BROKER`` (REDUCE_ONLY): automatically, when data is
  ``CURRENT`` and the broker ``HEALTHY`` again.
- ``DRAWDOWN_HARD`` (HALTED, exits allowed, D3): operator ``RESUME`` with a
  reason; the drawdown peak resets to current equity (otherwise a halted
  account could never recover and the halt would last forever).
- ``RECONCILIATION`` (HALTED, **exits blocked**, D3): operator ``RESUME`` with a
  reason, only once reconciliation is ``MATCHED``.

``RESUME`` never clears a cause that clears automatically: those lift only when
the condition that set them is gone.

Risk keeps its own equity marks (one per close) and derives its own peak from
them, so the drawdown rule does not depend on any other component's arithmetic.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from growalgo.risk.limits import RiskLimits
from growalgo.risk.model import DataStatus, Health, LockoutState, LockoutView, Reconciliation


class Cause(StrEnum):
    DAILY_LOSS = "DAILY_LOSS"
    OPERATOR = "OPERATOR"
    STALE_DATA = "STALE_DATA"
    BROKER = "BROKER"
    DRAWDOWN_HARD = "DRAWDOWN_HARD"
    RECONCILIATION = "RECONCILIATION"


SEVERITY = {
    Cause.DAILY_LOSS: LockoutState.REDUCE_ONLY,
    Cause.OPERATOR: LockoutState.REDUCE_ONLY,
    Cause.STALE_DATA: LockoutState.REDUCE_ONLY,
    Cause.BROKER: LockoutState.REDUCE_ONLY,
    Cause.DRAWDOWN_HARD: LockoutState.HALTED,
    Cause.RECONCILIATION: LockoutState.HALTED,
}
BLOCKS_EXITS = frozenset({Cause.RECONCILIATION})
AUTOMATIC = frozenset({Cause.STALE_DATA, Cause.BROKER})

STARTUP_VIEW = LockoutView(
    LockoutState.HALTED, ("STARTUP: risk state not loaded",), exits_allowed=False
)


class EventKind(StrEnum):
    ENTER = "ENTER"
    CLEAR = "CLEAR"
    MARK = "MARK"  # equity at a close
    PEAK_RESET = "PEAK_RESET"  # after an acknowledged hard-drawdown halt


@dataclass(frozen=True, slots=True)
class RiskEvent:
    kind: EventKind
    at: datetime
    cause: Cause | None = None
    session: date | None = None  # MARK: the session; DAILY_LOSS: the blocked session
    value: float | None = None  # MARK / PEAK_RESET: equity; ENTER: the measured value
    actor: str = "risk"  # "risk" or "operator"
    detail: str = ""


@dataclass(frozen=True)
class RiskState:
    active: dict[Cause, RiskEvent] = field(default_factory=dict)
    peak: float | None = None
    last_mark: RiskEvent | None = None
    events: int = 0


def fold(events: Iterable[RiskEvent]) -> RiskState:
    active: dict[Cause, RiskEvent] = {}
    peak: float | None = None
    last: RiskEvent | None = None
    n = 0
    for e in events:
        n += 1
        if e.kind is EventKind.ENTER and e.cause is not None:
            active[e.cause] = e
        elif e.kind is EventKind.CLEAR and e.cause is not None:
            active.pop(e.cause, None)
        elif e.kind is EventKind.MARK and e.value is not None:
            last = e
            peak = e.value if peak is None else max(peak, e.value)
        elif e.kind is EventKind.PEAK_RESET and e.value is not None:
            peak = e.value
    return RiskState(active, peak, last, n)


def drawdown(state: RiskState, equity: float) -> float:
    peak = equity if state.peak is None else max(state.peak, equity)
    return max(0.0, (peak - equity) / peak) if peak > 0 else 1.0


def view(state: RiskState, limits: RiskLimits, equity: float) -> LockoutView:
    causes = sorted(state.active)
    if not causes:
        st = LockoutState.UNLOCKED
    elif any(SEVERITY[c] is LockoutState.HALTED for c in causes):
        st = LockoutState.HALTED
    else:
        st = LockoutState.REDUCE_ONLY
    soft = drawdown(state, equity) >= limits.drawdown_soft
    return LockoutView(
        state=st,
        causes=tuple(f"{c.value}: {state.active[c].detail}" for c in causes),
        exits_allowed=not any(c in BLOCKS_EXITS for c in causes),
        size_factor=limits.drawdown_soft_size_factor if soft else 1.0,
    )


def peak_equity(state: RiskState, equity: float) -> float:
    """The peak the gateway should use: risk's own, never below current equity."""
    return equity if state.peak is None else max(state.peak, equity)


# --- transitions (each returns the events to append) -------------------------------------


def on_close(  # noqa: PLR0913 - the close's facts, all keyword-only
    state: RiskState,
    *,
    session: date,
    next_session: date,
    equity: float,
    at: datetime,
    limits: RiskLimits,
) -> list[RiskEvent]:
    """At a session's close: record equity, then check daily loss and hard drawdown."""
    if not equity > 0:
        raise ValueError("equity at the close must be positive")
    last = state.last_mark
    if last is not None and last.session is not None and session <= last.session:
        raise ValueError(f"close of {session} already recorded or out of order")
    out = [RiskEvent(EventKind.MARK, at, session=session, value=equity)]
    prev = state.last_mark.value if state.last_mark is not None else None
    if prev:
        loss = (prev - equity) / prev
        if loss >= limits.daily_loss_limit:
            out.append(
                RiskEvent(
                    EventKind.ENTER,
                    at,
                    Cause.DAILY_LOSS,
                    session=next_session,
                    value=loss,
                    detail=f"lost {loss:.2%} on {session} (limit {limits.daily_loss_limit:.2%});"
                    f" no entries on {next_session}",
                )
            )
    dd = drawdown(state, equity)  # the peak includes today's mark: max(peak, equity)
    if dd >= limits.drawdown_hard and Cause.DRAWDOWN_HARD not in state.active:
        out.append(
            RiskEvent(
                EventKind.ENTER,
                at,
                Cause.DRAWDOWN_HARD,
                session=session,
                value=dd,
                detail=f"drawdown {dd:.2%} from peak (limit {limits.drawdown_hard:.2%});"
                " owner review required",
            )
        )
    return out


def on_session_start(
    state: RiskState, *, session: date, at: datetime, limits: RiskLimits
) -> list[RiskEvent]:
    """Lift a daily-loss lockout once its blocked session has passed (if automatic)."""
    e = state.active.get(Cause.DAILY_LOSS)
    if e is None or not limits.daily_loss_clears_next_session:
        return []
    if e.session is not None and session > e.session:
        return [
            RiskEvent(
                EventKind.CLEAR,
                at,
                Cause.DAILY_LOSS,
                session=session,
                detail=f"blocked session {e.session} has passed",
            )
        ]
    return []


def on_health(
    state: RiskState,
    *,
    data: DataStatus,
    broker: Health,
    reconciliation: Reconciliation,
    at: datetime,
) -> list[RiskEvent]:
    out: list[RiskEvent] = []

    def toggle(cause: Cause, bad: bool, detail: str) -> None:
        on = cause in state.active
        if bad and not on:
            out.append(RiskEvent(EventKind.ENTER, at, cause, detail=detail))
        elif not bad and on and cause in AUTOMATIC:
            out.append(RiskEvent(EventKind.CLEAR, at, cause, detail="condition cleared"))

    toggle(Cause.STALE_DATA, data is not DataStatus.CURRENT, f"market data {data.value}")
    toggle(Cause.BROKER, broker is not Health.HEALTHY, f"broker {broker.value}")
    if reconciliation is Reconciliation.MISMATCH and Cause.RECONCILIATION not in state.active:
        out.append(
            RiskEvent(
                EventKind.ENTER,
                at,
                Cause.RECONCILIATION,
                detail="positions disagree with the broker; exits blocked until resolved",
            )
        )
    return out


def on_operator_lockout(state: RiskState, *, at: datetime, reason: str) -> list[RiskEvent]:
    if not reason.strip():
        raise ValueError("an operator lockout needs a reason")
    if Cause.OPERATOR in state.active:
        return []
    return [RiskEvent(EventKind.ENTER, at, Cause.OPERATOR, actor="operator", detail=reason)]


@dataclass(frozen=True, slots=True)
class ResumeResult:
    events: list[RiskEvent]
    refused: list[str]  # causes still active, and why RESUME could not clear them


def on_operator_resume(  # noqa: PLR0913 - every input is a condition of the resume
    state: RiskState,
    *,
    at: datetime,
    reason: str,
    equity: float,
    reconciliation: Reconciliation,
    limits: RiskLimits,
    causes: Sequence[Cause] | None = None,
) -> ResumeResult:
    """Clear what the operator may clear. ``causes`` limits it to a subset."""
    if not reason.strip():
        raise ValueError("RESUME needs a written reason")
    wanted = set(state.active) if causes is None else set(causes) & set(state.active)
    events: list[RiskEvent] = []
    refused: list[str] = []
    for c in sorted(wanted):
        if c in AUTOMATIC:
            refused.append(f"{c.value}: clears automatically when the condition is gone")
            continue
        if c is Cause.DAILY_LOSS and limits.daily_loss_clears_next_session:
            refused.append(f"{c.value}: clears automatically after the blocked session")
            continue
        if c is Cause.RECONCILIATION and reconciliation is not Reconciliation.MATCHED:
            refused.append(f"{c.value}: reconciliation is {reconciliation.value}, not MATCHED")
            continue
        events.append(RiskEvent(EventKind.CLEAR, at, c, actor="operator", detail=reason))
        if c is Cause.DRAWDOWN_HARD:
            events.append(
                RiskEvent(
                    EventKind.PEAK_RESET,
                    at,
                    value=equity,
                    actor="operator",
                    detail=f"drawdown reviewed; peak reset to {equity:,.2f}: {reason}",
                )
            )
    return ResumeResult(events, refused)
