"""Deterministic in-memory broker for tests and (from M10) paper trading.

It behaves like a broker that keeps orders keyed by our ``order_ref``:
duplicates are refused (like Groww's GA007), fills are applied explicitly by
the test or simulator, and failures are injected on demand. ``calls`` records
every port method invoked, so tests can prove that nothing was resubmitted.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from growalgo.broker.errors import (
    BrokerNotFoundError,
    BrokerRejectedError,
    BrokerUnavailableError,
    DuplicateOrderRefError,
    OrderOutcomeUnknownError,
)
from growalgo.domain.trading import (
    AccountProfile,
    Funds,
    Holding,
    OrderAck,
    OrderRequest,
    OrderSnapshot,
    OrderState,
    Position,
    Product,
    Segment,
    Side,
)


class Fault(StrEnum):
    """What the next ``place_order`` call should experience."""

    NOT_SENT = "NOT_SENT"  # connection failed: order never reached the broker
    REJECT = "REJECT"  # broker refuses synchronously: order not created
    ACCEPTED_THEN_TIMEOUT = "ACCEPTED_THEN_TIMEOUT"  # broker created it, we never heard back


@dataclass
class _Order:
    request: OrderRequest
    broker_order_id: str
    state: OrderState = OrderState.OPEN
    filled: int = 0
    fill_value: Decimal = Decimal(0)
    remark: str | None = None

    @property
    def average_fill_price(self) -> Decimal | None:
        return None if self.filled == 0 else self.fill_value / self.filled


@dataclass
class _PositionBook:
    quantity: int = 0
    cost: Decimal = Decimal(0)  # signed cost of the open quantity
    realised: Decimal = Decimal(0)


@dataclass
class FakeBroker:
    profile: AccountProfile = field(
        default_factory=lambda: AccountProfile(
            nse_enabled=True, bse_enabled=False, ddpi_enabled=False, active_segments=("CASH",)
        )
    )
    funds: Funds = field(
        default_factory=lambda: Funds(available_cash=Decimal(100_000), margin_used=Decimal(0))
    )
    holdings: tuple[Holding, ...] = ()
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    calls: list[str] = field(default_factory=list)
    _orders: dict[str, _Order] = field(default_factory=dict)
    _faults: list[Fault] = field(default_factory=list)
    _positions: dict[tuple[str, Product], _PositionBook] = field(default_factory=dict)
    _ids: itertools.count[int] = field(default_factory=lambda: itertools.count(1))

    @property
    def name(self) -> str:
        return "fake"

    # --- fault injection and simulation hooks -------------------------------

    def inject(self, *faults: Fault) -> None:
        self._faults.extend(faults)

    def fill(self, order_ref: str, quantity: int, price: Decimal) -> None:
        order = self._orders[order_ref]
        if order.state.is_terminal or quantity <= 0:
            raise ValueError("cannot fill a terminal order or a non-positive quantity")
        if order.filled + quantity > order.request.quantity:
            raise ValueError("fill exceeds order quantity")
        order.filled += quantity
        order.fill_value += price * quantity
        order.state = (
            OrderState.FILLED
            if order.filled == order.request.quantity
            else OrderState.PARTIALLY_FILLED
        )
        self._book(order.request, quantity, price)

    def reject(self, order_ref: str, remark: str = "rejected by fake RMS") -> None:
        order = self._orders[order_ref]
        if order.state.is_terminal:
            raise ValueError("order already terminal")
        order.state, order.remark = OrderState.REJECTED, remark

    def _book(self, req: OrderRequest, quantity: int, price: Decimal) -> None:
        book = self._positions.setdefault((req.trading_symbol, req.product), _PositionBook())
        signed = quantity if req.side is Side.BUY else -quantity
        if book.quantity == 0 or (book.quantity > 0) == (signed > 0):
            book.quantity += signed
            book.cost += price * signed
            return
        closing = min(abs(signed), abs(book.quantity))
        avg = book.cost / book.quantity
        direction = 1 if book.quantity > 0 else -1
        book.realised += (price - avg) * closing * direction
        book.quantity -= closing * direction
        book.cost = avg * book.quantity
        remainder = abs(signed) - closing
        if remainder:
            book.quantity = remainder * (1 if signed > 0 else -1)
            book.cost = price * book.quantity

    # --- BrokerPort ----------------------------------------------------------

    async def get_profile(self) -> AccountProfile:
        self.calls.append("get_profile")
        return self.profile

    async def get_funds(self) -> Funds:
        self.calls.append("get_funds")
        return self.funds

    async def get_positions(self, segment: Segment | None = None) -> tuple[Position, ...]:
        self.calls.append("get_positions")
        return tuple(
            Position(
                trading_symbol=symbol,
                product=product,
                segment=Segment.CASH,
                net_quantity=b.quantity,
                net_price=(b.cost / b.quantity) if b.quantity else Decimal(0),
                realised_pnl=b.realised,
            )
            for (symbol, product), b in sorted(self._positions.items())
            if segment in (None, Segment.CASH)
        )

    async def get_holdings(self) -> tuple[Holding, ...]:
        self.calls.append("get_holdings")
        return self.holdings

    async def get_order(self, order_ref: str, segment: Segment) -> OrderSnapshot:
        self.calls.append("get_order")
        order = self._orders.get(order_ref)
        if order is None or order.request.segment is not segment:
            raise BrokerNotFoundError(f"order {order_ref} not found", code="GA004")
        return self._snapshot(order)

    async def list_orders(self, segment: Segment) -> tuple[OrderSnapshot, ...]:
        self.calls.append("list_orders")
        return tuple(
            self._snapshot(o) for o in self._orders.values() if o.request.segment is segment
        )

    async def place_order(self, request: OrderRequest) -> OrderAck:
        self.calls.append("place_order")
        fault = self._faults.pop(0) if self._faults else None
        if fault is Fault.NOT_SENT:
            raise BrokerUnavailableError("fake: connection not established")
        if request.order_ref in self._orders:
            raise DuplicateOrderRefError("fake: duplicate order reference id", code="GA007")
        if fault is Fault.REJECT:
            raise BrokerRejectedError("fake: bad request", code="GA001")
        order = _Order(request=request, broker_order_id=f"FAKE{next(self._ids):08d}")
        self._orders[request.order_ref] = order
        if fault is Fault.ACCEPTED_THEN_TIMEOUT:
            raise OrderOutcomeUnknownError("fake: read timeout after sending")
        return OrderAck(
            order_ref=request.order_ref,
            broker_order_id=order.broker_order_id,
            state=order.state,
            broker_status=order.state.value,
        )

    async def cancel_order(self, broker_order_id: str, segment: Segment) -> OrderAck:
        self.calls.append("cancel_order")
        order = next(
            (o for o in self._orders.values() if o.broker_order_id == broker_order_id), None
        )
        if order is None or order.request.segment is not segment:
            raise BrokerNotFoundError(f"order {broker_order_id} not found", code="GA004")
        if order.state.is_terminal:
            raise BrokerRejectedError("fake: order already terminal", code="GA006")
        order.state = OrderState.CANCELLED
        return OrderAck(
            order_ref=order.request.order_ref,
            broker_order_id=broker_order_id,
            state=order.state,
            broker_status=order.state.value,
        )

    def _snapshot(self, order: _Order) -> OrderSnapshot:
        req = order.request
        return OrderSnapshot(
            order_ref=req.order_ref,
            broker_order_id=order.broker_order_id,
            state=order.state,
            broker_status=order.state.value,
            trading_symbol=req.trading_symbol,
            side=req.side,
            quantity=req.quantity,
            filled_quantity=order.filled,
            average_fill_price=order.average_fill_price,
            remark=order.remark,
            observed_at=self.clock(),
        )
