"""Groww adapter, fully offline: every HTTP exchange is served by httpx.MockTransport."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from growalgo.broker.errors import (
    BrokerAuthError,
    BrokerError,
    BrokerNotFoundError,
    BrokerPermissionError,
    BrokerProtocolError,
    BrokerRateLimitedError,
    BrokerRejectedError,
    BrokerUnavailableError,
    CapabilityDisabledError,
    DuplicateOrderRefError,
    OrderOutcomeUnknownError,
)
from growalgo.broker.groww.adapter import GrowwBroker, build_create_order_body, normalize_state
from growalgo.broker.groww.auth import (
    AccessToken,
    ApprovalTokenSource,
    ManualTokenSource,
    TokenManager,
    approval_checksum,
    next_rollover,
)
from growalgo.broker.groww.http import (
    API_VERSION,
    BASE_URL,
    ApiCategory,
    GrowwHttp,
    encode_json,
    groww_limiters,
    parse_json,
)
from growalgo.broker.groww.wire import parse_groww_time
from growalgo.broker.ports import BrokerPort
from growalgo.domain.trading import (
    Exchange,
    OrderRequest,
    OrderState,
    OrderType,
    Product,
    Segment,
    Side,
)
from growalgo.security.redaction import REDACTED, clear_registered_secrets, redact
from growalgo.security.secrets import MissingSecretError, SecretName

NOW = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)  # 09:30 IST
TOKEN = "tok-unit-test-0001"
FAKE_KEY = "key-unit-test-0001"
FAKE_SECRET = "unit-test-secret"  # secret-scan: allow
Handler = Callable[[httpx.Request], httpx.Response]


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += seconds


class StaticTokens:
    def __init__(self) -> None:
        self.invalidated = 0

    async def bearer(self) -> SecretStr:
        return SecretStr(TOKEN)

    def invalidate(self) -> None:
        self.invalidated += 1


class DictSecrets:
    def __init__(self, values: dict[SecretName, str]) -> None:
        self.values = values

    def get(self, name: SecretName) -> SecretStr:
        if name not in self.values:
            raise MissingSecretError(f"secret {name.value} not found in test")
        return SecretStr(self.values[name])


@pytest.fixture(autouse=True)
def _clean_registry() -> None:
    clear_registered_secrets()


def ok(payload: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={"status": "SUCCESS", "payload": payload})


def fail(status: int, code: str, message: str = "msg") -> httpx.Response:
    body = {"status": "FAILURE", "error": {"code": code, "message": message, "metadata": None}}
    return httpx.Response(status, json=body)


def make_http(handler: Handler, tokens: StaticTokens | None = None) -> GrowwHttp:
    clock = FakeClock()
    client = httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return GrowwHttp(
        client, tokens or StaticTokens(), groww_limiters(now=clock.now, sleep=clock.sleep)
    )


def broker(handler: Handler) -> GrowwBroker:
    return GrowwBroker(make_http(handler), clock=lambda: NOW)


def raising(exc_type: type[httpx.TransportError]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc_type("simulated", request=request)

    return handler


def const(response: httpx.Response) -> Handler:
    return lambda _request: response


HTML_502 = httpx.Response(502, text="<html>Bad gateway</html>")
HTML_200 = httpx.Response(200, text="<html>maintenance</html>")


# --- HTTP layer ------------------------------------------------------------------


class TestHttp:
    @pytest.mark.asyncio
    async def test_headers_and_payload(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return ok({"price": 2500.05})

        payload = await make_http(handler).get(
            ApiCategory.NON_TRADING, "/v1/x", {"segment": "CASH"}
        )
        assert payload == {"price": Decimal("2500.05")}
        (req,) = seen
        assert req.headers["Authorization"] == f"Bearer {TOKEN}"
        assert req.headers["X-API-VERSION"] == API_VERSION
        assert req.headers["Accept"] == "application/json"
        assert len(req.headers["x-request-id"]) == 26
        assert req.url.params["segment"] == "CASH"

    @pytest.mark.parametrize(
        ("handler", "expected"),
        [
            (const(fail(200, "GA001")), BrokerRejectedError),
            (const(fail(400, "GA001")), BrokerRejectedError),
            (const(fail(400, "GA006")), BrokerRejectedError),
            (const(httpx.Response(401)), BrokerAuthError),
            (const(fail(403, "GA005")), BrokerPermissionError),
            (const(fail(404, "GA004")), BrokerNotFoundError),
            (const(httpx.Response(429)), BrokerRateLimitedError),
            (const(fail(500, "GA000")), BrokerUnavailableError),
            (const(fail(503, "GA003")), BrokerUnavailableError),
            (const(HTML_502), BrokerUnavailableError),
            (const(HTML_200), BrokerProtocolError),
            (const(httpx.Response(418)), BrokerProtocolError),
            (raising(httpx.ConnectError), BrokerUnavailableError),
            (raising(httpx.ReadTimeout), BrokerUnavailableError),
            (raising(httpx.RemoteProtocolError), BrokerUnavailableError),
        ],
    )
    @pytest.mark.asyncio
    async def test_read_classification(self, handler: Handler, expected: type[BrokerError]) -> None:
        with pytest.raises(expected):
            await make_http(handler).get(ApiCategory.NON_TRADING, "/v1/x")

    @pytest.mark.parametrize(
        ("handler", "expected"),
        [
            # Provably NOT applied:
            (raising(httpx.ConnectError), BrokerUnavailableError),
            (raising(httpx.ConnectTimeout), BrokerUnavailableError),
            (raising(httpx.PoolTimeout), BrokerUnavailableError),
            (const(fail(400, "GA001")), BrokerRejectedError),
            (const(httpx.Response(401)), BrokerAuthError),
            (const(fail(403, "GA005")), BrokerPermissionError),
            # Exists already:
            (const(fail(400, "GA007")), DuplicateOrderRefError),
            # May or may not be applied:
            (raising(httpx.ReadTimeout), OrderOutcomeUnknownError),
            (raising(httpx.WriteTimeout), OrderOutcomeUnknownError),
            (raising(httpx.RemoteProtocolError), OrderOutcomeUnknownError),
            (raising(httpx.ReadError), OrderOutcomeUnknownError),
            (const(fail(400, "GA000")), OrderOutcomeUnknownError),
            (const(fail(503, "GA003")), OrderOutcomeUnknownError),
            (const(httpx.Response(429)), OrderOutcomeUnknownError),
            (const(httpx.Response(504)), OrderOutcomeUnknownError),
            (const(HTML_502), OrderOutcomeUnknownError),
            (const(HTML_200), OrderOutcomeUnknownError),
        ],
    )
    @pytest.mark.asyncio
    async def test_write_classification(
        self, handler: Handler, expected: type[BrokerError]
    ) -> None:
        with pytest.raises(expected):
            await make_http(handler).write("/v1/order/create", {"a": 1})

    @pytest.mark.asyncio
    async def test_write_never_retried(self) -> None:
        count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal count
            count += 1
            raise httpx.ReadTimeout("simulated", request=request)

        with pytest.raises(OrderOutcomeUnknownError):
            await make_http(handler).write("/v1/order/create", {"a": 1})
        assert count == 1

    @pytest.mark.asyncio
    async def test_401_invalidates_token(self) -> None:
        tokens = StaticTokens()
        with pytest.raises(BrokerAuthError):
            await make_http(const(httpx.Response(401)), tokens).get(ApiCategory.NON_TRADING, "/x")
        assert tokens.invalidated == 1

    @pytest.mark.asyncio
    async def test_error_messages_are_redacted(self) -> None:
        leaky = fail(400, "GA001", f"bad header Authorization: Bearer {TOKEN}")
        with pytest.raises(BrokerRejectedError) as exc:
            await make_http(const(leaky)).get(ApiCategory.NON_TRADING, "/x")
        assert TOKEN not in str(exc.value)

    def test_decimal_json_round_trip(self) -> None:
        assert parse_json(b'{"p": 2500.05, "q": 10}') == {"p": Decimal("2500.05"), "q": 10}
        assert parse_json(b"<html>") is None
        assert encode_json({"p": Decimal("2500.05")}) == b'{"p":2500.05}'
        with pytest.raises(ValueError):
            encode_json({"p": Decimal("0.1234567890123456789")})

    def test_limiter_safety_margin(self) -> None:
        limiters = groww_limiters(0.8)
        assert [w.limit for w in limiters[ApiCategory.ORDERS].windows] == [8, 200]
        assert [w.limit for w in limiters[ApiCategory.AUTH].windows] == [4, 24, 120]
        with pytest.raises(ValueError):
            groww_limiters(0)


# --- authentication ----------------------------------------------------------------


class TestTokenExpiry:
    @pytest.mark.parametrize(
        ("now_utc", "expected_utc"),
        [
            # 05:59 IST -> 06:00 IST same day (00:30 UTC)
            (datetime(2026, 12, 10, 0, 29, tzinfo=UTC), datetime(2026, 12, 10, 0, 30, tzinfo=UTC)),
            # exactly 06:00 IST -> next day
            (datetime(2026, 12, 10, 0, 30, tzinfo=UTC), datetime(2026, 12, 11, 0, 30, tzinfo=UTC)),
            # 23:00 IST -> next day
            (datetime(2026, 12, 10, 17, 30, tzinfo=UTC), datetime(2026, 12, 11, 0, 30, tzinfo=UTC)),
        ],
    )
    def test_next_rollover(self, now_utc: datetime, expected_utc: datetime) -> None:
        assert next_rollover(now_utc) == expected_utc

    def test_checksum_vector(self) -> None:
        expected = (
            "458798979ef51ef569d881a5cb4d0cdbc8c8cd33881481dab35898158c81916c"  # secret-scan: allow
        )
        assert approval_checksum("unit-test-secret", "1719830400") == expected


class TestApprovalTokenSource:
    def _source(self, handler: Handler, secrets: DictSecrets | None = None) -> ApprovalTokenSource:
        clock = FakeClock()
        client = httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))
        return ApprovalTokenSource(
            client,
            secrets
            or DictSecrets(
                {
                    SecretName.GROWW_API_KEY: FAKE_KEY,
                    SecretName.GROWW_API_SECRET: FAKE_SECRET,
                }
            ),
            groww_limiters(now=clock.now, sleep=clock.sleep)[ApiCategory.AUTH],
            clock=lambda: NOW,
            epoch=lambda: 1719830400.7,
        )

    @pytest.mark.asyncio
    async def test_request_and_expiry(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            # Groww's expiry is naive; read as IST: 08:30 IST next day = 03:00 UTC (after 06:00).
            return httpx.Response(200, json={"token": TOKEN, "expiry": "2026-12-11T08:30:00"})

        token = await self._source(handler).fetch()
        (req,) = seen
        assert req.url.path == "/v1/token/api/access"
        assert req.headers["Authorization"] == "Bearer key-unit-test-0001"
        body = json.loads(req.content)
        assert body == {
            "key_type": "approval",
            "checksum": approval_checksum("unit-test-secret", "1719830400"),
            "timestamp": 1719830400,
        }
        assert token.value.get_secret_value() == TOKEN
        assert token.expires_at == datetime(2026, 12, 11, 0, 30, tzinfo=UTC)  # 06:00 IST wins
        assert REDACTED in redact(f"leaked {TOKEN}")

    @pytest.mark.asyncio
    async def test_earlier_groww_expiry_wins(self) -> None:
        resp = httpx.Response(200, json={"token": TOKEN, "expiry": "2026-12-10T15:00:00"})
        token = await self._source(const(resp)).fetch()
        assert token.expires_at == datetime(2026, 12, 10, 9, 30, tzinfo=UTC)

    @pytest.mark.asyncio
    async def test_failures(self) -> None:
        with pytest.raises(BrokerAuthError):
            await self._source(const(httpx.Response(401))).fetch()
        with pytest.raises(BrokerRejectedError):
            await self._source(const(fail(400, "GA001", "not approved today"))).fetch()
        with pytest.raises(BrokerUnavailableError):
            await self._source(raising(httpx.ConnectError)).fetch()
        with pytest.raises(BrokerProtocolError):
            await self._source(const(httpx.Response(200, json={"nope": 1}))).fetch()

    @pytest.mark.asyncio
    async def test_missing_credentials(self) -> None:
        with pytest.raises(BrokerAuthError, match="GROWW_API_SECRET"):
            await self._source(
                const(httpx.Response(500)),
                DictSecrets({SecretName.GROWW_API_KEY: FAKE_KEY}),
            ).fetch()

    @pytest.mark.asyncio
    async def test_daily_token_budget(self) -> None:
        resp = httpx.Response(200, json={"token": TOKEN})
        source = self._source(const(resp))
        for _ in range(120):
            await source.fetch()
        with pytest.raises(BrokerRateLimitedError):
            await source.fetch()


class CountingSource:
    def __init__(self, lifetime: timedelta, clock: Callable[[], datetime]) -> None:
        self.fetches = 0
        self.lifetime = lifetime
        self.clock = clock

    async def fetch(self) -> AccessToken:
        self.fetches += 1
        await asyncio.sleep(0)
        now = self.clock()
        return AccessToken(SecretStr(f"t{self.fetches}"), now, now + self.lifetime)


class TestTokenManager:
    @pytest.mark.asyncio
    async def test_caches_refreshes_and_invalidates(self) -> None:
        now = [NOW]
        source = CountingSource(timedelta(hours=1), lambda: now[0])
        tm = TokenManager(source, clock=lambda: now[0])
        assert (await tm.bearer()).get_secret_value() == "t1"
        assert (await tm.bearer()).get_secret_value() == "t1"
        now[0] = NOW + timedelta(minutes=56)  # inside the 5-minute margin
        assert (await tm.bearer()).get_secret_value() == "t2"
        tm.invalidate()
        assert (await tm.bearer()).get_secret_value() == "t3"

    @pytest.mark.asyncio
    async def test_single_flight(self) -> None:
        source = CountingSource(timedelta(hours=1), lambda: NOW)
        tm = TokenManager(source, clock=lambda: NOW)
        await asyncio.gather(*(tm.bearer() for _ in range(5)))
        assert source.fetches == 1

    @pytest.mark.asyncio
    async def test_rejects_expiring_token(self) -> None:
        source = CountingSource(timedelta(minutes=1), lambda: NOW)
        with pytest.raises(BrokerProtocolError):
            await TokenManager(source, clock=lambda: NOW).bearer()

    @pytest.mark.asyncio
    async def test_manual_source(self) -> None:
        secrets = DictSecrets({SecretName.GROWW_ACCESS_TOKEN: TOKEN})
        token = await ManualTokenSource(secrets, clock=lambda: NOW).fetch()
        assert token.value.get_secret_value() == TOKEN
        assert token.expires_at == datetime(2026, 12, 11, 0, 30, tzinfo=UTC)
        with pytest.raises(BrokerAuthError):
            await ManualTokenSource(DictSecrets({})).fetch()


# --- adapter -----------------------------------------------------------------------


def routes(table: dict[str, Any], seen: list[httpx.Request] | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        value = table.get(request.url.path)
        if value is None:
            return fail(404, "GA004")
        return value if isinstance(value, httpx.Response) else ok(value)

    return handler


ORDER_DETAIL = {
    "groww_order_id": "GMK39038RDT490CCVRO",
    "trading_symbol": "WIPRO",
    "order_status": "EXECUTED",
    "remark": "Order placed successfully",
    "quantity": 100,
    "price": 250.5,
    "trigger_price": None,
    "filled_quantity": 100,
    "remaining_quantity": 0,
    "average_fill_price": 250.45,
    "deliverable_quantity": 100,
    "amo_status": "NA",
    "validity": "DAY",
    "exchange": "NSE",
    "order_type": "LIMIT",
    "transaction_type": "BUY",
    "segment": "CASH",
    "product": "CNC",
    "created_at": "2026-12-10T10:15:30",
    "exchange_time": "2026-12-10T10:15:31",
    "trade_date": "2026-12-10T00:00:00Z",
    "order_reference_id": "REFAAAAAAAAAAAAAAAAA",
}


class TestAdapter:
    def test_satisfies_port(self) -> None:
        assert isinstance(broker(routes({})), BrokerPort)

    @pytest.mark.asyncio
    async def test_profile_drops_personal_identifiers(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        payload = {
            "vendor_user_id": "d86890d1-test",
            "ucc": "924189",
            "nse_enabled": True,
            "bse_enabled": False,
            "ddpi_enabled": False,
            "active_segments": ["CASH", "FNO"],
        }
        with caplog.at_level(logging.DEBUG):
            profile = await broker(routes({"/v1/user/detail": payload})).get_profile()
        assert profile.active_segments == ("CASH", "FNO")
        assert "ucc" not in profile.model_dump()
        assert "924189" not in caplog.text
        assert "d86890d1" not in caplog.text

    @pytest.mark.asyncio
    async def test_funds(self) -> None:
        payload = {
            "clear_cash": 5000.25,
            "net_margin_used": 350,
            "brokerage_and_charges": 20,
            "collateral_used": 0,
            "collateral_available": 7000,
            "adhoc_margin": 0,
            "fno_margin_details": {},
            "equity_margin_details": {"cnc_balance_available": 9000, "mis_balance_available": 1000},
        }
        funds = await broker(routes({"/v1/margins/detail/user": payload})).get_funds()
        assert funds.available_cash == Decimal("5000.25")
        assert funds.cnc_balance_available == Decimal(9000)

    @pytest.mark.asyncio
    async def test_positions_and_holdings(self) -> None:
        seen: list[httpx.Request] = []
        table = {
            "/v1/positions/user": {
                "positions": [
                    {
                        "trading_symbol": "RELIANCE",
                        "exchange": "NSE",
                        "product": "MIS",
                        "quantity": -15,
                        "net_price": 1240,
                        "realised_pnl": 500,
                        "credit_quantity": 10,
                    }
                ]
            },
            "/v1/holdings/user": {
                "holdings": [
                    {
                        "isin": "INE545U01014",
                        "trading_symbol": "INFY",
                        "quantity": 10,
                        "average_price": 1500.5,
                        "t1_quantity": 3,
                        "groww_locked_quantity": 1.5,
                    }
                ]
            },
        }
        b = broker(routes(table, seen))
        (pos,) = await b.get_positions(Segment.CASH)
        assert (pos.net_quantity, pos.exchange, pos.product, pos.segment) == (
            -15,
            Exchange.NSE,
            Product.MIS,
            Segment.CASH,
        )
        assert seen[0].url.params["segment"] == "CASH"
        (holding,) = await b.get_holdings()
        assert holding.average_price == Decimal("1500.5")

    @pytest.mark.asyncio
    async def test_get_order_by_reference(self) -> None:
        seen: list[httpx.Request] = []
        table = {
            "/v1/order/status/reference/REFAAAAAAAAAAAAAAAAA": {
                "groww_order_id": "GMK39038RDT490CCVRO",
                "order_status": "EXECUTED",
                "remark": "ok",
                "filled_quantity": 100,
                "order_reference_id": "REFAAAAAAAAAAAAAAAAA",
            },
            "/v1/order/detail/GMK39038RDT490CCVRO": ORDER_DETAIL,
        }
        snap = await broker(routes(table, seen)).get_order("REFAAAAAAAAAAAAAAAAA", Segment.CASH)
        assert snap.state is OrderState.FILLED
        assert snap.average_fill_price == Decimal("250.45")
        assert snap.side is Side.BUY
        assert snap.created_at == datetime(2026, 12, 10, 4, 45, 30, tzinfo=UTC)  # IST assumed
        assert snap.observed_at == NOW
        assert [r.url.params["segment"] for r in seen] == ["CASH", "CASH"]

    @pytest.mark.asyncio
    async def test_get_order_not_found_and_bad_ref(self) -> None:
        seen: list[httpx.Request] = []
        b = broker(routes({}, seen))
        with pytest.raises(BrokerNotFoundError):
            await b.get_order("REFAAAAAAAAAAAAAAAAA", Segment.CASH)
        with pytest.raises(ValueError):
            await b.get_order("../../v1/order/create", Segment.CASH)
        assert len(seen) == 1

    @pytest.mark.asyncio
    async def test_unsafe_broker_order_id_is_not_put_in_url(self) -> None:
        seen: list[httpx.Request] = []
        table = {
            "/v1/order/status/reference/REFAAAAAAAAAAAAAAAAA": {
                "groww_order_id": "../evil",
                "order_status": "OPEN",
            }
        }
        with pytest.raises(BrokerProtocolError):
            await broker(routes(table, seen)).get_order("REFAAAAAAAAAAAAAAAAA", Segment.CASH)
        assert len(seen) == 1

    @pytest.mark.asyncio
    async def test_list_orders_paginates(self) -> None:
        pages: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            page = int(request.url.params["page"])
            pages.append(page)
            assert request.url.params["page_size"] == "100"
            count = 100 if page == 0 else 3
            return ok({"order_list": [ORDER_DETAIL] * count})

        orders = await broker(handler).list_orders(Segment.CASH)
        assert len(orders) == 103
        assert pages == [0, 1]

    @pytest.mark.asyncio
    async def test_unknown_fields_logged_by_name_only(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        payload = {"holdings": [], "brand_new_field": "SENSITIVE-VALUE"}
        with caplog.at_level(logging.INFO):
            await broker(routes({"/v1/holdings/user": payload})).get_holdings()
        assert "brand_new_field" in caplog.text
        assert "SENSITIVE-VALUE" not in caplog.text

    @pytest.mark.asyncio
    async def test_invalid_payload_raises_without_values(self) -> None:
        payload = {"clear_cash": "not-a-number-SECRETISH", "net_margin_used": 1}
        with pytest.raises(BrokerProtocolError) as exc:
            await broker(routes({"/v1/margins/detail/user": payload})).get_funds()
        assert "clear_cash" in str(exc.value)
        assert "SECRETISH" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_order_writes_disabled_and_send_nothing(self) -> None:
        seen: list[httpx.Request] = []
        b = broker(routes({}, seen))
        req = OrderRequest(
            order_ref="REFAAAAAAAAAAAAAAAAA",
            trading_symbol="INFY",
            exchange=Exchange.NSE,
            segment=Segment.CASH,
            product=Product.CNC,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=1,
        )
        with pytest.raises(CapabilityDisabledError):
            await b.place_order(req)
        with pytest.raises(CapabilityDisabledError):
            await b.cancel_order("GMK39038RDT490CCVRO", Segment.CASH)
        assert seen == []


@pytest.mark.parametrize(
    ("status", "filled", "qty", "expected"),
    [
        ("NEW", 0, 10, OrderState.OPEN),
        ("ACKED", 0, 10, OrderState.OPEN),
        ("OPEN", 0, None, OrderState.OPEN),
        ("TRIGGER_PENDING", 0, 10, OrderState.OPEN),
        ("APPROVED", 4, 10, OrderState.PARTIALLY_FILLED),
        ("CANCELLATION_REQUESTED", 0, 10, OrderState.OPEN),
        ("EXECUTED", 10, 10, OrderState.FILLED),
        ("COMPLETED", 10, None, OrderState.FILLED),
        ("DELIVERY_AWAITED", 10, 10, OrderState.FILLED),
        ("EXECUTED", 4, 10, OrderState.UNKNOWN),  # contradictory
        ("COMPLETED", 0, None, OrderState.UNKNOWN),  # "filled" with nothing filled
        ("CANCELLED", 3, 10, OrderState.CANCELLED),
        ("REJECTED", 0, 10, OrderState.REJECTED),
        ("FAILED", 0, 10, OrderState.REJECTED),
        ("SOMETHING_NEW", 0, 10, OrderState.UNKNOWN),
        ("executed", 10, 10, OrderState.FILLED),
    ],
)
def test_normalize_state(status: str, filled: int, qty: int | None, expected: OrderState) -> None:
    assert normalize_state(status, filled, qty) is expected


def test_parse_groww_time() -> None:
    assert parse_groww_time("2026-12-10T10:15:30") == datetime(2026, 12, 10, 4, 45, 30, tzinfo=UTC)
    assert parse_groww_time("2026-12-10T10:15:30Z") == datetime(
        2026, 12, 10, 10, 15, 30, tzinfo=UTC
    )
    assert parse_groww_time("garbage") is None
    assert parse_groww_time(None) is None


def test_create_order_body() -> None:
    limit = OrderRequest(
        order_ref="REFAAAAAAAAAAAAAAAAA",
        trading_symbol="INFY",
        exchange=Exchange.NSE,
        segment=Segment.CASH,
        product=Product.CNC,
        side=Side.SELL,
        order_type=OrderType.LIMIT,
        quantity=3,
        limit_price=Decimal("1500.05"),
    )
    body = json.loads(encode_json(build_create_order_body(limit)))
    assert body == {
        "trading_symbol": "INFY",
        "quantity": 3,
        "price": 1500.05,
        "trigger_price": None,
        "validity": "DAY",
        "exchange": "NSE",
        "segment": "CASH",
        "product": "CNC",
        "order_type": "LIMIT",
        "transaction_type": "SELL",
        "order_reference_id": "REFAAAAAAAAAAAAAAAAA",
    }
    market = limit.model_copy(update={"order_type": OrderType.MARKET, "limit_price": None})
    assert json.loads(encode_json(build_create_order_body(market)))["price"] == 0
