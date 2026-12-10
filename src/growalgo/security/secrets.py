"""Secret providers (ADR-0003).

Secrets are fetched on demand, returned as ``SecretStr`` (whose ``repr`` and
``str`` show ``**********``), and registered with the log redactor.

- :class:`KeychainSecretProvider` — default on macOS (login Keychain).
- :class:`EnvSecretProvider` — for a future Linux VPS (systemd EnvironmentFile).

Only the trading engine and broker authentication code may use this module
(enforced by tests/test_architecture.py).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum
from typing import Protocol

import keyring
from keyring.errors import KeyringError
from pydantic import SecretStr

from growalgo.security.redaction import register_secret

KEYCHAIN_SERVICE = "growalgo"


class SecretName(StrEnum):
    GROWW_API_KEY = "GROWW_API_KEY"
    # Daily token pasted by the owner from Groww's Trading APIs page (ADR-0007 §3).
    GROWW_ACCESS_TOKEN = "GROWW_ACCESS_TOKEN"  # noqa: S105 - a name, not a value; secret-scan: allow
    GROWW_API_SECRET = "GROWW_API_SECRET"  # noqa: S105 - a name, not a value; secret-scan: allow
    GROWW_TOTP_SECRET = "GROWW_TOTP_SECRET"  # noqa: S105 - a name, not a value; secret-scan: allow
    ALERT_BOT_TOKEN = "ALERT_BOT_TOKEN"  # noqa: S105 - a name, not a value


class MissingSecretError(LookupError):
    """A required secret is not available. The message never contains secret values."""


class SecretProvider(Protocol):
    def get(self, name: SecretName) -> SecretStr: ...


def _wrap(name: SecretName, value: str | None, where: str) -> SecretStr:
    if not value:
        raise MissingSecretError(f"secret {name.value} not found in {where}")
    register_secret(value)
    return SecretStr(value)


class KeychainSecretProvider:
    """Read secrets from the macOS login Keychain via ``keyring``."""

    def __init__(self, service: str = KEYCHAIN_SERVICE) -> None:
        self._service = service

    def get(self, name: SecretName) -> SecretStr:
        try:
            value = keyring.get_password(self._service, name.value)
        except KeyringError as exc:
            raise MissingSecretError(
                f"keychain unavailable for {name.value}: {type(exc).__name__}"
            ) from None
        return _wrap(name, value, f"keychain service '{self._service}'")


class EnvSecretProvider:
    """Read secrets from environment variables named exactly like :class:`SecretName`."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = os.environ if environ is None else environ

    def get(self, name: SecretName) -> SecretStr:
        return _wrap(name, self._environ.get(name.value), "environment")
