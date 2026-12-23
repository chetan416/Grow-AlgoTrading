"""Lockout state machine (M9 step 3, T-41 engine half)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from growalgo.domain.modes import TradingMode
from growalgo.risk.gateway import decide
from growalgo.risk.limits import load_risk_config
from growalgo.risk.lockout import (
    STARTUP_VIEW,
    Cause,
    EventKind,
    RiskEvent,
    RiskState,
    fold,
    on_close,
    on_health,
    on_operator_lockout,
    on_operator_resume,
    on_session_start,
    peak_equity,
    view,
)
from growalgo.risk.model import DataStatus, Health, LockoutState, Reconciliation
from test_risk_gateway import Calendar, ctx, exit_intent, held, intent

ROOT = Path(__file__).resolve().parent.parent
LIMITS = load_risk_config(ROOT / "config" / "risk_limits.json")[0].for_mode(TradingMode.PAPER)
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
D = [date(2026, 12, d) for d in (1, 2, 3, 4, 7, 8, 9)]


class Log:
    """Applies transitions the way P2 will: append what they return, refold."""

    def __init__(self) -> None:
        self.events: list[RiskEvent] = []

    @property
    def state(self) -> RiskState:
        return fold(self.events)

    def close(self, k: int, equity: float) -> list[RiskEvent]:
        new = on_close(
            self.state,
            session=D[k],
            next_session=D[k + 1],
            equity=equity,
            at=T0 + timedelta(days=k),
            limits=LIMITS,
        )
        self.events += new
        return new

    def start(self, k: int) -> list[RiskEvent]:
        new = on_session_start(self.state, session=D[k], at=T0, limits=LIMITS)
        self.events += new
        return new

    def view(self, equity: float):  # type: ignore[no-untyped-def]
        return view(self.state, LIMITS, equity)


def causes(events: list[RiskEvent], kind: EventKind = EventKind.ENTER) -> set[Cause]:
    return {e.cause for e in events if e.kind is kind and e.cause is not None}


# --- daily loss ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("equity", "trips"), [(980_001.0, False), (980_000.0, True), (970_000.0, True)]
)
def test_daily_loss_at_the_limit(equity: float, trips: bool) -> None:
    log = Log()
    log.close(0, 1_000_000.0)
    assert (Cause.DAILY_LOSS in causes(log.close(1, equity))) is trips


def test_daily_loss_blocks_the_next_session_then_clears_itself() -> None:
    log = Log()
    log.close(0, 1_000_000.0)
    log.close(1, 975_000.0)  # -2.5 % on D[1]: no entries on D[2]
    v = log.view(975_000.0)
    assert v.state is LockoutState.REDUCE_ONLY and v.exits_allowed
    assert log.start(2) == []  # still the blocked session
    assert log.view(975_000.0).state is LockoutState.REDUCE_ONLY
    cleared = log.start(3)
    assert causes(cleared, EventKind.CLEAR) == {Cause.DAILY_LOSS}
    assert log.view(975_000.0).state is LockoutState.UNLOCKED


def test_manual_daily_loss_needs_resume() -> None:
    manual = LIMITS.model_copy(update={"daily_loss_clears_next_session": False})
    state = fold(
        [
            RiskEvent(EventKind.MARK, T0, session=D[0], value=1e6),
            *on_close(
                fold([RiskEvent(EventKind.MARK, T0, session=D[0], value=1e6)]),
                session=D[1],
                next_session=D[2],
                equity=9.7e5,
                at=T0,
                limits=manual,
            ),
        ]
    )
    assert on_session_start(state, session=D[5], at=T0, limits=manual) == []
    r = on_operator_resume(
        state,
        at=T0,
        reason="reviewed",
        equity=9.7e5,
        reconciliation=Reconciliation.MATCHED,
        limits=manual,
    )
    assert causes(r.events, EventKind.CLEAR) == {Cause.DAILY_LOSS} and r.refused == []


def test_automatic_daily_loss_cannot_be_resumed_early() -> None:
    log = Log()
    log.close(0, 1_000_000.0)
    log.close(1, 970_000.0)
    r = on_operator_resume(
        log.state,
        at=T0,
        reason="impatient",
        equity=9.7e5,
        reconciliation=Reconciliation.MATCHED,
        limits=LIMITS,
    )
    assert r.events == [] and "after the blocked session" in r.refused[0]


# --- drawdown ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("equity", "factor"), [(920_001.0, 1.0), (920_000.0, 0.5), (900_000.0, 0.5)]
)
def test_soft_drawdown_halves_sizes(equity: float, factor: float) -> None:
    log = Log()
    log.close(0, 1_000_000.0)
    assert log.view(equity).size_factor == factor
    assert log.view(equity).state is LockoutState.UNLOCKED


def test_hard_drawdown_halts_until_reviewed_and_resets_the_peak() -> None:
    log = Log()
    log.close(0, 1_000_000.0)
    for k, eq in enumerate((990_000.0, 975_000.0, 960_000.0, 945_000.0), start=1):
        log.close(k, eq)  # a slow bleed: never 2 % in a day
    assert Cause.DRAWDOWN_HARD not in log.state.active  # 5.5 %
    log.events += on_close(
        log.state, session=D[5], next_session=D[6], equity=850_000.0, at=T0, limits=LIMITS
    )
    v = log.view(850_000.0)
    assert v.state is LockoutState.HALTED and v.exits_allowed  # D3
    with pytest.raises(ValueError, match="reason"):
        on_operator_resume(
            log.state,
            at=T0,
            reason=" ",
            equity=8.5e5,
            reconciliation=Reconciliation.MATCHED,
            limits=LIMITS,
        )
    r = on_operator_resume(
        log.state,
        at=T0,
        reason="post-mortem done, see incident 1",
        equity=850_000.0,
        reconciliation=Reconciliation.MATCHED,
        limits=LIMITS,
    )
    log.events += r.events
    assert [e.kind for e in r.events] == [EventKind.CLEAR, EventKind.PEAK_RESET]
    assert peak_equity(log.state, 850_000.0) == 850_000.0
    # the halt is gone, but the same close was also a 10 % daily loss: that
    # cause is independent, cannot be resumed early, and clears on its own
    assert "after the blocked session" in r.refused[0]
    v = log.view(850_000.0)
    assert v.state is LockoutState.REDUCE_ONLY and v.size_factor == 1.0
    assert [c.split(":")[0] for c in v.causes] == ["DAILY_LOSS"]
    log.events += on_session_start(log.state, session=date(2026, 12, 10), at=T0, limits=LIMITS)
    assert log.view(850_000.0).state is LockoutState.UNLOCKED


def test_hard_drawdown_is_entered_once() -> None:
    log = Log()
    log.close(0, 1_000_000.0)
    log.events += on_close(
        log.state, session=D[1], next_session=D[2], equity=840_000.0, at=T0, limits=LIMITS
    )
    again = on_close(
        log.state, session=D[2], next_session=D[3], equity=830_000.0, at=T0, limits=LIMITS
    )
    assert Cause.DRAWDOWN_HARD not in causes(again)


# --- health and operator ------------------------------------------------------------------


def test_stale_data_and_broker_clear_themselves_and_refuse_resume() -> None:
    s = RiskState()
    bad = on_health(
        s,
        data=DataStatus.STALE,
        broker=Health.DEGRADED,
        reconciliation=Reconciliation.MATCHED,
        at=T0,
    )
    assert causes(bad) == {Cause.STALE_DATA, Cause.BROKER}
    s = fold(bad)
    assert view(s, LIMITS, 1e6).state is LockoutState.REDUCE_ONLY
    r = on_operator_resume(
        s, at=T0, reason="x", equity=1e6, reconciliation=Reconciliation.MATCHED, limits=LIMITS
    )
    assert r.events == [] and len(r.refused) == 2
    good = on_health(
        s,
        data=DataStatus.CURRENT,
        broker=Health.HEALTHY,
        reconciliation=Reconciliation.MATCHED,
        at=T0,
    )
    assert causes(good, EventKind.CLEAR) == {Cause.STALE_DATA, Cause.BROKER}
    assert view(fold([*bad, *good]), LIMITS, 1e6).state is LockoutState.UNLOCKED
    assert (
        on_health(
            fold([*bad, *good]),
            data=DataStatus.CURRENT,
            broker=Health.HEALTHY,
            reconciliation=Reconciliation.MATCHED,
            at=T0,
        )
        == []
    )


def test_reconciliation_mismatch_blocks_exits_until_matched_and_resumed() -> None:
    s = fold(
        on_health(
            RiskState(),
            data=DataStatus.CURRENT,
            broker=Health.HEALTHY,
            reconciliation=Reconciliation.MISMATCH,
            at=T0,
        )
    )
    v = view(s, LIMITS, 1e6)
    assert v.state is LockoutState.HALTED and not v.exits_allowed
    # matching again does not lift it on its own: a human looks first
    assert (
        on_health(
            s,
            data=DataStatus.CURRENT,
            broker=Health.HEALTHY,
            reconciliation=Reconciliation.MATCHED,
            at=T0,
        )
        == []
    )
    for rec in (Reconciliation.MISMATCH, Reconciliation.UNKNOWN):
        r = on_operator_resume(
            s, at=T0, reason="checked", equity=1e6, reconciliation=rec, limits=LIMITS
        )
        assert r.events == [] and "not MATCHED" in r.refused[0]
    r = on_operator_resume(
        s,
        at=T0,
        reason="ghost position explained",
        equity=1e6,
        reconciliation=Reconciliation.MATCHED,
        limits=LIMITS,
    )
    assert view(fold([*_events(s), *r.events]), LIMITS, 1e6).state is LockoutState.UNLOCKED


def _events(s: RiskState) -> list[RiskEvent]:
    return list(s.active.values())


def test_operator_lockout_and_most_restrictive_state_wins() -> None:
    with pytest.raises(ValueError, match="reason"):
        on_operator_lockout(RiskState(), at=T0, reason="")
    ops = on_operator_lockout(RiskState(), at=T0, reason="news pending")
    s = fold(ops)
    assert view(s, LIMITS, 1e6).state is LockoutState.REDUCE_ONLY
    assert on_operator_lockout(s, at=T0, reason="again") == []  # already active
    mis = on_health(
        s,
        data=DataStatus.CURRENT,
        broker=Health.HEALTHY,
        reconciliation=Reconciliation.MISMATCH,
        at=T0,
    )
    both = fold([*ops, *mis])
    assert view(both, LIMITS, 1e6).state is LockoutState.HALTED
    only_op = on_operator_resume(
        both,
        at=T0,
        reason="news out",
        equity=1e6,
        reconciliation=Reconciliation.MISMATCH,
        limits=LIMITS,
        causes=[Cause.OPERATOR],
    )
    assert causes(only_op.events, EventKind.CLEAR) == {Cause.OPERATOR}
    assert only_op.refused == []
    assert view(fold([*ops, *mis, *only_op.events]), LIMITS, 1e6).state is LockoutState.HALTED


# --- persistence-shaped properties ---------------------------------------------------------


def test_closes_must_be_in_order_and_positive() -> None:
    log = Log()
    log.close(1, 1e6)
    with pytest.raises(ValueError, match="out of order"):
        log.close(1, 1e6)
    with pytest.raises(ValueError, match="positive"):
        on_close(log.state, session=D[3], next_session=D[4], equity=0.0, at=T0, limits=LIMITS)


def test_state_is_a_pure_fold_of_the_events() -> None:
    log = Log()
    log.close(0, 1e6)
    log.close(1, 9.7e5)
    log.events += on_operator_lockout(log.state, at=T0, reason="x")
    replayed = fold(list(log.events))
    assert replayed == log.state and replayed.events == len(log.events)


def test_startup_view_refuses_entries_and_exits() -> None:
    c = ctx(lockout=STARTUP_VIEW, holdings=(held(),))
    assert not decide(intent(symbol="BBB"), c, LIMITS, "h", Calendar()).approved
    assert not decide(exit_intent(), c, LIMITS, "h", Calendar()).approved
