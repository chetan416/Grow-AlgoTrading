"""The risk decision: every rule, every time, with evidence (M9_PLAN §3).

``decide`` evaluates **all** rules for an intent (no short-circuit, so a
rejection lists every reason) and approves only if every one passed. It never
changes the intent: risk approves or rejects, it does not resize (D4). Any
unexpected error rejects (fail closed).

Entries face every rule. Exits face only what keeps a sale safe: a known,
reconciled holding of at least that size owned by the same strategy, a valid
instrument and session, a sane price, and a lockout that allows exits. Exits are
never blocked by exposure, data-freshness, order-count or drawdown rules,
because blocking a sale cannot reduce risk.

LIVE is refused in M9: live trading needs the readiness checks of M15
(ADR-0003), which do not exist yet.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Exchange, Product, Segment, Side
from growalgo.observability.events import RuleEvaluation
from growalgo.risk.limits import RiskLimits
from growalgo.risk.model import (
    DataStatus,
    Health,
    LockoutState,
    OrderIntent,
    Reconciliation,
    RiskContext,
    RiskDecision,
    TradingCalendar,
    Verdict,
)

IST = ZoneInfo("Asia/Kolkata")
TOL = 1e-9  # relative tolerance at a limit: exactly at the limit passes

Rule = Callable[[OrderIntent, RiskContext, RiskLimits, TradingCalendar], RuleEvaluation]


def _ev(
    rule_id: str,
    passed: bool,
    message: str,
    threshold: float | str | None = None,
    actual: float | str | None = None,
) -> RuleEvaluation:
    if isinstance(actual, float):
        actual = round(actual, 6)
    if isinstance(threshold, float):
        threshold = round(threshold, 6)
    return RuleEvaluation(
        rule_id=rule_id, passed=passed, threshold=threshold, actual=actual, message=message[:300]
    )


def _le(value: float, limit: float) -> bool:
    return value <= limit * (1 + TOL) + TOL


# --- rules for every intent --------------------------------------------------------


def context_complete(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    problems = []
    if c.now.utcoffset() is None:
        problems.append("now is not timezone-aware")
    for name in ("equity", "cash", "peak_equity"):
        v = getattr(c, name)
        if not math.isfinite(v):
            problems.append(f"{name} is not finite")
    if not c.equity > 0:
        problems.append("equity is not positive")
    if c.peak_equity < c.equity * (1 - TOL):
        problems.append("peak_equity is below equity")
    if not i.reference_price > 0 or not math.isfinite(i.reference_price):
        problems.append("reference_price is not positive")
    ok = not problems
    return _ev("context.complete", ok, "; ".join(problems) or "inputs complete")


def mode_allowed(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    if c.mode is TradingMode.LIVE:
        return _ev(
            "mode.allowed",
            False,
            "LIVE is not enabled: readiness checks are M15 (ADR-0003)",
            actual=c.mode.value,
        )
    return _ev("mode.allowed", True, f"{c.mode.value} run", actual=c.mode.value)


def instrument_allowed(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    ok = (
        i.exchange is Exchange.NSE
        and i.segment is Segment.CASH
        and i.product is Product.CNC
        and i.series == "EQ"
    )
    got = f"{i.exchange.value}/{i.segment.value}/{i.product.value}/{i.series}"
    return _ev("instrument.allowed", ok, "NSE cash delivery, EQ only (D1)", "NSE/CASH/CNC/EQ", got)


def quantity_valid(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    return _ev("order.quantity", i.quantity > 0, "quantity must be positive", 1, i.quantity)


def price_sane(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    if i.limit_price is None:
        return _ev("order.price", True, "market order at the open", lim.max_limit_deviation, 0.0)
    if not i.reference_price > 0:
        return _ev("order.price", False, "no reference price to compare the limit with")
    dev = abs(i.limit_price / i.reference_price - 1)
    return _ev(
        "order.price",
        _le(dev, lim.max_limit_deviation),
        "limit within the allowed distance of the reference close (D7)",
        lim.max_limit_deviation,
        dev,
    )


def session_valid(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    if not cal.is_verified(i.session.year):
        return _ev(
            "session.trading_day",
            False,
            f"NSE holiday list for {i.session.year} is not verified",
            actual=i.session.isoformat(),
        )
    ok = cal.is_trading_day(i.session)
    return _ev(
        "session.trading_day", ok, "order session is an NSE trading day", None, str(i.session)
    )


def in_order_window(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    if c.now.utcoffset() is None:
        return _ev("session.window", False, "time unknown (not timezone-aware)")
    local = c.now.astimezone(IST)
    start, end = lim.order_window_ist
    ok = local.date() == i.session and start <= local.time() <= end
    window = f"{i.session} {start:%H:%M}-{end:%H:%M} IST"
    return _ev(
        "session.window", ok, "submitted inside the order window", window, f"{local:%F %H:%M}"
    )


def not_duplicate(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    # Only an approval can lead to an order, so only an earlier approval blocks a
    # repeat; a rejected signal may be re-evaluated (e.g. once the window opens).
    ok = i.intent_id not in c.intents_approved
    return _ev(
        "duplicate.intent", ok, "this signal has not been approved before", None, i.intent_id
    )


def lockout_allows(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    lv = c.lockout
    causes = ", ".join(lv.causes) or "none"
    if i.is_entry:
        ok = lv.state is LockoutState.UNLOCKED
        return _ev("lockout.entries", ok, f"causes: {causes}", "UNLOCKED", lv.state.value)
    return _ev(
        "lockout.exits", lv.exits_allowed, f"causes: {causes}", "exits allowed", lv.state.value
    )


def reconciled(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    ok = c.reconciliation is Reconciliation.MATCHED
    return _ev(
        "reconciliation.matched",
        ok,
        "positions agree with the broker",
        "MATCHED",
        c.reconciliation.value,
    )


# --- exits only ----------------------------------------------------------------------


def exit_holding(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    h = next((h for h in c.holdings if h.symbol == i.symbol), None)
    if i.side is not Side.SELL:
        return _ev("exit.holding", False, "an exit must be a sell")
    if h is None:
        return _ev("exit.holding", False, f"no holding of {i.symbol}: selling would go short")
    if h.strategy_id != i.strategy_id:
        return _ev("exit.holding", False, f"{i.symbol} is held by {h.strategy_id}")
    return _ev(
        "exit.holding",
        i.quantity <= h.shares,
        "sell no more than is held (no short selling)",
        h.shares,
        i.quantity,
    )


# --- entries only ----------------------------------------------------------------------


def strategy_enabled(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    s = lim.strategies.get(i.strategy_id)
    ok = s is not None and s.enabled
    state = "absent" if s is None else ("enabled" if s.enabled else "disabled")
    return _ev("strategy.enabled", ok, f"{i.strategy_id} is {state} in {c.mode.value}", None, state)


def has_exit_rule(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    ok = i.stop_pct is not None and 0 < i.stop_pct < 0.5 and bool(i.exit_rule)
    return _ev(
        "entry.exit_rule",
        ok,
        "every entry names its exit rule and stop distance (G09 #5)",
        "0 < stop < 0.5",
        i.stop_pct,
    )


def instrument_unrestricted(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    ok = i.symbol not in c.restricted
    return _ev(
        "instrument.unrestricted",
        ok,
        "not on a surveillance list or under corporate-action review",
        None,
        "restricted" if not ok else "clear",
    )


def data_current(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    problems = []
    if c.data_status is not DataStatus.CURRENT:
        problems.append(f"market data status {c.data_status.value}")
    if c.latest_session is None:
        problems.append("latest session unknown")
    elif c.latest_session != i.signal_date:
        problems.append(f"signal on {i.signal_date} but latest data is {c.latest_session}")
    if i.signal_date >= i.session:
        problems.append("signal date is not before the order session")
    return _ev(
        "data.current",
        not problems,
        "; ".join(problems) or "signal from the latest complete session",
        "CURRENT",
        c.data_status.value,
    )


def broker_healthy(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    ok = c.broker is Health.HEALTHY
    return _ev("broker.healthy", ok, "broker connection healthy", "HEALTHY", c.broker.value)


def one_owner(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    held = any(h.symbol == i.symbol for h in c.holdings)
    pending = any(p.symbol == i.symbol for p in c.pending_entries)
    ok = not held and not pending
    why = "held" if held else ("entry pending" if pending else "free")
    return _ev("duplicate.symbol", ok, "one owner and one live entry per stock", None, why)


def drawdown(c: RiskContext) -> float:
    return max(0.0, (c.peak_equity - c.equity) / c.peak_equity) if c.peak_equity > 0 else 1.0


def size_factor(c: RiskContext, lim: RiskLimits) -> float:
    computed = lim.drawdown_soft_size_factor if drawdown(c) >= lim.drawdown_soft else 1.0
    return min(computed, c.lockout.size_factor)


def drawdown_hard(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    dd = drawdown(c)
    return _ev(
        "drawdown.hard",
        dd < lim.drawdown_hard,
        "below the hard drawdown limit (checked directly, not only via the lockout)",
        lim.drawdown_hard,
        dd,
    )


def position_weight(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    f = size_factor(c, lim)
    cap = lim.max_position_weight * f
    w = i.notional / c.equity if c.equity > 0 else math.inf
    note = f" (sizes x{f} under the soft drawdown limit)" if f < 1 else ""
    return _ev("exposure.position", _le(w, cap), "order notional / equity" + note, cap, w)


def risk_per_trade(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    f = size_factor(c, lim)
    cap = lim.max_risk_per_trade * f
    stop = i.stop_pct if i.stop_pct is not None else math.inf
    r = i.quantity * i.reference_price * stop / c.equity if c.equity > 0 else math.inf
    return _ev("exposure.risk_per_trade", _le(r, cap), "loss at the stop / equity", cap, r)


def cash_floor(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    committed = sum(p.notional for p in c.pending_entries)
    after = (c.cash - committed - i.notional) / c.equity if c.equity > 0 else -math.inf
    ok = after >= lim.min_cash_fraction * (1 - TOL) - TOL
    return _ev(
        "exposure.cash_floor",
        ok,
        "cash left after this and pending entries / equity (explicit costs excluded)",
        lim.min_cash_fraction,
        after,
    )


def total_positions(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    n = len(c.holdings) + len(c.pending_entries) + 1
    return _ev(
        "positions.total", n <= lim.max_positions, "positions incl. pending", lim.max_positions, n
    )


def strategy_budget(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    s = lim.strategies.get(i.strategy_id)
    if s is None:
        return _ev("positions.strategy", False, f"no budget for {i.strategy_id}")
    mine_h = [h for h in c.holdings if h.strategy_id == i.strategy_id]
    mine_p = [p for p in c.pending_entries if p.strategy_id == i.strategy_id]
    n = len(mine_h) + len(mine_p) + 1
    exposure = (sum(h.value for h in mine_h) + sum(p.notional for p in mine_p) + i.notional) / (
        c.equity if c.equity > 0 else math.inf
    )
    ok = n <= s.max_positions and _le(exposure, s.max_exposure)
    return _ev(
        "positions.strategy",
        ok,
        f"{i.strategy_id}: {n} of {s.max_positions} positions, exposure {exposure:.4f}",
        s.max_exposure,
        exposure,
    )


def entries_today(
    i: OrderIntent, c: RiskContext, lim: RiskLimits, cal: TradingCalendar
) -> RuleEvaluation:
    mine = c.entries_today.get(i.strategy_id, 0) + 1
    total = sum(c.entries_today.values()) + 1
    ok = mine <= lim.max_entries_per_strategy_per_day and total <= lim.max_entries_per_day
    return _ev(
        "orders.per_day",
        ok,
        f"entries today: {i.strategy_id} {mine} of {lim.max_entries_per_strategy_per_day},"
        f" all {total} of {lim.max_entries_per_day}",
        lim.max_entries_per_strategy_per_day,
        mine,
    )


COMMON: tuple[Rule, ...] = (
    context_complete,
    mode_allowed,
    instrument_allowed,
    quantity_valid,
    price_sane,
    session_valid,
    in_order_window,
    not_duplicate,
    lockout_allows,
    reconciled,
)
ENTRY_ONLY: tuple[Rule, ...] = (
    strategy_enabled,
    has_exit_rule,
    instrument_unrestricted,
    data_current,
    broker_healthy,
    one_owner,
    drawdown_hard,
    position_weight,
    risk_per_trade,
    cash_floor,
    total_positions,
    strategy_budget,
    entries_today,
)
EXIT_ONLY: tuple[Rule, ...] = (exit_holding,)


def decide(
    intent: OrderIntent,
    context: RiskContext,
    limits: RiskLimits,
    config_hash: str,
    calendar: TradingCalendar,
) -> RiskDecision:
    rules = COMMON + (ENTRY_ONLY if intent.is_entry else EXIT_ONLY)
    evaluations = []
    for rule in rules:
        try:
            evaluations.append(rule(intent, context, limits, calendar))
        except Exception as exc:  # noqa: BLE001 - any failure inside a rule rejects
            evaluations.append(
                _ev(
                    "risk.internal_error",
                    False,
                    f"{rule.__name__} raised {type(exc).__name__}: {exc}",
                )
            )
    verdict = Verdict.APPROVED if all(e.passed for e in evaluations) else Verdict.REJECTED
    decided_at = context.now if context.now.utcoffset() is not None else datetime.now(IST)
    return RiskDecision(intent, context.mode, verdict, tuple(evaluations), config_hash, decided_at)
