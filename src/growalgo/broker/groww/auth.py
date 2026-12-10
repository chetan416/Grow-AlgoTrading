"""Groww access-token lifecycle (A2, A3, C-14, ADR-0007 §3-4).

Two human-in-the-loop sources:

- :class:`ManualTokenSource` — the owner generates the day's access token on
  Groww's "Trading APIs" page and stores it in Keychain as
  ``GROWW_ACCESS_TOKEN``. No network call is made to obtain it.
- :class:`ApprovalTokenSource` — API key + secret. Groww documents this flow as
  requiring daily approval on its API-keys page.

Automated TOTP is intentionally absent until Groww answers Q18.

Tokens are considered expired at the next 06:00 IST (or Groww's own ``expiry``
if earlier), minus a 5-minute safety margin.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as dtime
from typing import Protocol

import httpx
from pydantic import SecretStr

from growalgo.broker.errors import BrokerAuthError, BrokerProtocolError, BrokerUnavailableError
from growalgo.broker.groww.http import base_headers, classify_failure, encode_json, parse_json
from growalgo.broker.groww.wire import IST, WireToken, parse_groww_time, parse_wire
from growalgo.broker.ratelimit import SlidingWindowLimiter
from growalgo.security.redaction import register_secret
from growalgo.security.secrets import MissingSecretError, SecretName, SecretProvider

TOKEN_ROLLOVER_IST = dtime(6, 0)
REFRESH_MARGIN = timedelta(minutes=5)
TOKEN_PATH = "/v1/token/api/access"  # noqa: S105 - a URL path
# Wait out the per-second/per-minute windows, but fail fast (rather than wait
# hours) when the 24-hour token budget is exhausted.
TOKEN_BUDGET_MAX_WAIT_S = 65.0


def utc_now() -> datetime:
    return datetime.now(UTC)


def next_rollover(after: datetime) -> datetime:
    """The first 06:00 IST strictly after ``after``, as UTC."""
    local = after.astimezone(IST)
    candidate = datetime.combine(local.date(), TOKEN_ROLLOVER_IST, tzinfo=IST)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(UTC)


def approval_checksum(secret: str, timestamp: str) -> str:
    """Groww approval flow: hex SHA-256 of ``secret + timestamp`` (no separator)."""
    return hashlib.sha256((secret + timestamp).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class AccessToken:
    value: SecretStr
    obtained_at: datetime
    expires_at: datetime

    def usable_at(self, now: datetime) -> bool:
        return now < self.expires_at - REFRESH_MARGIN


class TokenSource(Protocol):
    async def fetch(self) -> AccessToken: ...


def _secret(secrets: SecretProvider, name: SecretName) -> SecretStr:
    try:
        return secrets.get(name)
    except MissingSecretError as exc:
        raise BrokerAuthError(f"credential {name.value} is not configured") from exc


class ManualTokenSource:
    def __init__(self, secrets: SecretProvider, *, clock: Callable[[], datetime] = utc_now) -> None:
        self._secrets = secrets
        self._clock = clock

    async def fetch(self) -> AccessToken:
        now = self._clock()
        value = _secret(self._secrets, SecretName.GROWW_ACCESS_TOKEN)
        # We cannot know when the owner generated it; a stale token surfaces as 401.
        return AccessToken(value, now, next_rollover(now))


class ApprovalTokenSource:
    def __init__(
        self,
        client: httpx.AsyncClient,
        secrets: SecretProvider,
        limiter: SlidingWindowLimiter,
        *,
        clock: Callable[[], datetime] = utc_now,
        epoch: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._secrets = secrets
        self._limiter = limiter
        self._clock = clock
        self._epoch = epoch

    async def fetch(self) -> AccessToken:
        await self._limiter.acquire(max_wait=TOKEN_BUDGET_MAX_WAIT_S)
        api_key = _secret(self._secrets, SecretName.GROWW_API_KEY)
        secret = _secret(self._secrets, SecretName.GROWW_API_SECRET)
        timestamp = int(self._epoch())
        body = {
            "key_type": "approval",
            "checksum": approval_checksum(secret.get_secret_value(), str(timestamp)),
            # Groww docs show a string, the official SDK sends an int; we follow the SDK.
            "timestamp": timestamp,
        }
        what = f"POST {TOKEN_PATH}"
        try:
            response = await self._client.post(
                TOKEN_PATH,
                content=encode_json(body),
                headers=base_headers(api_key.get_secret_value()),
            )
        except httpx.TransportError as exc:
            raise BrokerUnavailableError(f"{what}: failed ({type(exc).__name__})") from exc

        parsed = parse_json(response.content)
        if not response.is_success:
            raise classify_failure(response.status_code, parsed, write=False, what=what)
        if isinstance(parsed, dict) and isinstance(parsed.get("payload"), dict):
            parsed = parsed["payload"]
        if isinstance(parsed, dict) and parsed.get("status") == "FAILURE":
            raise classify_failure(response.status_code, parsed, write=False, what=what)
        wire = parse_wire(WireToken, parsed)
        register_secret(wire.token)

        now = self._clock()
        expires = next_rollover(now)
        groww_expiry = parse_groww_time(wire.expiry)
        if groww_expiry is not None and groww_expiry < expires:
            expires = groww_expiry
        return AccessToken(SecretStr(wire.token), now, expires)


class TokenManager:
    """Caches one token; refreshes it before expiry; one fetch at a time."""

    def __init__(self, source: TokenSource, *, clock: Callable[[], datetime] = utc_now) -> None:
        self._source = source
        self._clock = clock
        self._token: AccessToken | None = None
        self._lock = asyncio.Lock()

    @property
    def expires_at(self) -> datetime | None:
        return None if self._token is None else self._token.expires_at

    async def bearer(self) -> SecretStr:
        async with self._lock:
            if self._token is None or not self._token.usable_at(self._clock()):
                self._token = None
                token = await self._source.fetch()
                if not token.usable_at(self._clock()):
                    raise BrokerProtocolError("token source returned an already-expiring token")
                self._token = token
            return self._token.value

    def invalidate(self) -> None:
        self._token = None
