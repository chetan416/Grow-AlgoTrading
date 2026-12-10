"""Broker-neutral pieces: domain types, order refs, rate limiter, fake broker, recovery."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from growalgo.broker.errors import (
    BrokerRateLimitedError,
    BrokerRejectedError,
    BrokerUnavailableError,
    DuplicateOrderRefError,
    OrderOutcomeUnknownError,
)
from growalgo.broker.fake import FakeBroker, Fault
from growalgo.broker.order_ref import intent_key, make_order_ref
from growalgo.broker.ports import BrokerPort
from growalgo.broker.ratelimit import SlidingWindowLimiter, Window
from growalgo.broker.recovery import find_submitted_order
from growalgo.domain.trading import (
    ORDER_REF_PATTERN,
    Exchange,
    OrderRequest,
    OrderSnapshot,
    OrderState,
    OrderType,
    Product,
    Segment,
    Side,
)

NOW = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


def request(
    ref: str = "REFAAAAAAAAAAAAAAAAA",
    *,
    side: Side = Side.BUY,
    qty: int = 10,
    order_type: OrderType = OrderType.LIMIT,
    limit: str | None = "100.05",
) -> OrderRequest:
    return OrderRequest(
        order_ref=ref,
        trading_symbol="INFY",
        exchange=Exchange.NSE,
        segment=Segment.CASH,
        product=Product.CNC,
        side=side,
        order_type=order_type,
        quantity=qty,
        limit_price=Decimal(limit) if limit else None,
    )


# --- domain ------------------------------------------------------------------


class TestOrderRequest:
    def test_valid_limit_order(self) -> None:
        assert request().limit_price == Decimal("100.05")

    @pytest.mark.parametrize(
        ("order_type", "limit", "trigger"),
        [
            (OrderType.LIMIT, None, None),
            (OrderType.MARKET, "100", None),
            (OrderType.SL, "100", None),
            (OrderType.SL_M, None, None),
            (OrderType.SL_M, "100", "99"),
        ],
    )
    def test_price_fields_must_match_order_type(
        self, order_type: OrderType, limit: str | None, trigger: str | None
    ) -> None:
        with pytest.raises(ValidationError):
            OrderRequest(
                order_ref="REFAAAAAAAAAAAAAAAAA",
                trading_symbol="INFY",
                exchange=Exchange.NSE,
                segment=Segment.CASH,
                product=Product.CNC,
                side=Side.BUY,
                order_type=order_type,
                quantity=1,
                limit_price=Decimal(limit) if limit else None,
                trigger_price=Decimal(trigger) if trigger else None,
            )

    @pytest.mark.parametrize("ref", ["short", "has-hyphen-0000", "A" * 21, "spaces in ref 12"])
    def test_order_ref_pattern(self, ref: str) -> None:
        with pytest.raises(ValidationError):
            request(ref)

    def test_quantity_positive(self) -> None:
        with pytest.raises(ValidationError):
            request(qty=0)

    def test_frozen(self) -> None:
        with pytest.raises(ValidationError):
            request().quantity = 5


def test_snapshot_requires_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    with pytest.raises(ValidationError):
        OrderSnapshot(state=OrderState.OPEN, broker_status="OPEN", observed_at=NOW.astimezone(ist))


def test_terminal_states() -> None:
    assert {s for s in OrderState if s.is_terminal} == {
        OrderState.FILLED,
        OrderState.CANCELLED,
        OrderState.REJECTED,
    }


# --- order references ----------------------------------------------------------


class TestOrderRef:
    def test_deterministic_and_well_formed(self) -> None:
        key = intent_key("orb_v1", "01JF0000000000000000000000", "entry")
        ref = make_order_ref(key)
        assert ref == make_order_ref(key)
        assert len(ref) == 20
        assert re.fullmatch(r"[A-Z2-7]{20}", ref)
        assert re.fullmatch(ORDER_REF_PATTERN, ref)

    def test_attempt_changes_ref(self) -> None:
        a = make_order_ref(intent_key("s", "sig", "entry", 0))
        b = make_order_ref(intent_key("s", "sig", "entry", 1))
        assert a != b

    @pytest.mark.parametrize("bad", ["", "a|b", "x" * 65, "has space"])
    def test_rejects_bad_parts(self, bad: str) -> None:
        with pytest.raises(ValueError, match="intent key parts"):
            intent_key(bad, "sig", "entry")

    def test_rejects_negative_attempt_and_empty_key(self) -> None:
        with pytest.raises(ValueError, match="attempt"):
            intent_key("s", "sig", "entry", -1)
        with pytest.raises(ValueError, match="empty"):
            make_order_ref("")


# --- rate limiter --------------------------------------------------------------


def _assert_within(times: list[float], window: Window) -> None:
    for i in range(len(times) - window.limit):
        assert times[i + window.limit] - times[i] >= window.seconds - 1e-9


class TestRateLimiter:
    @pytest.mark.asyncio
    async def test_burst_respects_every_window(self) -> None:
        clock = FakeClock()
        windows = [Window(4, 1), Window(24, 60)]
        limiter = SlidingWindowLimiter(windows, now=clock.now, sleep=clock.sleep)
        times: list[float] = []
        for _ in range(60):
            await limiter.acquire()
            times.append(clock.t)
        for w in windows:
            _assert_within(times, w)
        assert times[3] == 0.0  # first four immediately
        assert times[4] == pytest.approx(1.0)

    @pytest.mark.asyncio
    async def test_concurrent_callers_serialised(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter([Window(2, 1)], now=clock.now, sleep=clock.sleep)
        times: list[float] = []

        async def call() -> None:
            await limiter.acquire()
            times.append(clock.t)

        await asyncio.gather(*(call() for _ in range(7)))
        _assert_within(sorted(times), Window(2, 1))

    @pytest.mark.asyncio
    async def test_max_wait_raises_instead_of_sleeping(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter([Window(1, 3600)], now=clock.now, sleep=clock.sleep)
        await limiter.acquire()
        with pytest.raises(BrokerRateLimitedError):
            await limiter.acquire(max_wait=5)
        assert clock.sleeps == []

    def test_scaled_and_invalid_windows(self) -> None:
        assert Window(10, 1).scaled(0.8) == Window(8, 1)
        assert Window(1, 1).scaled(0.5) == Window(1, 1)
        with pytest.raises(ValueError):
            Window(0, 1)
        with pytest.raises(ValueError):
            SlidingWindowLimiter([])


# --- fake broker and recovery --------------------------------------------------


def fake() -> FakeBroker:
    return FakeBroker(clock=lambda: NOW)


def test_fake_satisfies_port() -> None:
    assert isinstance(fake(), BrokerPort)


class TestFakeBroker:
    @pytest.mark.asyncio
    async def test_place_and_duplicate(self) -> None:
        b = fake()
        ack = await b.place_order(request())
        assert ack.state is OrderState.OPEN
        with pytest.raises(DuplicateOrderRefError) as exc:
            await b.place_order(request())
        assert exc.value.code == "GA007"

    @pytest.mark.asyncio
    async def test_fills_and_positions(self) -> None:
        b = fake()
        await b.place_order(request("BUYAAAAAAAAAAAAAAAAA", qty=10))
        b.fill("BUYAAAAAAAAAAAAAAAAA", 4, Decimal(100))
        snap = await b.get_order("BUYAAAAAAAAAAAAAAAAA", Segment.CASH)
        assert snap.state is OrderState.PARTIALLY_FILLED
        b.fill("BUYAAAAAAAAAAAAAAAAA", 6, Decimal(100))
        assert (await b.get_order("BUYAAAAAAAAAAAAAAAAA", Segment.CASH)).state is OrderState.FILLED

        await b.place_order(request("SELLAAAAAAAAAAAAAAAA", side=Side.SELL, qty=4, limit="110"))
        b.fill("SELLAAAAAAAAAAAAAAAA", 4, Decimal(110))
        (pos,) = await b.get_positions()
        assert pos.net_quantity == 6
        assert pos.net_price == Decimal(100)
        assert pos.realised_pnl == Decimal(40)

    @pytest.mark.asyncio
    async def test_position_flip(self) -> None:
        b = fake()
        await b.place_order(request("BUYAAAAAAAAAAAAAAAAA", qty=5))
        b.fill("BUYAAAAAAAAAAAAAAAAA", 5, Decimal(100))
        await b.place_order(request("SELLAAAAAAAAAAAAAAAA", side=Side.SELL, qty=8, limit="90"))
        b.fill("SELLAAAAAAAAAAAAAAAA", 8, Decimal(90))
        (pos,) = await b.get_positions()
        assert pos.net_quantity == -3
        assert pos.net_price == Decimal(90)
        assert pos.realised_pnl == Decimal(-50)

    @pytest.mark.asyncio
    async def test_reject_cancel_and_overfill(self) -> None:
        b = fake()
        await b.place_order(request("ONEAAAAAAAAAAAAAAAAA"))
        with pytest.raises(ValueError, match="exceeds"):
            b.fill("ONEAAAAAAAAAAAAAAAAA", 11, Decimal(1))
        ack = await b.place_order(request("TWOAAAAAAAAAAAAAAAAA"))
        cancelled = await b.cancel_order(ack.broker_order_id, Segment.CASH)
        assert cancelled.state is OrderState.CANCELLED
        with pytest.raises(BrokerRejectedError):
            await b.cancel_order(ack.broker_order_id, Segment.CASH)
        b.reject("ONEAAAAAAAAAAAAAAAAA")
        assert (
            await b.get_order("ONEAAAAAAAAAAAAAAAAA", Segment.CASH)
        ).state is OrderState.REJECTED

    @pytest.mark.asyncio
    async def test_synchronous_reject_creates_nothing(self) -> None:
        b = fake()
        b.inject(Fault.REJECT)
        with pytest.raises(BrokerRejectedError):
            await b.place_order(request())
        assert await b.list_orders(Segment.CASH) == ()


class TestUnknownOutcomeRecovery:
    @pytest.mark.asyncio
    async def test_accepted_then_timeout_is_found_without_resubmitting(self) -> None:
        b = fake()
        b.inject(Fault.ACCEPTED_THEN_TIMEOUT)
        with pytest.raises(OrderOutcomeUnknownError):
            await b.place_order(request())
        clock = FakeClock()
        snap = await find_submitted_order(b, request().order_ref, Segment.CASH, sleep=clock.sleep)
        assert snap is not None
        assert snap.state is OrderState.OPEN
        assert b.calls.count("place_order") == 1
        assert clock.sleeps == []

    @pytest.mark.asyncio
    async def test_not_sent_is_reported_absent_after_all_lookups(self) -> None:
        b = fake()
        b.inject(Fault.NOT_SENT)
        with pytest.raises(BrokerUnavailableError):
            await b.place_order(request())
        clock = FakeClock()
        snap = await find_submitted_order(
            b, request().order_ref, Segment.CASH, lookups=3, delay_s=2, sleep=clock.sleep
        )
        assert snap is None
        assert b.calls.count("get_order") == 3
        assert clock.sleeps == [2, 2]
        assert b.calls.count("place_order") == 1

    @pytest.mark.asyncio
    async def test_lookups_validated(self) -> None:
        with pytest.raises(ValueError):
            await find_submitted_order(fake(), "REFAAAAAAAAAAAAAAAAA", Segment.CASH, lookups=0)
