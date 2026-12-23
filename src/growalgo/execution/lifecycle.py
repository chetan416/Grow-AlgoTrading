"""Order-intent lifecycle (M10_PLAN §3.3; CLAUDE.md §5D, §8).

One intent is one order for one session. Its history is a log of status rows,
never updated in place. The allowed moves are listed here, so a store can
refuse an impossible one (a fill on a rejected intent, a second submission).

An exit that does not fill completely is not "retried": its remainder becomes
a new intent at the next close, with its own risk decision and approval.
"""

from __future__ import annotations

from enum import StrEnum


class IntentStatus(StrEnum):
    PROPOSED = "PROPOSED"  # sized at the close; not yet risk-checked
    RISK_APPROVED = "RISK_APPROVED"
    RISK_REJECTED = "RISK_REJECTED"
    SUBMITTING = "SUBMITTING"  # persisted before the broker call
    SUBMITTED = "SUBMITTED"  # broker acknowledged
    UNKNOWN_PENDING_RECON = "UNKNOWN_PENDING_RECON"  # outcome unknown: never resent
    NOT_SENT = "NOT_SENT"  # connection failed before the broker received it
    BROKER_REJECTED = "BROKER_REJECTED"
    RECON_NOT_FOUND = "RECON_NOT_FOUND"  # lookups found nothing: blocked for review (M12)
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"  # the remainder, if an exit, becomes a new intent
    NOT_FILLED = "NOT_FILLED"  # no bar, locked, limit not reached, no volume
    CANCELLED = "CANCELLED"  # by the operator
    MISSED = "MISSED"  # the morning run was too late for the open (ADR-0014)
    EXPIRED = "EXPIRED"  # its session passed without a morning run


S = IntentStatus
TRANSITIONS: dict[IntentStatus, frozenset[IntentStatus]] = {
    S.PROPOSED: frozenset({S.RISK_APPROVED, S.RISK_REJECTED, S.MISSED, S.EXPIRED, S.CANCELLED}),
    # CANCELLED: an operator cancel before it was sent (approval left unused)
    S.RISK_APPROVED: frozenset({S.SUBMITTING, S.MISSED, S.EXPIRED, S.CANCELLED}),
    S.SUBMITTING: frozenset({S.SUBMITTED, S.UNKNOWN_PENDING_RECON, S.NOT_SENT, S.BROKER_REJECTED}),
    S.SUBMITTED: frozenset({S.FILLED, S.PARTIAL, S.NOT_FILLED, S.CANCELLED}),
    S.UNKNOWN_PENDING_RECON: frozenset({S.SUBMITTED, S.RECON_NOT_FOUND}),
}
TERMINAL = frozenset(S) - frozenset(TRANSITIONS)


class IllegalTransitionError(ValueError):
    def __init__(self, intent_id: str, current: IntentStatus | None, new: IntentStatus) -> None:
        super().__init__(f"{intent_id}: {current.value if current else 'new'} -> {new.value}")
        self.intent_id, self.current, self.new = intent_id, current, new


def check_transition(intent_id: str, current: IntentStatus | None, new: IntentStatus) -> None:
    if current is None:
        if new is not S.PROPOSED:
            raise IllegalTransitionError(intent_id, current, new)
        return
    if new not in TRANSITIONS.get(current, frozenset()):
        raise IllegalTransitionError(intent_id, current, new)
