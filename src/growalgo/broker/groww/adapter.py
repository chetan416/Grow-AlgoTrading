"""Groww implementation of :class:`BrokerPort` (read-only in M3).

Translates Groww wire models into domain types. Order placement and
cancellation deliberately raise :class:`CapabilityDisabledError` in this build:
the request builder exists and is tested, but it is wired into execution only
in M12 and activated only in M14.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from growalgo.broker.errors import BrokerProtocolError, CapabilityDisabledError
from growalgo.broker.groww.http import ApiCategory, GrowwHttp
from growalgo.broker.groww.wire import (
    WireHoldings,
    WireMargins,
    WireOrder,
    WireOrderList,
    WireOrderStatus,
    WirePositions,
    WireProfile,
    parse_groww_time,
    parse_wire,
)
from growalgo.domain.trading import (
    BROKER_ORDER_ID_PATTERN,
    ORDER_REF_PATTERN,
    AccountProfile,
    Exchange,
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

ORDER_LIST_PAGE_SIZE = 100  # documented maximum
ORDER_LIST_MAX_PAGES = 20

# Groww annexure statuses (2026-12-10) plus "OPEN", which the docs' examples use.
_STATUS_MAP: dict[str, OrderState] = {
    "NEW": OrderState.OPEN,
    "ACKED": OrderState.OPEN,
    "APPROVED": OrderState.OPEN,
    "TRIGGER_PENDING": OrderState.OPEN,
    "OPEN": OrderState.OPEN,
    "MODIFICATION_REQUESTED": OrderState.OPEN,
    "CANCELLATION_REQUESTED": OrderState.OPEN,
    "EXECUTED": OrderState.FILLED,
    "DELIVERY_AWAITED": OrderState.FILLED,
    "COMPLETED": OrderState.FILLED,
    "REJECTED": OrderState.REJECTED,
    "FAILED": OrderState.REJECTED,
    "CANCELLED": OrderState.CANCELLED,
}

_REF = re.compile(ORDER_REF_PATTERN)
_ORDER_ID = re.compile(BROKER_ORDER_ID_PATTERN)


def normalize_state(broker_status: str, filled: int, quantity: int | None) -> OrderState:
    """Fail closed: anything unrecognised or self-contradictory is UNKNOWN."""
    state = _STATUS_MAP.get(broker_status.strip().upper(), OrderState.UNKNOWN)
    if state is OrderState.OPEN and filled > 0:
        return OrderState.PARTIALLY_FILLED
    if state is OrderState.FILLED:
        if quantity is not None and filled != quantity:
            return OrderState.UNKNOWN
        if filled <= 0:
            return OrderState.UNKNOWN
    return state


def _enum_or_none[E: StrEnum](enum: type[E], value: str | None) -> E | None:
    if value is None:
        return None
    try:
        return enum(value.strip().upper())
    except ValueError:
        return None


def _ref_or_none(value: str | None) -> str | None:
    return value if value is not None and _REF.match(value) else None


def _check_order_id(value: str) -> str:
    if not _ORDER_ID.match(value):
        raise BrokerProtocolError("broker order id has an unexpected format")
    return value


def build_create_order_body(request: OrderRequest) -> dict[str, Any]:
    """``POST /v1/order/create`` body. Mirrors the SDK: price 0 for non-limit orders."""
    return {
        "trading_symbol": request.trading_symbol,
        "quantity": request.quantity,
        "price": request.limit_price if request.limit_price is not None else Decimal(0),
        "trigger_price": request.trigger_price,
        "validity": request.validity.value,
        "exchange": request.exchange.value,
        "segment": request.segment.value,
        "product": request.product.value,
        "order_type": request.order_type.value,
        "transaction_type": request.side.value,
        "order_reference_id": request.order_ref,
    }


class GrowwBroker:
    def __init__(
        self,
        http: GrowwHttp,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._http = http
        self._clock = clock

    @property
    def name(self) -> str:
        return "groww"

    async def get_profile(self) -> AccountProfile:
        raw = await self._http.get(ApiCategory.NON_TRADING, "/v1/user/detail")
        w = parse_wire(WireProfile, raw)
        return AccountProfile(
            nse_enabled=w.nse_enabled,
            bse_enabled=w.bse_enabled,
            ddpi_enabled=w.ddpi_enabled,
            active_segments=tuple(w.active_segments),
        )

    async def get_funds(self) -> Funds:
        raw = await self._http.get(ApiCategory.NON_TRADING, "/v1/margins/detail/user")
        w = parse_wire(WireMargins, raw)
        eq = w.equity_margin_details
        return Funds(
            available_cash=w.clear_cash,
            margin_used=w.net_margin_used,
            collateral_available=w.collateral_available,
            cnc_balance_available=eq.cnc_balance_available if eq else None,
            mis_balance_available=eq.mis_balance_available if eq else None,
            charges=w.brokerage_and_charges,
        )

    async def get_positions(self, segment: Segment | None = None) -> tuple[Position, ...]:
        params = {"segment": segment.value} if segment else None
        raw = await self._http.get(ApiCategory.NON_TRADING, "/v1/positions/user", params)
        w = parse_wire(WirePositions, raw)
        return tuple(
            Position(
                trading_symbol=p.trading_symbol,
                exchange=_enum_or_none(Exchange, p.exchange),
                segment=_enum_or_none(Segment, p.segment) or segment,
                product=_enum_or_none(Product, p.product),
                net_quantity=p.quantity,
                net_price=p.net_price,
                realised_pnl=p.realised_pnl,
            )
            for p in w.positions
        )

    async def get_holdings(self) -> tuple[Holding, ...]:
        raw = await self._http.get(ApiCategory.NON_TRADING, "/v1/holdings/user")
        w = parse_wire(WireHoldings, raw)
        return tuple(
            Holding(
                isin=h.isin,
                trading_symbol=h.trading_symbol,
                quantity=h.quantity,
                average_price=h.average_price,
                t1_quantity=h.t1_quantity,
            )
            for h in w.holdings
        )

    async def get_order(self, order_ref: str, segment: Segment) -> OrderSnapshot:
        if not _REF.match(order_ref):
            raise ValueError("order_ref does not match ORDER_REF_PATTERN")
        params = {"segment": segment.value}
        raw = await self._http.get(
            ApiCategory.NON_TRADING, f"/v1/order/status/reference/{order_ref}", params
        )
        status = parse_wire(WireOrderStatus, raw)
        if status.groww_order_id is None:
            return self._snapshot(status, fallback_ref=order_ref)
        order_id = _check_order_id(status.groww_order_id)
        detail_raw = await self._http.get(
            ApiCategory.NON_TRADING, f"/v1/order/detail/{order_id}", params
        )
        return self._snapshot(parse_wire(WireOrder, detail_raw), fallback_ref=order_ref)

    async def list_orders(self, segment: Segment) -> tuple[OrderSnapshot, ...]:
        out: list[OrderSnapshot] = []
        for page in range(ORDER_LIST_MAX_PAGES):
            params: dict[str, str | int] = {
                "segment": segment.value,
                "page": page,
                "page_size": ORDER_LIST_PAGE_SIZE,
            }
            raw = await self._http.get(ApiCategory.NON_TRADING, "/v1/order/list", params)
            batch = parse_wire(WireOrderList, raw).order_list
            out.extend(self._snapshot(o) for o in batch)
            if len(batch) < ORDER_LIST_PAGE_SIZE:
                return tuple(out)
        raise BrokerProtocolError(
            f"order list exceeded {ORDER_LIST_MAX_PAGES * ORDER_LIST_PAGE_SIZE} orders"
        )

    async def place_order(self, request: OrderRequest) -> OrderAck:
        raise CapabilityDisabledError(
            "Groww order placement is disabled in this build (wired in M12, activated in M14)"
        )

    async def cancel_order(self, broker_order_id: str, segment: Segment) -> OrderAck:
        raise CapabilityDisabledError(
            "Groww order cancellation is disabled in this build (wired in M12)"
        )

    def _snapshot(self, w: WireOrderStatus, *, fallback_ref: str | None = None) -> OrderSnapshot:
        detail = w if isinstance(w, WireOrder) else None
        quantity = detail.quantity if detail else None
        order_id = w.groww_order_id
        return OrderSnapshot(
            order_ref=_ref_or_none(w.order_reference_id) or fallback_ref,
            broker_order_id=order_id if order_id and _ORDER_ID.match(order_id) else None,
            state=normalize_state(w.order_status, w.filled_quantity, quantity),
            broker_status=w.order_status,
            trading_symbol=detail.trading_symbol if detail else None,
            side=_enum_or_none(Side, detail.transaction_type) if detail else None,
            quantity=quantity,
            filled_quantity=w.filled_quantity,
            average_fill_price=detail.average_fill_price if detail else None,
            remark=w.remark,
            created_at=parse_groww_time(detail.created_at) if detail else None,
            observed_at=self._clock(),
        )
