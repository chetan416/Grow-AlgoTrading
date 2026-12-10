"""Groww wire formats, as documented in the curl docs (read 2026-12-10).

These models mirror Groww's JSON field names and live only inside
``growalgo.broker.groww``. Unknown fields are ignored but their *names* are
logged, so API drift is visible without trusting unvalidated data (R-17).
Values are never logged: some fields are personal data.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from growalgo.broker.errors import BrokerProtocolError

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")


class Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    # Documented fields we deliberately do not use (not logged as "unrecognised").
    IGNORED: ClassVar[frozenset[str]] = frozenset()


def parse_wire[M: Wire](model: type[M], raw: Any) -> M:
    if not isinstance(raw, dict):
        raise BrokerProtocolError(f"Groww {model.__name__}: expected a JSON object")
    unknown = set(raw) - set(model.model_fields) - model.IGNORED
    if unknown:
        log.info("Groww %s: unrecognised fields %s", model.__name__, sorted(unknown))
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        where = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        # Only field paths: pydantic messages would echo the (possibly personal) values.
        raise BrokerProtocolError(f"Groww {model.__name__}: invalid fields {where}") from None


def parse_groww_time(value: str | None) -> datetime | None:
    """Groww timestamps, normalised to UTC.

    Several documented fields carry no timezone (e.g. ``"2023-10-01T10:15:30"``).
    We interpret those as IST — an UNVERIFIED ASSUMPTION recorded for Groww
    confirmation. Values ending in ``Z`` or carrying an offset are respected.
    Unparseable values return ``None``.
    """
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed.astimezone(UTC)


class WireToken(Wire):
    IGNORED = frozenset({"tokenRefId", "sessionName", "isActive"})
    token: str = Field(min_length=1)
    expiry: str | None = None


class WireProfile(Wire):
    IGNORED = frozenset({"ucc", "vendor_user_id"})  # personal identifiers: dropped
    nse_enabled: bool
    bse_enabled: bool
    ddpi_enabled: bool = False
    active_segments: list[str] = Field(default_factory=list)


class WireEquityMargin(Wire):
    IGNORED = frozenset({"net_equity_margin_used", "cnc_margin_used", "mis_margin_used"})
    cnc_balance_available: Decimal | None = None
    mis_balance_available: Decimal | None = None


class WireMargins(Wire):
    IGNORED = frozenset({"collateral_used", "adhoc_margin", "fno_margin_details"})
    clear_cash: Decimal
    net_margin_used: Decimal
    collateral_available: Decimal = Decimal(0)
    brokerage_and_charges: Decimal = Decimal(0)
    equity_margin_details: WireEquityMargin | None = None


class WirePosition(Wire):
    IGNORED = frozenset(
        {
            "credit_quantity",
            "credit_price",
            "debit_quantity",
            "debit_price",
            "carry_forward_credit_quantity",
            "carry_forward_credit_price",
            "carry_forward_debit_quantity",
            "carry_forward_debit_price",
            "net_carry_forward_quantity",
            "net_carry_forward_price",
            "symbol_isin",
        }
    )
    trading_symbol: str
    exchange: str | None = None
    segment: str | None = None
    product: str | None = None
    quantity: int = 0
    net_price: Decimal = Decimal(0)
    realised_pnl: Decimal = Decimal(0)


class WirePositions(Wire):
    positions: list[WirePosition] = Field(default_factory=list)


class WireHolding(Wire):
    IGNORED = frozenset(
        {
            "pledge_quantity",
            "demat_locked_quantity",
            "groww_locked_quantity",
            "repledge_quantity",
            "demat_free_quantity",
            "corporate_action_additional_quantity",
            "active_demat_transfer_quantity",
        }
    )
    isin: str | None = None
    trading_symbol: str
    quantity: int
    average_price: Decimal
    t1_quantity: Decimal = Decimal(0)


class WireHoldings(Wire):
    holdings: list[WireHolding] = Field(default_factory=list)


class WireOrderStatus(Wire):
    """``/v1/order/status/...`` payload (five documented fields)."""

    groww_order_id: str | None = None
    order_status: str
    remark: str | None = None
    filled_quantity: int = 0
    order_reference_id: str | None = None


class WireOrder(WireOrderStatus):
    """``/v1/order/detail/...`` payload and ``order_list`` items."""

    IGNORED = frozenset({"deliverable_quantity", "amo_status", "trade_date"})
    trading_symbol: str | None = None
    quantity: int | None = None
    price: Decimal | None = None
    trigger_price: Decimal | None = None
    remaining_quantity: int | None = None
    average_fill_price: Decimal | None = None
    validity: str | None = None
    exchange: str | None = None
    order_type: str | None = None
    transaction_type: str | None = None
    segment: str | None = None
    product: str | None = None
    created_at: str | None = None
    exchange_time: str | None = None


class WireOrderList(Wire):
    order_list: list[WireOrder] = Field(default_factory=list)


class WireOrderAck(Wire):
    groww_order_id: str
    order_status: str
    order_reference_id: str | None = None
    remark: str | None = None
