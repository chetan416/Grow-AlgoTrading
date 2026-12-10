"""Broker error taxonomy (ADR-0007 §2).

The single most important distinction is between errors that **prove** a write
was not applied and :class:`OrderOutcomeUnknownError`, where the broker may or
may not have acted. CLAUDE.md §8: never blindly retry an order whose status is
unknown; reconcile by ``order_ref`` first.

``retryable`` is advice for *read* calls only. Order writes are never retried
automatically, whatever the error.
"""

from __future__ import annotations


class BrokerError(Exception):
    """Base class. Messages are redacted and never contain credentials."""

    retryable: bool = False

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class BrokerUnavailableError(BrokerError):
    """Broker unreachable or temporarily failing. For writes: the request was provably not sent."""

    retryable = True


class BrokerRateLimitedError(BrokerError):
    """Rate limit hit (by the broker, or by our own client-side budget)."""

    retryable = True


class BrokerAuthError(BrokerError):
    """Token missing, expired or rejected (HTTP 401). The request was not processed."""


class BrokerPermissionError(BrokerError):
    """Authenticated but not allowed (HTTP 403 / GA005)."""


class BrokerNotFoundError(BrokerError):
    """The requested entity does not exist (HTTP 404 / GA004)."""


class BrokerRejectedError(BrokerError):
    """The broker explicitly refused the request (HTTP 400 / GA001 / GA006). Not applied."""


class DuplicateOrderRefError(BrokerError):
    """GA007: an order with this reference already exists. Reconcile; do not resubmit."""


class OrderOutcomeUnknownError(BrokerError):
    """A write may or may not have been applied. Reconcile by order_ref; never resubmit blindly."""


class BrokerProtocolError(BrokerError):
    """The broker answered with something we cannot interpret."""


class CapabilityDisabledError(BrokerError):
    """The operation is deliberately disabled in this build or configuration."""
