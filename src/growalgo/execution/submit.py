"""Submitting one approved intent (M10 §3.5; CLAUDE.md §5D, §8; ADR-0007 §2).

The order of operations is the safety argument:

1. The intent must be ``RISK_APPROVED``.
2. The approval is **consumed** (single use, checked against the intent's
   content and mode, inside a transaction). A refused approval ends the intent
   as ``EXPIRED`` with the reasons; nothing is sent.
3. The intent is written ``SUBMITTING`` **before** the broker is called. A
   crash after this point leaves a record that says "maybe sent".
4. The broker is called **once**:

   - acknowledged → ``SUBMITTED``;
   - provably not sent (unavailable, rate-limited, auth, permission) → ``NOT_SENT``;
   - explicitly rejected → ``BROKER_REJECTED``;
   - anything else (timeout, duplicate reference, an unreadable reply, an
     unexpected exception) → ``UNKNOWN_PENDING_RECON``, then the order is looked
     up **by its reference** (never resent): found → ``SUBMITTED``, not found →
     ``RECON_NOT_FOUND``, which stays blocked for review.

The order reference is the intent ID: deterministic, so a restarted process can
always ask the broker about it.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import ROUND_FLOOR, Decimal

from growalgo.broker.errors import (
    BrokerAuthError,
    BrokerPermissionError,
    BrokerRateLimitedError,
    BrokerRejectedError,
    BrokerUnavailableError,
)
from growalgo.broker.ports import BrokerPort
from growalgo.broker.recovery import find_submitted_order
from growalgo.domain.trading import OrderRequest, OrderType, Segment
from growalgo.execution.lifecycle import IntentStatus
from growalgo.observability.events import ErrorInfo, EventType, Outcome
from growalgo.risk.approvals import ApprovalRefusedError
from growalgo.risk.model import OrderIntent
from growalgo.storage.paper_ledger import PaperLedger

S = IntentStatus
CONSUMER = "execution-manager"
log = logging.getLogger("growalgo.execution")
NOT_SENT_ERRORS = (BrokerUnavailableError, BrokerRateLimitedError, BrokerAuthError,
                   BrokerPermissionError)  # fmt: skip


def order_request(intent: OrderIntent) -> OrderRequest:
    """The broker order for an intent. A buy limit is rounded **down** to the paisa,
    so the order can never pay more than risk approved. (NSE tick sizes are not
    applied here: UNVERIFIED for live, M13.)"""
    limit = None
    if intent.limit_price is not None:
        limit = Decimal(repr(intent.limit_price)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
        if not math.isfinite(intent.limit_price) or limit <= 0:
            raise ValueError("limit price must be positive")
    return OrderRequest(
        order_ref=intent.intent_id,
        trading_symbol=intent.symbol,
        exchange=intent.exchange,
        segment=intent.segment,
        product=intent.product,
        side=intent.side,
        order_type=OrderType.MARKET if limit is None else OrderType.LIMIT,
        quantity=intent.quantity,
        limit_price=limit,
    )


async def submit(  # noqa: PLR0913 - keyword-only wiring and test hooks
    ledger: PaperLedger,
    broker: BrokerPort,
    intent: OrderIntent,
    *,
    approval_id: str,
    now: datetime,
    lookups: int = 3,
    delay_s: float = 2.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> IntentStatus:
    iid = intent.intent_id
    current = ledger.status(iid)
    if current is not S.RISK_APPROVED:
        raise ValueError(f"{iid} is {current}; only a RISK_APPROVED intent is submitted")
    try:
        ledger.db.consume(approval_id, intent, now=now, consumer=CONSUMER)
    except ApprovalRefusedError as exc:
        reasons = ", ".join(r.value for r in exc.reasons)
        ledger.set_status(iid, S.EXPIRED, at=now, detail=f"approval refused: {reasons}")
        return S.EXPIRED
    request = order_request(intent)
    ledger.set_status(iid, S.SUBMITTING, at=now, detail=request.order_type.value)
    try:
        ack = await broker.place_order(request)
    except NOT_SENT_ERRORS as exc:
        ledger.set_status(iid, S.NOT_SENT, at=now, detail=f"{type(exc).__name__}: {exc}")
        return S.NOT_SENT
    except BrokerRejectedError as exc:
        ledger.set_status(iid, S.BROKER_REJECTED, at=now, detail=f"{exc.code}: {exc}")
        _note(ledger, intent, EventType.BROKER_RESPONSE, Outcome.REJECTED, f"{iid}: {exc}", now)
        return S.BROKER_REJECTED
    except Exception as exc:  # noqa: BLE001 - every other outcome is unknown, never resent
        return await _reconcile(ledger, broker, intent, now, exc, lookups, delay_s, sleep)
    ledger.set_status(iid, S.SUBMITTED, at=now, detail=ack.broker_order_id)
    _note(
        ledger,
        intent,
        EventType.ORDER_SUBMITTED,
        Outcome.OK,
        f"{intent.side.value} {intent.quantity} {intent.symbol} submitted to {broker.name}",
        now,
        broker_order_id=ack.broker_order_id,
    )
    return S.SUBMITTED


async def _reconcile(  # noqa: PLR0913, PLR0917 - internal
    ledger: PaperLedger,
    broker: BrokerPort,
    intent: OrderIntent,
    now: datetime,
    exc: Exception,
    lookups: int,
    delay_s: float,
    sleep: Callable[[float], Awaitable[None]],
) -> IntentStatus:
    iid = intent.intent_id
    ledger.set_status(iid, S.UNKNOWN_PENDING_RECON, at=now, detail=f"{type(exc).__name__}: {exc}")
    _note(
        ledger,
        intent,
        EventType.ORDER_UNKNOWN,
        Outcome.ERROR,
        f"{iid}: outcome unknown ({type(exc).__name__}); looking it up, not resending",
        now,
        error=ErrorInfo(category="BROKER", code=getattr(exc, "code", None), message=str(exc)[:900]),
    )
    try:
        found = await find_submitted_order(
            broker, iid, Segment.CASH, lookups=lookups, delay_s=delay_s, sleep=sleep
        )
    except Exception:  # noqa: BLE001 - a failed lookup leaves the intent unknown
        return S.UNKNOWN_PENDING_RECON
    if found is None:
        ledger.set_status(iid, S.RECON_NOT_FOUND, at=now, detail=f"{lookups} lookups")
        return S.RECON_NOT_FOUND
    ledger.set_status(
        iid, S.SUBMITTED, at=now, detail=f"found by reference: {found.broker_order_id}"
    )
    return S.SUBMITTED


def _note(  # noqa: PLR0913, PLR0917 - an envelope's facts
    ledger: PaperLedger,
    intent: OrderIntent,
    type_: EventType,
    outcome: Outcome,
    summary: str,
    at: datetime,
    *,
    broker_order_id: str | None = None,
    error: ErrorInfo | None = None,
) -> None:
    """Observability must never break the order path: the status rows above are
    the record; an event that fails to write is logged and skipped."""
    try:
        ledger.note(
            intent, type_, outcome, summary, at=at, broker_order_id=broker_order_id, error=error
        )
    except Exception:
        log.warning("could not record %s for %s", type_.value, intent.intent_id, exc_info=True)
