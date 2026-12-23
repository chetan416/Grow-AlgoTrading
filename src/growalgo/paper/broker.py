"""The paper broker: a ``BrokerPort`` whose order book lives in ``trading.db`` (M10 §3.5).

It plays Groww's part for paper trading and nothing more:

- it keeps **its own** order book (``paper_broker_orders``/``_states``), separate
  from the engine's intents, so reconciliation compares two records;
- it refuses a reused ``order_ref`` (like Groww's GA007);
- it never decides a price. The evening cycle settles each order from the
  session's bar with the backtest's fill rules (:meth:`settle`);
- every order is a DAY order: whatever is not filled is cancelled at settlement;
- faults can be injected for tests (not sent, rejected, accepted then timeout).

Holdings follow the corporate-action ratios the engine recorded
(``position_rescales``): a split is a market fact applied to every holder, not a
trading decision. Cash is capital minus purchases and charges plus sales.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal

from growalgo.broker.errors import (
    BrokerNotFoundError,
    BrokerRejectedError,
    BrokerUnavailableError,
    DuplicateOrderRefError,
    OrderOutcomeUnknownError,
)
from growalgo.broker.fake import Fault
from growalgo.domain.trading import (
    AccountProfile,
    Funds,
    Holding,
    OrderAck,
    OrderRequest,
    OrderSnapshot,
    OrderState,
    Position,
    Product,
    Segment,
    Side,
)
from growalgo.storage.paper_ledger import PaperLedger


class PaperBroker:
    def __init__(
        self,
        ledger: PaperLedger,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.ledger, self.db, self.clock = ledger, ledger.db, clock
        self.calls: list[str] = []
        self._faults: list[Fault] = []

    @property
    def name(self) -> str:
        return "paper"

    def inject(self, *faults: Fault) -> None:
        self._faults.extend(faults)

    # --- settlement (the evening cycle) ----------------------------------------------

    def settle(  # noqa: PLR0913 - one settlement's facts
        self,
        order_ref: str,
        *,
        session: date,
        filled: int,
        price: float,
        costs: float,
        remark: str = "",
    ) -> OrderState:
        """Close a DAY order from its session's bar: filled, part-filled then
        cancelled, or cancelled unfilled. Refused for an order already closed."""
        snap = self._snapshot(order_ref)
        if snap is None:
            raise BrokerNotFoundError(f"paper order {order_ref} not found")
        if snap.state.is_terminal:
            raise ValueError(f"paper order {order_ref} is already {snap.state.value}")
        if not 0 <= filled <= (snap.quantity or 0):
            raise ValueError("filled quantity outside the order")
        state = OrderState.FILLED if filled == snap.quantity else OrderState.CANCELLED
        self._append(
            order_ref,
            state,
            filled,
            Decimal(repr(price)) if filled else None,
            Decimal(repr(costs)),
            session,
            remark or ("filled" if filled else "day order expired unfilled"),
        )
        return state

    # --- BrokerPort ------------------------------------------------------------------

    async def get_profile(self) -> AccountProfile:
        self.calls.append("get_profile")
        return AccountProfile(
            nse_enabled=True, bse_enabled=False, ddpi_enabled=False, active_segments=("CASH",)
        )

    async def get_funds(self) -> Funds:
        self.calls.append("get_funds")
        account = self.ledger.account()
        cash = Decimal(repr(account[0])) if account else Decimal(0)
        charges = Decimal(0)
        for req, row in self._closed():
            value = Decimal(row["average_price"] or 0) * row["filled_quantity"]
            cost = Decimal(row["costs"])
            charges += cost
            cash += (value if req.side is Side.SELL else -value) - cost
        return Funds(available_cash=cash, margin_used=Decimal(0), charges=charges)

    async def get_positions(self, segment: Segment | None = None) -> tuple[Position, ...]:
        self.calls.append("get_positions")
        return ()  # delivery only: no intraday positions; holdings carry the shares

    async def get_holdings(self) -> tuple[Holding, ...]:
        self.calls.append("get_holdings")
        qty: dict[str, float] = defaultdict(float)
        cost: dict[str, Decimal] = defaultdict(Decimal)
        events: list[tuple[date, int, int, str, float, Decimal]] = []
        for k, x in enumerate(self.ledger.rescales()):
            events.append((x.session, 0, k, x.symbol, x.ratio, Decimal(0)))
        for k, (req, row) in enumerate(self._closed()):
            n = row["filled_quantity"]
            if n:
                signed = n if req.side is Side.BUY else -n
                value = Decimal(row["average_price"]) * n
                kind = 2 if req.side is Side.BUY else 1
                events.append((date.fromisoformat(row["session"]), kind, k, req.trading_symbol,
                               float(signed), value))  # fmt: skip
        for _, kind, _, sym, amount, value in sorted(events):
            if kind == 0:
                qty[sym] *= amount
            elif kind == 2:
                qty[sym] += amount
                cost[sym] += value
            else:
                qty[sym] += amount
                if qty[sym] < 1:
                    qty[sym], cost[sym] = 0.0, Decimal(0)
        out = []
        for sym in sorted(qty):
            n = math.floor(qty[sym] + 1e-9)
            if n >= 1:
                out.append(Holding(trading_symbol=sym, quantity=n, average_price=cost[sym] / n))
        return tuple(out)

    async def get_order(self, order_ref: str, segment: Segment) -> OrderSnapshot:
        self.calls.append("get_order")
        snap = self._snapshot(order_ref)
        if snap is None or segment is not Segment.CASH:
            raise BrokerNotFoundError(f"paper order {order_ref} not found", code="GA004")
        return snap

    async def list_orders(self, segment: Segment) -> tuple[OrderSnapshot, ...]:
        self.calls.append("list_orders")
        if segment is not Segment.CASH:
            return ()
        refs = [
            r[0] for r in self.db.read("SELECT order_ref FROM paper_broker_orders ORDER BY rowid")
        ]
        return tuple(s for s in (self._snapshot(r) for r in refs) if s is not None)

    async def place_order(self, request: OrderRequest) -> OrderAck:
        self.calls.append("place_order")
        fault = self._faults.pop(0) if self._faults else None
        if fault is Fault.NOT_SENT:
            raise BrokerUnavailableError("paper: connection not established")
        if self._snapshot(request.order_ref) is not None:
            raise DuplicateOrderRefError("paper: duplicate order reference id", code="GA007")
        if fault is Fault.REJECT:
            raise BrokerRejectedError("paper: bad request", code="GA001")
        if request.product is not Product.CNC or request.segment is not Segment.CASH:
            raise BrokerRejectedError("paper: only CNC delivery in the cash segment", code="GA001")
        broker_id = "PAPER" + request.order_ref
        now = self.clock()
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO paper_broker_orders VALUES (?,?,?,?)",
                (request.order_ref, broker_id, request.model_dump_json(), _ts(now)),
            )
            c.execute(
                "INSERT INTO paper_broker_states (order_ref, state, filled_quantity,"
                " average_price, costs, session, remark, at) VALUES (?,?,0,NULL,'0',NULL,?,?)",
                (request.order_ref, OrderState.OPEN.value, "accepted (paper)", _ts(now)),
            )
        if fault is Fault.ACCEPTED_THEN_TIMEOUT:
            raise OrderOutcomeUnknownError("paper: read timeout after sending")
        return OrderAck(
            order_ref=request.order_ref,
            broker_order_id=broker_id,
            state=OrderState.OPEN,
            broker_status="OPEN",
        )

    async def cancel_order(self, broker_order_id: str, segment: Segment) -> OrderAck:
        self.calls.append("cancel_order")
        rows = self.db.read(
            "SELECT order_ref FROM paper_broker_orders WHERE broker_order_id = ?",
            (broker_order_id,),
        )
        snap = self._snapshot(rows[0][0]) if rows else None
        if snap is None or segment is not Segment.CASH:
            raise BrokerNotFoundError(f"paper order {broker_order_id} not found", code="GA004")
        if snap.state.is_terminal:
            raise BrokerRejectedError("paper: order already terminal", code="GA006")
        assert snap.order_ref is not None  # noqa: S101 - stored with every order
        self._append(snap.order_ref, OrderState.CANCELLED, 0, None, Decimal(0), None, "cancelled")
        return OrderAck(
            order_ref=snap.order_ref,
            broker_order_id=broker_order_id,
            state=OrderState.CANCELLED,
            broker_status="CANCELLED",
        )

    # --- helpers ---------------------------------------------------------------------

    def _append(  # noqa: PLR0913, PLR0917 - one state row
        self,
        order_ref: str,
        state: OrderState,
        filled: int,
        price: Decimal | None,
        costs: Decimal,
        session: date | None,
        remark: str,
    ) -> None:
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO paper_broker_states (order_ref, state, filled_quantity,"
                " average_price, costs, session, remark, at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    order_ref,
                    state.value,
                    filled,
                    None if price is None else str(price),
                    str(costs),
                    None if session is None else session.isoformat(),
                    remark,
                    _ts(self.clock()),
                ),
            )

    def _snapshot(self, order_ref: str) -> OrderSnapshot | None:
        rows = self.db.read(
            "SELECT o.broker_order_id, o.request, o.placed_at, s.* FROM paper_broker_orders o"
            " JOIN paper_broker_states s ON s.order_ref = o.order_ref"
            " WHERE o.order_ref = ? ORDER BY s.seq DESC LIMIT 1",
            (order_ref,),
        )
        if not rows:
            return None
        r = rows[0]
        req = OrderRequest.model_validate(json.loads(r["request"]))
        return OrderSnapshot(
            order_ref=order_ref,
            broker_order_id=r["broker_order_id"],
            state=OrderState(r["state"]),
            broker_status=r["state"],
            trading_symbol=req.trading_symbol,
            side=req.side,
            quantity=req.quantity,
            filled_quantity=r["filled_quantity"],
            average_fill_price=None if r["average_price"] is None else Decimal(r["average_price"]),
            remark=r["remark"],
            created_at=datetime.fromisoformat(r["placed_at"]),
            observed_at=self.clock().astimezone(UTC),
        )

    def _closed(self) -> list[tuple[OrderRequest, sqlite3.Row]]:
        rows = self.db.read(
            "SELECT o.request, s.* FROM paper_broker_states s JOIN paper_broker_orders o"
            " ON o.order_ref = s.order_ref WHERE s.state IN ('FILLED', 'CANCELLED')"
            " ORDER BY s.seq"
        )
        return [(OrderRequest.model_validate(json.loads(r["request"])), r) for r in rows]


def _ts(d: datetime) -> str:
    return d.astimezone(UTC).isoformat()
