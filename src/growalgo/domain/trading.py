"""Broker-neutral order and portfolio types (ADR-0004).

These are the only order/portfolio shapes the rest of the engine sees. Broker
adapters translate their wire formats into these types; strategies, risk and
portfolio code never see a Groww field name.

Money is always ``Decimal`` in rupees. Timestamps are timezone-aware UTC.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ORDER_REF_PATTERN = r"^[A-Za-z0-9]{8,20}$"
"""Our order references: a strict subset of Groww's rule (8-20 alnum, <= 2 hyphens)."""

BROKER_ORDER_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class Exchange(StrEnum):
    NSE = "NSE"
    BSE = "BSE"


class Segment(StrEnum):
    CASH = "CASH"
    FNO = "FNO"


class Product(StrEnum):
    CNC = "CNC"  # delivery
    MIS = "MIS"  # intraday
    NRML = "NRML"  # F&O carry-forward


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"  # stop-loss limit
    SL_M = "SL_M"  # stop-loss market


class Validity(StrEnum):
    DAY = "DAY"


class OrderState(StrEnum):
    """Normalised order lifecycle. Broker-specific statuses map onto these."""

    OPEN = "OPEN"  # accepted, working, nothing filled
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"  # may carry a partial fill
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"  # unrecognised or inconsistent: treat as working and alert

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL


_TERMINAL = frozenset({OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED})


def _require_utc(value: datetime) -> datetime:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("timestamp must be timezone-aware UTC")
    return value


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OrderRequest(_Frozen):
    """A fully specified order the risk engine has approved for submission."""

    order_ref: str = Field(pattern=ORDER_REF_PATTERN)
    trading_symbol: str = Field(min_length=1, max_length=64)
    exchange: Exchange
    segment: Segment
    product: Product
    side: Side
    order_type: OrderType
    quantity: int = Field(gt=0)
    limit_price: Decimal | None = Field(default=None, gt=0)
    trigger_price: Decimal | None = Field(default=None, gt=0)
    validity: Validity = Validity.DAY

    @model_validator(mode="after")
    def _prices_match_type(self) -> Self:
        needs_limit = self.order_type in (OrderType.LIMIT, OrderType.SL)
        needs_trigger = self.order_type in (OrderType.SL, OrderType.SL_M)
        if needs_limit != (self.limit_price is not None):
            raise ValueError(f"{self.order_type} order: limit_price required={needs_limit}")
        if needs_trigger != (self.trigger_price is not None):
            raise ValueError(f"{self.order_type} order: trigger_price required={needs_trigger}")
        return self


class OrderAck(_Frozen):
    """The broker's immediate answer to a submission or cancellation."""

    order_ref: str | None = Field(default=None, pattern=ORDER_REF_PATTERN)
    broker_order_id: str = Field(pattern=BROKER_ORDER_ID_PATTERN)
    state: OrderState
    broker_status: str
    remark: str | None = None


class OrderSnapshot(_Frozen):
    """What the broker reports about one order at ``observed_at``."""

    order_ref: str | None = Field(default=None, pattern=ORDER_REF_PATTERN)
    broker_order_id: str | None = Field(default=None, pattern=BROKER_ORDER_ID_PATTERN)
    state: OrderState
    broker_status: str
    trading_symbol: str | None = None
    side: Side | None = None
    quantity: int | None = Field(default=None, ge=0)
    filled_quantity: int = Field(default=0, ge=0)
    average_fill_price: Decimal | None = None
    remark: str | None = None
    created_at: datetime | None = None
    observed_at: datetime

    @field_validator("created_at", "observed_at")
    @classmethod
    def _timestamps_utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _require_utc(value)


class Position(_Frozen):
    trading_symbol: str
    exchange: Exchange | None = None
    segment: Segment | None = None
    product: Product | None = None
    net_quantity: int
    net_price: Decimal
    realised_pnl: Decimal = Decimal(0)


class Holding(_Frozen):
    isin: str | None = None
    trading_symbol: str
    quantity: int
    average_price: Decimal
    t1_quantity: Decimal = Decimal(0)


class Funds(_Frozen):
    available_cash: Decimal
    margin_used: Decimal
    collateral_available: Decimal = Decimal(0)
    cnc_balance_available: Decimal | None = None
    mis_balance_available: Decimal | None = None
    charges: Decimal = Decimal(0)


class AccountProfile(_Frozen):
    """Capabilities only. Personal identifiers (UCC, vendor ID) are deliberately not kept."""

    nse_enabled: bool
    bse_enabled: bool
    ddpi_enabled: bool
    active_segments: tuple[str, ...]
