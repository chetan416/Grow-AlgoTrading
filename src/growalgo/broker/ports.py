"""The broker port: the only broker interface the engine depends on (ADR-0004).

Implementations: :class:`growalgo.broker.fake.FakeBroker` (tests, paper) and
:class:`growalgo.broker.groww.adapter.GrowwBroker`. A market-data port is added
in M4.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from growalgo.domain.trading import (
    AccountProfile,
    Funds,
    Holding,
    OrderAck,
    OrderRequest,
    OrderSnapshot,
    Position,
    Segment,
)


@runtime_checkable
class BrokerPort(Protocol):
    @property
    def name(self) -> str: ...

    async def get_profile(self) -> AccountProfile: ...

    async def get_funds(self) -> Funds: ...

    async def get_positions(self, segment: Segment | None = None) -> tuple[Position, ...]: ...

    async def get_holdings(self) -> tuple[Holding, ...]: ...

    async def get_order(self, order_ref: str, segment: Segment) -> OrderSnapshot:
        """Look an order up by **our** reference. Raises ``BrokerNotFoundError`` if absent."""
        ...

    async def list_orders(self, segment: Segment) -> tuple[OrderSnapshot, ...]:
        """All of today's orders in ``segment``."""
        ...

    async def place_order(self, request: OrderRequest) -> OrderAck:
        """Submit once. Never retried by the adapter.

        Raises ``OrderOutcomeUnknownError`` when the broker may have acted, and
        ``DuplicateOrderRefError`` when the reference already exists.
        """
        ...

    async def cancel_order(self, broker_order_id: str, segment: Segment) -> OrderAck: ...
