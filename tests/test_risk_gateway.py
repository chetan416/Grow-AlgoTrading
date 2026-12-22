"""Risk decision rules (M9 step 2, T-40): each limit at, just inside and just outside."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Product, Segment, Side
from growalgo.risk.gateway import decide
from growalgo.risk.limits import load_risk_config
from growalgo.risk.model import (
    DataStatus,
    Health,
    Holding,
    LockoutState,
    LockoutView,
    OrderIntent,
    PendingEntry,
    Reconciliation,
    RiskContext,
    RiskDecision,
)

ROOT = Path(__file__).resolve().parent.parent
CONFIG, CONFIG_HASH = load_risk_config(ROOT / "config" / "risk_limits.json")
LIMITS = CONFIG.for_mode(TradingMode.PAPER)
IST = ZoneInfo("Asia/Kolkata")
SIGNAL, SESSION = date(2026, 12, 22), date(2026, 12, 23)


class Calendar:
    """Weekdays trade, except the listed holidays; chosen years verified."""

    def __init__(self, holidays: tuple[date, ...] = (), verified: tuple[int, ...] = (2026,)):
        self.holidays, self.verified = holidays, verified

    def is_trading_day(self, d: date) -> bool:
        return d.weekday() < 5 and d not in self.holidays

    def is_verified(self, year: int) -> bool:
        return year in self.verified


def at(hh: int, mm: int, d: date = SESSION) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def intent(**kw: Any) -> OrderIntent:
    base: dict[str, Any] = {
        "strategy_id": "tf1",
        "strategy_version": "1.0.0",
        "strategy_config_hash": "abc",
        "symbol": "AAA",
        "side": Side.BUY,
        "quantity": 100,
        "reference_price": 500.0,  # notional 50,000 = 5 % of equity
        "signal_date": SIGNAL,
        "session": SESSION,
        "stop_pct": 0.05,  # loss at stop 2,500 = 0.25 %
        "exit_rule": "TF-1 chandelier stop",
    }
    base.update(kw)
    return OrderIntent(**base)


def exit_intent(**kw: Any) -> OrderIntent:
    base: dict[str, Any] = {"side": Side.SELL, "stop_pct": None, "exit_rule": None}
    base.update(kw)
    return intent(**base)


def ctx(**kw: Any) -> RiskContext:
    base: dict[str, Any] = {
        "mode": TradingMode.PAPER,
        "now": at(9, 15),
        "equity": 1_000_000.0,
        "cash": 1_000_000.0,
        "peak_equity": 1_000_000.0,
        "lockout": LockoutView(LockoutState.UNLOCKED),
        "latest_session": SIGNAL,
        "data_status": DataStatus.CURRENT,
        "broker": Health.HEALTHY,
        "reconciliation": Reconciliation.MATCHED,
    }
    base.update(kw)
    return RiskContext(**base)


def held(sym: str = "AAA", sid: str = "tf1", shares: int = 100, mark: float = 500.0) -> Holding:
    return Holding(sym, sid, shares, mark)


def run(
    i: OrderIntent | None = None, c: RiskContext | None = None, cal: Any = None
) -> RiskDecision:
    return decide(i or intent(), c or ctx(), LIMITS, CONFIG_HASH, cal or Calendar())


def failed(d: RiskDecision) -> set[str]:
    return {e.rule_id for e in d.failed}


def test_clean_entry_and_exit_are_approved_with_full_evidence() -> None:
    d = run()
    assert d.approved, d.failed
    assert len(d.evaluations) == 23 and len({e.rule_id for e in d.evaluations}) == 23
    assert d.config_hash == CONFIG_HASH and d.mode is TradingMode.PAPER
    e = run(exit_intent(), ctx(holdings=(held(),)))
    assert e.approved, e.failed
    assert len(e.evaluations) == 11  # exits face only the rules that keep a sale safe


def test_decision_never_changes_the_intent_and_is_deterministic() -> None:
    i = intent(quantity=999)  # far too big
    a, b = run(i), run(i)
    assert a.intent is i and not a.approved
    assert a == b


# --- exposure limits at, just inside and just outside ------------------------------


@pytest.mark.parametrize(("qty", "ok"), [(199, True), (200, True), (201, False)])
def test_position_weight(qty: int, ok: bool) -> None:
    d = run(intent(quantity=qty, stop_pct=0.01))  # 200 x 500 = 10 % exactly
    assert ("exposure.position" not in failed(d)) is ok


@pytest.mark.parametrize(("stop", "ok"), [(0.0999, True), (0.1, True), (0.1001, False)])
def test_risk_per_trade(stop: float, ok: bool) -> None:
    d = run(intent(stop_pct=stop))  # 50,000 x 0.1 = 5,000 = 0.5 % exactly
    assert ("exposure.risk_per_trade" not in failed(d)) is ok


@pytest.mark.parametrize(("cash", "ok"), [(250_001.0, True), (250_000.0, True), (249_999.0, False)])
def test_cash_floor(cash: float, ok: bool) -> None:
    d = run(c=ctx(cash=cash))  # (250,000 - 50,000) / 1,000,000 = 20 % exactly
    assert ("exposure.cash_floor" not in failed(d)) is ok


def test_cash_floor_counts_pending_entries() -> None:
    pending = (PendingEntry("p1", "BBB", "vb1", 1.0),)
    assert "exposure.cash_floor" in failed(run(c=ctx(cash=250_000.0, pending_entries=pending)))


@pytest.mark.parametrize(("n", "ok"), [(8, True), (9, True), (10, False)])
def test_total_positions(n: int, ok: bool) -> None:
    holdings = tuple(held(f"H{k}", "vb1", 10, 100.0) for k in range(n))
    assert ("positions.total" not in failed(run(c=ctx(holdings=holdings)))) is ok


def test_total_positions_count_pending_entries() -> None:
    holdings = tuple(held(f"H{k}", "vb1", 10, 100.0) for k in range(8))
    pending = (PendingEntry("p1", "BBB", "vb1", 1_000.0),)
    assert "positions.total" not in failed(run(c=ctx(holdings=holdings)))
    assert "positions.total" not in failed(run(c=ctx(holdings=holdings, pending_entries=pending)))
    two = (*pending, PendingEntry("p2", "CCC", "vb1", 1_000.0))
    assert "positions.total" in failed(run(c=ctx(holdings=holdings, pending_entries=two)))


@pytest.mark.parametrize(("n", "ok"), [(3, True), (4, True), (5, False)])
def test_strategy_position_budget(n: int, ok: bool) -> None:
    holdings = tuple(held(f"H{k}", "tf1", 10, 100.0) for k in range(n))
    assert ("positions.strategy" not in failed(run(c=ctx(holdings=holdings)))) is ok


@pytest.mark.parametrize(
    ("value", "ok"), [(449_999.0, True), (450_000.0, True), (450_001.0, False)]
)
def test_strategy_exposure_budget(value: float, ok: bool) -> None:
    holdings = (held("H0", "tf1", 1, value),)  # + 50,000 = 50 % exactly
    assert ("positions.strategy" not in failed(run(c=ctx(holdings=holdings, cash=2e6)))) is ok


@pytest.mark.parametrize(
    ("today", "ok"),
    [
        ({"tf1": 9}, True),
        ({"tf1": 10}, False),  # per-strategy cap 10
        ({"tf1": 5, "vb1": 9, "x": 5}, True),  # total becomes 20
        ({"tf1": 5, "vb1": 10, "x": 5}, False),  # total becomes 21
    ],
)
def test_entries_per_day(today: dict[str, int], ok: bool) -> None:
    assert ("orders.per_day" not in failed(run(c=ctx(entries_today=today)))) is ok


# --- drawdown ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("equity", "ok"), [(851_000.0, True), (850_000.0, False), (849_000.0, False)]
)
def test_hard_drawdown_blocks_entries_directly(equity: float, ok: bool) -> None:
    c = ctx(equity=equity, cash=equity)  # peak 1,000,000: 15 % at 850,000
    assert ("drawdown.hard" not in failed(run(c=c))) is ok


def test_soft_drawdown_halves_the_size_limits() -> None:
    # 8 % below the peak: weight cap 5 % and risk cap 0.25 % of current equity
    c = ctx(equity=920_000.0, cash=920_000.0)
    ok = intent(quantity=92, stop_pct=0.05)  # 46,000 = 5 %, risk 2,300 = 0.25 %
    over = intent(quantity=93, stop_pct=0.05)
    assert run(ok, c).approved
    assert {"exposure.position", "exposure.risk_per_trade"} <= failed(run(over, c))
    just_above_soft = ctx(equity=920_100.0, cash=920_100.0, peak_equity=1_000_000.0)
    assert run(intent(quantity=93), just_above_soft).approved  # 7.99 %: full size


def test_lockout_size_factor_also_applies() -> None:
    c = ctx(lockout=LockoutView(LockoutState.UNLOCKED, size_factor=0.5))
    assert "exposure.position" in failed(run(intent(quantity=101, stop_pct=0.01), c))


# --- price, instrument, session ------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "ok"), [(550.0, True), (550.01, False), (450.0, True), (449.99, False), (None, True)]
)
def test_price_sanity(limit: float | None, ok: bool) -> None:
    d = run(intent(limit_price=limit, quantity=90))
    assert ("order.price" not in failed(d)) is ok


@pytest.mark.parametrize(
    "change",
    [{"product": Product.MIS}, {"segment": Segment.FNO}, {"series": "BE"}],
)
def test_only_nse_cash_delivery_eq(change: dict[str, Any]) -> None:
    assert "instrument.allowed" in failed(run(intent(**change)))
    assert "instrument.allowed" in failed(run(exit_intent(**change), ctx(holdings=(held(),))))


@pytest.mark.parametrize(
    ("now", "ok"),
    [
        (at(9, 0), True),
        (at(8, 59), False),
        (at(15, 25), True),
        (at(15, 26), False),
        (at(9, 15, date(2026, 12, 22)), False),
    ],
)
def test_order_window(now: datetime, ok: bool) -> None:
    assert ("session.window" not in failed(run(c=ctx(now=now)))) is ok


def test_session_must_be_a_verified_trading_day() -> None:
    assert "session.trading_day" in failed(run(cal=Calendar(holidays=(SESSION,))))
    unverified = run(cal=Calendar(verified=()))
    assert "session.trading_day" in failed(unverified)
    assert "not verified" in next(e.message for e in unverified.failed)


def test_quantity_must_be_positive() -> None:
    assert "order.quantity" in failed(run(intent(quantity=0)))


# --- state rules ---------------------------------------------------------------------


def test_lockout_blocks_entries_but_not_exits_unless_positions_are_uncertain() -> None:
    reduce_only = ctx(
        lockout=LockoutView(LockoutState.REDUCE_ONLY, ("daily_loss",)), holdings=(held(),)
    )
    assert "lockout.entries" in failed(run(intent(symbol="BBB"), reduce_only))
    assert run(exit_intent(), reduce_only).approved
    halted = dataclasses.replace(reduce_only, lockout=LockoutView(LockoutState.HALTED, ("x",)))
    assert run(exit_intent(), halted).approved  # D3: exits allowed in a halt
    unsure = dataclasses.replace(
        reduce_only, lockout=LockoutView(LockoutState.HALTED, ("recon",), exits_allowed=False)
    )
    assert "lockout.exits" in failed(run(exit_intent(), unsure))


def test_duplicates_are_refused() -> None:
    i = intent()
    assert "duplicate.intent" in failed(run(i, ctx(intents_approved=frozenset({i.intent_id}))))
    assert "duplicate.symbol" in failed(run(i, ctx(holdings=(held("AAA", "vb1"),))))
    pending = (PendingEntry("p", "AAA", "vb1", 1.0),)
    assert "duplicate.symbol" in failed(run(i, ctx(pending_entries=pending)))


def test_restricted_symbols_cannot_be_bought_but_can_be_sold() -> None:
    c = ctx(restricted=frozenset({"AAA"}), holdings=(held(),))
    assert "instrument.unrestricted" in failed(run(intent(), ctx(restricted=frozenset({"AAA"}))))
    assert run(exit_intent(), c).approved


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"data_status": DataStatus.STALE}, "data.current"),
        ({"latest_session": date(2026, 12, 21)}, "data.current"),
        ({"latest_session": None}, "data.current"),
        ({"broker": Health.DEGRADED}, "broker.healthy"),
        ({"reconciliation": Reconciliation.UNKNOWN}, "reconciliation.matched"),
    ],
)
def test_health_inputs_block_entries(change: dict[str, Any], rule: str) -> None:
    assert rule in failed(run(c=ctx(**change)))


def test_signal_must_precede_the_session() -> None:
    d = run(intent(signal_date=SESSION), ctx(latest_session=SESSION))
    assert "data.current" in failed(d)


def test_exits_ignore_data_and_broker_health_but_need_reconciled_positions() -> None:
    c = ctx(data_status=DataStatus.STALE, broker=Health.DEGRADED, holdings=(held(),))
    assert run(exit_intent(), c).approved
    c2 = dataclasses.replace(c, reconciliation=Reconciliation.MISMATCH)
    assert "reconciliation.matched" in failed(run(exit_intent(), c2))


def test_modes() -> None:
    assert run(c=ctx(mode=TradingMode.RESEARCH)).approved  # backtests
    live = run(c=ctx(mode=TradingMode.LIVE))
    assert "mode.allowed" in failed(live)
    assert "M15" in next(e.message for e in live.failed if e.rule_id == "mode.allowed")


def test_disabled_or_unknown_strategy_gets_no_entry_but_may_exit() -> None:
    d = run(intent(strategy_id="zz1"))
    assert {"strategy.enabled", "positions.strategy"} <= failed(d)
    sell = exit_intent(strategy_id="zz1")
    assert run(sell, ctx(holdings=(held("AAA", "zz1"),))).approved


@pytest.mark.parametrize(
    ("holding", "qty", "ok"),
    [
        (None, 100, False),
        (held("AAA", "vb1"), 100, False),
        (held(), 101, False),
        (held(), 100, True),
        (held(), 40, True),
    ],
)
def test_exit_needs_a_matching_holding(holding: Holding | None, qty: int, ok: bool) -> None:
    c = ctx(holdings=() if holding is None else (holding,))
    assert ("exit.holding" not in failed(run(exit_intent(quantity=qty), c))) is ok


@pytest.mark.parametrize(
    "change", [{"stop_pct": None}, {"stop_pct": 0.0}, {"stop_pct": 0.5}, {"exit_rule": ""}]
)
def test_entry_must_name_its_exit(change: dict[str, Any]) -> None:
    assert "entry.exit_rule" in failed(run(intent(**change)))


# --- fail closed ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"equity": 0.0},
        {"cash": float("nan")},
        {"peak_equity": 900_000.0},
        {"now": datetime(2026, 12, 23, 9, 15)},  # noqa: DTZ001 - naive on purpose
    ],
)
def test_bad_context_is_rejected_by_name(change: dict[str, Any]) -> None:
    d = run(c=ctx(**change))
    assert "context.complete" in failed(d) or "session.window" in failed(d)
    assert not d.approved


def test_missing_inputs_default_to_rejection() -> None:
    bare = RiskContext(
        mode=TradingMode.PAPER,
        now=at(9, 15),
        equity=1e6,
        cash=1e6,
        peak_equity=1e6,
        lockout=LockoutView(LockoutState.UNLOCKED),
    )
    assert {"data.current", "broker.healthy", "reconciliation.matched"} <= failed(run(c=bare))


def test_an_error_inside_a_rule_rejects() -> None:
    class Broken(Calendar):
        def is_verified(self, year: int) -> bool:
            raise RuntimeError("calendar file unreadable")

    d = run(cal=Broken())
    assert not d.approved and "risk.internal_error" in failed(d)
    assert "unreadable" in next(e.message for e in d.failed)


def test_property_risk_never_changes_an_order() -> None:
    """Acceptance criterion 7, over 500 seeded random intents and contexts: the
    decision carries the very intent it was given (risk approves or rejects; it
    never resizes), it is deterministic, and every rule is reported."""
    import numpy as np  # noqa: PLC0415

    rng = np.random.default_rng(20261223)
    lockouts = [
        LockoutView(LockoutState.UNLOCKED),
        LockoutView(LockoutState.REDUCE_ONLY, size_factor=0.5),
        LockoutView(LockoutState.HALTED),
    ]
    for _ in range(500):
        equity = float(rng.uniform(1e5, 1e7))
        side = Side.BUY if rng.random() < 0.7 else Side.SELL
        i = intent(
            side=side,
            quantity=int(rng.integers(1, 5_000)),
            reference_price=float(rng.uniform(10, 5_000)),
            limit_price=None if rng.random() < 0.5 else float(rng.uniform(10, 5_000)),
            stop_pct=float(rng.uniform(0.01, 0.2)) if side is Side.BUY else None,
            exit_rule="rule" if side is Side.BUY else None,
        )
        c = ctx(
            equity=equity,
            cash=float(rng.uniform(0, equity)),
            peak_equity=equity * float(rng.uniform(1.0, 1.3)),
            lockout=lockouts[int(rng.integers(0, 3))],
            holdings=(held(shares=int(rng.integers(1, 5_000))),) if rng.random() < 0.5 else (),
            now=at(int(rng.integers(8, 17)), int(rng.integers(0, 60))),
        )
        before = dataclasses.replace(i)
        d = run(i, c)
        assert d.intent is i and i == before
        assert d == run(i, c)
        assert len(d.evaluations) == (23 if side is Side.BUY else 11)
