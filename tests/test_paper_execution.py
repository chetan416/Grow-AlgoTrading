"""Paper broker and the submission path (M10 step 3). Every fault, nothing resent."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from growalgo.broker.errors import OrderOutcomeUnknownError
from growalgo.broker.fake import Fault
from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import OrderRequest, OrderState, OrderType, Segment, Side
from growalgo.execution.lifecycle import IntentStatus
from growalgo.execution.submit import order_request, submit
from growalgo.paper.broker import PaperBroker
from growalgo.risk.approvals import authorize
from growalgo.risk.model import OrderIntent
from growalgo.storage.paper_ledger import IntentRecord, PaperLedger
from growalgo.storage.trading_db import TradingDB
from test_risk_gateway import CONFIG_HASH, LIMITS, SESSION, Calendar, at, ctx
from test_risk_gateway import intent as make_intent

S = IntentStatus
NOW = at(9, 2)


async def no_sleep(_: float) -> None:
    return None


@pytest.fixture
def ledger(tmp_path: Path) -> PaperLedger:
    led = PaperLedger(TradingDB(tmp_path / "trading.db", TradingMode.PAPER))
    led.open_account(capital_inr=1_000_000.0, start=SESSION, at=NOW)
    return led


def approved(ledger: PaperLedger, **kw: Any) -> tuple[OrderIntent, str]:
    """An intent proposed, then risk-approved through the real M9 gateway."""
    i = make_intent(**kw)
    ledger.propose([IntentRecord(i, 10.0)], at=NOW)
    auth = authorize(
        ledger.db,
        i,
        context=ctx(mode=TradingMode.PAPER, now=NOW),
        limits=LIMITS,
        config_hash=CONFIG_HASH,
        calendar=Calendar(),
    )
    assert auth.approval is not None, [e.rule_id for e in auth.decision.failed]
    ledger.set_status(i.intent_id, S.RISK_APPROVED, at=NOW, detail=auth.decision_id)
    return i, auth.approval.approval_id


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def go(ledger: PaperLedger, broker: Any, i: OrderIntent, approval_id: str, **kw: Any) -> S:
    coro = submit(ledger, broker, i, approval_id=approval_id, now=NOW, sleep=no_sleep, **kw)
    return asyncio.run(coro)


def test_submitted_then_filled_at_settlement(ledger: PaperLedger) -> None:
    broker = PaperBroker(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    assert go(ledger, broker, i, aid) is S.SUBMITTED
    assert [s for s, _ in ledger.history(i.intent_id)] == [
        S.PROPOSED, S.RISK_APPROVED, S.SUBMITTING, S.SUBMITTED,
    ]  # fmt: skip
    snap = run(broker.get_order(i.intent_id, Segment.CASH))
    assert snap.state is OrderState.OPEN and snap.order_ref == i.intent_id
    assert broker.settle(i.intent_id, session=SESSION, filled=100, price=500.5, costs=60.0) is (
        OrderState.FILLED
    )
    [h] = run(broker.get_holdings())
    assert (h.trading_symbol, h.quantity, h.average_price) == ("AAA", 100, Decimal("500.5"))
    funds = run(broker.get_funds())
    assert funds.available_cash == Decimal(1_000_000) - Decimal("50050") - Decimal(60)
    with pytest.raises(ValueError, match="already FILLED"):
        broker.settle(i.intent_id, session=SESSION, filled=100, price=500.5, costs=60.0)


def test_an_approval_is_used_once(ledger: PaperLedger) -> None:
    broker = PaperBroker(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    go(ledger, broker, i, aid)
    with pytest.raises(ValueError, match="only a RISK_APPROVED intent"):
        go(ledger, broker, i, aid)
    assert broker.calls.count("place_order") == 1


def test_an_expired_approval_sends_nothing(ledger: PaperLedger) -> None:
    broker = PaperBroker(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    late = NOW + timedelta(seconds=LIMITS.approval_ttl_seconds + 1)
    status = run(submit(ledger, broker, i, approval_id=aid, now=late, sleep=no_sleep))
    assert status is S.EXPIRED and broker.calls == []
    assert "EXPIRED" in ledger.history(i.intent_id)[-1][1]


@pytest.mark.parametrize(
    ("fault", "status", "at_broker"),
    [
        (Fault.NOT_SENT, S.NOT_SENT, False),
        (Fault.REJECT, S.BROKER_REJECTED, False),
        (Fault.ACCEPTED_THEN_TIMEOUT, S.SUBMITTED, True),  # found by reference
    ],
)
def test_faults_are_recorded_and_never_resent(
    ledger: PaperLedger, fault: Fault, status: S, at_broker: bool
) -> None:
    broker = PaperBroker(ledger, clock=lambda: NOW)
    broker.inject(fault)
    i, aid = approved(ledger)
    assert go(ledger, broker, i, aid) is status
    assert broker.calls.count("place_order") == 1
    orders = run(broker.list_orders(Segment.CASH))
    assert (len(orders) == 1) is at_broker
    if fault is Fault.ACCEPTED_THEN_TIMEOUT:
        assert S.UNKNOWN_PENDING_RECON in [s for s, _ in ledger.history(i.intent_id)]


def test_duplicate_reference_is_adopted_not_resent(ledger: PaperLedger) -> None:
    """A crash after the broker accepted but before we recorded it: the restarted
    submission hits GA007 and looks the order up instead of sending again."""
    broker = PaperBroker(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    run(broker.place_order(order_request(i)))  # the "lost" first submission
    assert go(ledger, broker, i, aid) is S.SUBMITTED
    assert broker.calls.count("place_order") == 2  # the lost one and the refused one
    assert len(run(broker.list_orders(Segment.CASH))) == 1


class _BlackHole(PaperBroker):
    """Times out and never shows the order: the worst case."""

    async def place_order(self, request: OrderRequest) -> Any:
        self.calls.append("place_order")
        raise OrderOutcomeUnknownError("timeout")


def test_unknown_and_not_found_stays_blocked(ledger: PaperLedger) -> None:
    broker = _BlackHole(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    assert go(ledger, broker, i, aid, lookups=3) is S.RECON_NOT_FOUND
    assert broker.calls.count("place_order") == 1 and broker.calls.count("get_order") == 3


def test_a_day_order_partly_filled_is_cancelled_with_its_fill(ledger: PaperLedger) -> None:
    broker = PaperBroker(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    go(ledger, broker, i, aid)
    state = broker.settle(i.intent_id, session=SESSION, filled=40, price=500.0, costs=20.0)
    snap = run(broker.get_order(i.intent_id, Segment.CASH))
    assert state is OrderState.CANCELLED and snap.filled_quantity == 40


def test_cancel_and_cash_only(ledger: PaperLedger) -> None:
    broker = PaperBroker(ledger, clock=lambda: NOW)
    i, aid = approved(ledger)
    go(ledger, broker, i, aid)
    ack = run(broker.cancel_order("PAPER" + i.intent_id, Segment.CASH))
    assert ack.state is OrderState.CANCELLED
    assert run(broker.list_orders(Segment.FNO)) == ()


def test_order_request_never_pays_more_than_approved() -> None:
    i = make_intent(limit_price=512.349)
    req = order_request(i)
    assert (req.order_type, req.limit_price) == (OrderType.LIMIT, Decimal("512.34"))
    assert req.order_ref == i.intent_id and req.side is Side.BUY
    assert order_request(make_intent()).order_type is OrderType.MARKET


def test_a_failing_event_log_does_not_stop_the_order_path(
    ledger: PaperLedger, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("event store down")

    monkeypatch.setattr(ledger, "note", boom)
    broker = PaperBroker(ledger, clock=lambda: NOW)
    broker.inject(Fault.ACCEPTED_THEN_TIMEOUT)
    i, aid = approved(ledger)
    assert go(ledger, broker, i, aid) is S.SUBMITTED  # still reconciled by reference
    assert broker.calls.count("place_order") == 1
