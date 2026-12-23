"""The morning's checks: operator commands and P1's data status (M10 step 5).

Same synthetic scenario as ``test_paper_evening``: the stub strategy signals an
entry at the close of ``BUY_AT`` for the session after. Commands are recorded
in a real ``control.db`` the way the Control Center records them, and every
evening runs the replay check, so each case also proves the engine follows
what the operator did.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest

from growalgo.backtest.costs import CostSchedule
from growalgo.domain.modes import TradingMode
from growalgo.execution.submit import order_request
from growalgo.observability.events import EventType
from growalgo.observability.ids import new_id
from growalgo.paper.commands import CommandsUnreadableError, read_commands
from growalgo.paper.morning import BLOCKED, CHECKS, data_status, run_morning
from growalgo.paper.run import OutOfOrderError
from growalgo.risk.limits import RiskLimits, StrategyLimit, load_risk_config
from growalgo.risk.lockout import Cause, EventKind, fold
from growalgo.risk.model import DataStatus
from growalgo.storage.control_db import ControlDB
from test_engine import BUY_AT, flat
from test_paper_evening import ROOT, Paper, S, at, day, make, statuses


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture(scope="module")
def limits() -> RiskLimits:
    config, _ = load_risk_config(ROOT / "config" / "risk_limits.json")
    paper = config.for_mode(TradingMode.PAPER)
    extra = {"stub": StrategyLimit(enabled=True, max_positions=10, max_exposure=1.0)}
    return paper.model_copy(update={"strategies": {**paper.strategies, **extra}})


def with_control(paper: Paper, tmp_path: Path) -> ControlDB:
    paper.control_db = tmp_path / "control.db"
    return ControlDB(paper.control_db)


def command(control: ControlDB, name: str, reason: str = "owner test") -> tuple[str, str]:
    """Record a command as P3 does; returns (command_id, trace_id)."""
    trace = new_id()
    stored = control.record_command(
        source="control-center",
        mode=TradingMode.PAPER,
        command=name,
        target=None,
        reason=reason,
        summary=f"Operator requested {name}",
        trace_id=trace,
    )
    return stored.event.event_id, trace


def active(paper: Paper) -> set[Cause]:
    return set(fold(paper.books.db.risk_events()).active)


def entry_history(paper: Paper, t: int) -> list[S]:
    [x] = [h for s, side, h in statuses(paper) if side == "BUY" and s == str(day(paper.md, t))]
    return x


def command_events(paper: Paper) -> list[dict[str, object]]:
    rows = paper.books.db.read(
        "SELECT envelope FROM events WHERE type = ?", (EventType.OPERATOR_COMMAND.value,)
    )
    return [json.loads(r[0]) for r in rows]


@pytest.mark.asyncio
async def test_operator_lockout_then_resume(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    """The kill switch is applied at the next morning, before any decision; the
    resume a session later; the replay follows both (D7: kill switch exercised)."""
    paper = make(tmp_path, flat(), schedule, limits)
    control = with_control(paper, tmp_path)
    await paper.drive(range(BUY_AT + 1))  # the entry is proposed for BUY_AT + 1
    cid, trace = command(control, "LOCKOUT_NEW_ENTRIES", "testing the kill switch")

    rep = await paper.morning(BUY_AT + 1)
    assert [(o.command_id, o.applied) for o in rep.commands] == [(cid, True)]
    assert active(paper) == {Cause.OPERATOR}
    [enter] = [e for e in paper.books.db.risk_events() if e.cause is Cause.OPERATOR]
    assert enter.session == day(paper.md, BUY_AT + 1) and enter.actor == "operator"
    assert cid in enter.detail
    assert entry_history(paper, BUY_AT + 1) == [S.PROPOSED, S.RISK_REJECTED]
    [ev] = command_events(paper)
    assert (ev["trace_id"], ev["parent_event_id"]) == (trace, cid)  # on the operator's trace

    assert (await paper.morning(BUY_AT + 1)).commands == []  # rerun: applied once
    assert len(paper.books.db.applied_commands()) == 1
    assert (await paper.evening(BUY_AT + 1)).clean  # the engine was told

    command(control, "RESUME", "kill switch test done")
    rep = await paper.morning(BUY_AT + 2)
    assert rep.commands[0].applied and "cleared OPERATOR" in rep.commands[0].detail
    assert active(paper) == set()
    for t in range(BUY_AT + 2, len(paper.md.dates)):
        if t > BUY_AT + 2:
            await paper.morning(t)
        assert (await paper.evening(t)).clean


@pytest.mark.asyncio
async def test_cancel_pending_entries(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = make(tmp_path, flat(), schedule, limits)
    control = with_control(paper, tmp_path)
    await paper.drive(range(BUY_AT + 1))
    command(control, "CANCEL_PENDING_ENTRIES", "not today")
    rep = await paper.morning(BUY_AT + 1)
    assert rep.commands[0].detail == f"1 entry for {day(paper.md, BUY_AT + 1)} cancelled"
    assert entry_history(paper, BUY_AT + 1) == [S.PROPOSED, S.CANCELLED]
    assert rep.approved == [] and rep.outcomes == {}
    ev = await paper.evening(BUY_AT + 1)
    assert ev.fills == 0 and ev.clean  # never sent; the replay treats it as not sent
    assert active(paper) == set()  # a cancel is not a lockout


@pytest.mark.asyncio
async def test_a_command_after_the_checks_waits_for_the_next_session(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    """Applied after decisions were made, it would rewrite the order the replay assumes."""
    paper = make(tmp_path, flat(), schedule, limits)
    control = with_control(paper, tmp_path)
    await paper.drive(range(BUY_AT + 1))
    await paper.morning(BUY_AT + 1)  # entry approved and sent
    command(control, "LOCKOUT_NEW_ENTRIES", "pressed at 10:00")
    assert (await paper.morning(BUY_AT + 1)).commands == []
    assert entry_history(paper, BUY_AT + 1)[-1] is S.SUBMITTED
    assert (await paper.evening(BUY_AT + 1)).clean
    rep = await paper.morning(BUY_AT + 2)
    assert rep.commands[0].applied
    [enter] = [e for e in paper.books.db.risk_events() if e.cause is Cause.OPERATOR]
    assert enter.session == day(paper.md, BUY_AT + 2)
    assert (await paper.evening(BUY_AT + 2)).clean


@pytest.mark.asyncio
async def test_resume_is_refused_while_reconciliation_disagrees(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = make(tmp_path, flat(), schedule, limits)
    control = with_control(paper, tmp_path)
    await paper.drive(range(BUY_AT + 1))
    first = paper.books.ledger.intents()[0].intent
    stray = dataclasses.replace(first, symbol="BBB", quantity=10, signal_date=day(paper.md, 0))
    await paper.books.broker.place_order(order_request(stray))
    paper.books.broker.settle(
        stray.intent_id, session=day(paper.md, BUY_AT), filled=10, price=100.0, costs=0.0
    )
    await paper.morning(BUY_AT + 1)
    assert not (await paper.evening(BUY_AT + 1)).clean  # halted for the next session
    command(control, "RESUME", "looks fine to me")
    rep = await paper.morning(BUY_AT + 2)
    [out] = rep.commands
    assert not out.applied
    assert "RECONCILIATION: reconciliation is MISMATCH, not MATCHED" in out.detail
    assert Cause.RECONCILIATION in active(paper)
    assert command_events(paper)[0]["outcome"] == "REJECTED"


@pytest.mark.asyncio
async def test_stale_p1_data_locks_entries_until_current(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = make(tmp_path, flat(), schedule, limits)
    await paper.drive(range(BUY_AT + 1))
    d = day(paper.md, BUY_AT + 1)
    rep = await run_morning(
        paper.run, paper.books, paper.md.truncate(BUY_AT), d,
        clock=lambda: at(d, 9, 5), control_db=tmp_path / "none.db",
        p1_latest=day(paper.md, BUY_AT - 1), delay_s=0,
    )  # fmt: skip
    assert rep.data_status is DataStatus.STALE
    assert active(paper) == {Cause.STALE_DATA}
    [enter] = [e for e in paper.books.db.risk_events() if e.cause is Cause.STALE_DATA]
    assert enter.session == d
    assert entry_history(paper, BUY_AT + 1) == [S.PROPOSED, S.RISK_REJECTED]
    assert (await paper.evening(BUY_AT + 1)).clean
    await paper.morning(BUY_AT + 2)  # P1 current again: the lockout clears itself
    assert active(paper) == set()
    clear = [e for e in paper.books.db.risk_events() if e.kind is EventKind.CLEAR]
    assert [e.cause for e in clear] == [Cause.STALE_DATA]
    assert (await paper.evening(BUY_AT + 2)).clean


def test_data_status() -> None:
    a, b, c = date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6)
    assert data_status(b, b, b) is DataStatus.CURRENT
    assert data_status(b, c, b) is DataStatus.CURRENT  # P1 already has today's file
    assert data_status(b, a, b) is DataStatus.STALE  # P1 behind the panel
    assert data_status(a, b, b) is DataStatus.STALE  # the panel behind P1
    assert data_status(b, None, b) is DataStatus.UNKNOWN  # P1 unreadable


@pytest.mark.asyncio
async def test_blocked_mornings_are_recorded(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = make(tmp_path, flat(), schedule, limits)
    await paper.drive(range(BUY_AT + 1))
    with pytest.raises(OutOfOrderError):
        await paper.morning(BUY_AT + 2)  # the evening of BUY_AT + 1 has not run
    details = paper.books.ledger.step_details(day(paper.md, BUY_AT + 2))
    assert "has not completed" in details[BLOCKED]

    (tmp_path / "control.db").write_bytes(b"this is not a database" * 100)
    paper.control_db = tmp_path / "control.db"
    with pytest.raises(CommandsUnreadableError):
        await paper.morning(BUY_AT + 1)
    steps = paper.books.ledger.steps_done(day(paper.md, BUY_AT + 1))
    assert BLOCKED in steps and CHECKS not in steps
    assert entry_history(paper, BUY_AT + 1) == [S.PROPOSED]  # nothing decided
    failed = paper.books.db.read("SELECT count(*) FROM events WHERE type = 'TASK_FAILED'")
    assert failed[0][0] == 2


def test_only_trading_engine_commands_are_read(tmp_path: Path) -> None:
    control = ControlDB(tmp_path / "control.db")
    cid, _ = command(control, "SET_MODE_PAPER")
    control.record_command(
        source="control-center", mode=TradingMode.PAPER, command="PAUSE_SERVICE",
        target="market-scanner", reason="P1's own", summary="pause", trace_id=new_id(),
    )  # fmt: skip
    assert [c.command_id for c in read_commands(tmp_path / "control.db")] == [cid]
    assert read_commands(tmp_path / "absent.db") == []


@pytest.mark.asyncio
async def test_set_mode_paper_changes_nothing(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = make(tmp_path, flat(), schedule, limits)
    control = with_control(paper, tmp_path)
    await paper.drive(range(BUY_AT + 1))
    command(control, "SET_MODE_PAPER")
    [out] = (await paper.morning(BUY_AT + 1)).commands
    assert out.applied and "already PAPER" in out.detail
    assert entry_history(paper, BUY_AT + 1)[-1] is S.SUBMITTED
