"""Groww HTTP transport: headers, rate limits, response envelope, error classification.

ADR-0007. Every request: one bearer token, one rate-limit slot, explicit
timeouts, no automatic retries (``retries=0`` on the transport; nothing here
loops). Writes use :meth:`GrowwHttp.write`, which classifies ambiguous failures
as :class:`OrderOutcomeUnknownError`.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

import httpx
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
    DuplicateOrderRefError,
    OrderOutcomeUnknownError,
)
from growalgo.broker.ratelimit import SlidingWindowLimiter, Window
from growalgo.observability.ids import new_id
from growalgo.security.redaction import redact

log = logging.getLogger(__name__)

BASE_URL = "https://api.groww.in"
API_VERSION = "1.0"
DEFAULT_TIMEOUT = httpx.Timeout(10.0, connect=3.0, pool=3.0)
DEFAULT_SAFETY = 0.8


class ApiCategory(StrEnum):
    AUTH = "AUTH"
    ORDERS = "ORDERS"
    LIVE_DATA = "LIVE_DATA"
    NON_TRADING = "NON_TRADING"


# Groww intro page, 2026-12-10 (A1). Limits are shared within a category.
PUBLISHED_LIMITS: Mapping[ApiCategory, tuple[Window, ...]] = {
    ApiCategory.AUTH: (Window(5, 1), Window(30, 60), Window(150, 86_400)),
    ApiCategory.ORDERS: (Window(10, 1), Window(250, 60)),
    ApiCategory.LIVE_DATA: (Window(10, 1), Window(300, 60)),
    ApiCategory.NON_TRADING: (Window(20, 1), Window(500, 60)),
}


def groww_limiters(
    safety: float = DEFAULT_SAFETY,
    *,
    now: Callable[[], float] | None = None,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> dict[ApiCategory, SlidingWindowLimiter]:
    if not 0 < safety <= 1:
        raise ValueError("safety must be in (0, 1]")
    kwargs: dict[str, Any] = {}
    if now is not None:
        kwargs["now"] = now
    if sleep is not None:
        kwargs["sleep"] = sleep
    return {
        cat: SlidingWindowLimiter([w.scaled(safety) for w in wins], **kwargs)
        for cat, wins in PUBLISHED_LIMITS.items()
    }


class TokenProvider(Protocol):
    async def bearer(self) -> SecretStr: ...

    def invalidate(self) -> None: ...


def base_headers(bearer: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {bearer}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-API-VERSION": API_VERSION,
        "x-request-id": new_id(),
    }


def parse_json(content: bytes) -> Any:
    """Decode JSON with ``Decimal`` for non-integers; ``None`` if not JSON."""
    try:
        return json.loads(content, parse_float=Decimal)
    except (ValueError, UnicodeDecodeError):
        return None


def _as_json_number(value: object) -> float:
    if isinstance(value, Decimal):
        as_float = float(value)
        if Decimal(repr(as_float)) != value:  # Decimal equality is numeric
            raise ValueError("price cannot be represented exactly as a JSON number")
        return as_float
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


def encode_json(body: Mapping[str, Any]) -> bytes:
    return json.dumps(body, default=_as_json_number, separators=(",", ":")).encode()


def _error_fields(body: Any) -> tuple[str | None, str | None]:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        err = body["error"]
        code = err.get("code")
        msg = err.get("message") or err.get("displayMessage")
        return (str(code) if code else None, str(msg) if msg else None)
    return None, None


def classify_failure(  # noqa: PLR0911 - a decision table, kept in one place for review
    status: int, body: Any, *, write: bool, what: str
) -> BrokerError:
    """Map an unsuccessful Groww response to our error taxonomy (ADR-0007 §2).

    Order of checks matters: anything that does not *prove* a write was not
    applied becomes ``OrderOutcomeUnknownError`` for writes.
    """
    code, message = _error_fields(body)
    detail = redact(
        f"{what}: HTTP {status}" + (f" {code}" if code else "") + (f" {message}" if message else "")
    )
    if code == "GA007":
        return DuplicateOrderRefError(detail, code=code)
    if code in ("GA000", "GA003"):
        return (OrderOutcomeUnknownError if write else BrokerUnavailableError)(detail, code=code)
    if status == 401:
        return BrokerAuthError(detail, code=code)
    if status == 403 or code == "GA005":
        return BrokerPermissionError(detail, code=code)
    if status == 404 or code == "GA004":
        return BrokerNotFoundError(detail, code=code)
    if status in (400, 422) or code in ("GA001", "GA006"):
        return BrokerRejectedError(detail, code=code)
    if write:
        return OrderOutcomeUnknownError(detail, code=code)
    if status == 429:
        return BrokerRateLimitedError(detail, code=code)
    if status >= 500:
        return BrokerUnavailableError(detail, code=code)
    return BrokerProtocolError(detail, code=code)


class GrowwHttp:
    def __init__(
        self,
        client: httpx.AsyncClient,
        tokens: TokenProvider,
        limiters: Mapping[ApiCategory, SlidingWindowLimiter],
    ) -> None:
        self._client = client
        self._tokens = tokens
        self._limiters = limiters

    async def get(
        self,
        category: ApiCategory,
        path: str,
        params: Mapping[str, str | int] | None = None,
    ) -> Any:
        return await self._send("GET", category, path, params=params, body=None)

    async def write(self, path: str, body: Mapping[str, Any]) -> Any:
        """POST an order-category write. Never retried; see module docstring."""
        return await self._send("POST", ApiCategory.ORDERS, path, params=None, body=body)

    async def _send(
        self,
        method: str,
        category: ApiCategory,
        path: str,
        *,
        params: Mapping[str, str | int] | None,
        body: Mapping[str, Any] | None,
    ) -> Any:
        write = body is not None
        what = f"{method} {path}"
        token = await self._tokens.bearer()
        await self._limiters[category].acquire()
        headers = base_headers(token.get_secret_value())
        started = time.perf_counter()
        try:
            response = await self._client.request(
                method,
                path,
                params=dict(params) if params else None,
                content=encode_json(body) if body is not None else None,
                headers=headers,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            # No connection was established, so nothing reached Groww.
            raise BrokerUnavailableError(f"{what}: not sent ({type(exc).__name__})") from exc
        except httpx.TransportError as exc:
            # The request may have reached Groww before the failure.
            kind = type(exc).__name__
            if write:
                raise OrderOutcomeUnknownError(f"{what}: outcome unknown ({kind})") from exc
            raise BrokerUnavailableError(f"{what}: failed ({kind})") from exc

        parsed = parse_json(response.content)
        log.debug(
            "%s -> %s in %.0f ms (request id %s)",
            what,
            response.status_code,
            (time.perf_counter() - started) * 1000,
            headers["x-request-id"],
        )
        if response.is_success and isinstance(parsed, dict) and parsed.get("status") == "SUCCESS":
            return parsed.get("payload")
        if response.status_code == 401:
            self._tokens.invalidate()
        if response.is_success and _error_fields(parsed) == (None, None):
            # 2xx but not the documented envelope.
            err_cls = OrderOutcomeUnknownError if write else BrokerProtocolError
            raise err_cls(f"{what}: HTTP {response.status_code} with unexpected body")
        raise classify_failure(response.status_code, parsed, write=write, what=what)
