"""Assemble a ready-to-use :class:`GrowwBroker` (one httpx client, limiters, tokens)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from enum import StrEnum

import httpx

from growalgo.broker.groww.adapter import GrowwBroker
from growalgo.broker.groww.auth import (
    ApprovalTokenSource,
    ManualTokenSource,
    TokenManager,
    TokenSource,
)
from growalgo.broker.groww.http import (
    BASE_URL,
    DEFAULT_SAFETY,
    DEFAULT_TIMEOUT,
    ApiCategory,
    GrowwHttp,
    groww_limiters,
)
from growalgo.security.secrets import SecretProvider


class GrowwAuthMethod(StrEnum):
    MANUAL_TOKEN = "manual_token"  # noqa: S105 - a method name
    APPROVAL = "approval"


@asynccontextmanager
async def open_groww_broker(
    secrets: SecretProvider,
    auth: GrowwAuthMethod,
    *,
    safety: float = DEFAULT_SAFETY,
) -> AsyncIterator[GrowwBroker]:
    limiters = groww_limiters(safety)
    transport = httpx.AsyncHTTPTransport(retries=0)
    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=DEFAULT_TIMEOUT,
        transport=transport,
        follow_redirects=False,
    ) as client:
        source: TokenSource
        if auth is GrowwAuthMethod.MANUAL_TOKEN:
            source = ManualTokenSource(secrets)
        else:
            source = ApprovalTokenSource(client, secrets, limiters[ApiCategory.AUTH])
        yield GrowwBroker(GrowwHttp(client, TokenManager(source), limiters))
