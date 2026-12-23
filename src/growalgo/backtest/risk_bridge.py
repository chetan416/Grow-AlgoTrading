"""The risk gateway inside a backtest (M9_PLAN D5).

The same ``growalgo.risk`` code that will authorise paper and live orders
decides every backtest order, so daily-loss and drawdown rules shape backtest
results the way they would shape real ones.

What a backtest cannot know is fed as an explicit assumption and reported:

- broker connection ``HEALTHY`` and reconciliation ``MATCHED`` on every day;
- market data ``CURRENT``: the signal is always from the latest session;
- the session calendar is the panel's own dates (each is a trading day by
  construction), so the NSE holiday list's verification does not apply;
- approvals are not persisted (no ``trading.db``): the decision is used directly.

The mode is RESEARCH, which uses the PAPER limits.

**Replay of paper trading (M10_PLAN §3.4).** Paper records operational facts a
backtest cannot know: operator lockouts and resumes, health lockouts (stale
data, broker, reconciliation). Given as ``external_events``, each stamped with
the session whose decisions it preceded, they are applied just before that
session's risk checks, so the replay faces the lockouts paper faced. Everything
else (marks, daily-loss and hard-drawdown lockouts) is recomputed and compared.
``next_session`` is the trading day after the panel's last row, so the last
close can decide orders as paper's evening does.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np

from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.risk.gateway import decide, size_factor
from growalgo.risk.limits import RiskLimits
from growalgo.risk.lockout import (
    Cause,
    EventKind,
    RiskEvent,
    RiskState,
    fold,
    on_close,
    on_session_start,
    view,
)
from growalgo.risk.lockout import peak_equity as risk_peak
from growalgo.risk.model import (
    DataStatus,
    Health,
    Holding,
    OrderIntent,
    PendingEntry,
    Reconciliation,
    RiskContext,
    RiskDecision,
)
from growalgo.strategies.market import MarketData

IST = ZoneInfo("Asia/Kolkata")
SUBMIT_AT = time(9, 15)  # orders for a session are decided at its open

EXTERNAL_CAUSES = frozenset({Cause.OPERATOR, Cause.STALE_DATA, Cause.BROKER, Cause.RECONCILIATION})

ASSUMPTIONS = (
    "risk gateway inputs assumed healthy in the backtest: broker connected,"
    " reconciliation matched, market data current (M9 D5)"
)


@dataclass(frozen=True, slots=True)
class BacktestRisk:
    limits: RiskLimits
    config_hash: str
    next_session: date | None = None  # the trading day after the panel's last row
    external_events: tuple[RiskEvent, ...] = ()  # recorded by paper; each has ``session``

    def __post_init__(self) -> None:
        for e in self.external_events:
            if e.session is None or not is_external(e):
                raise ValueError(f"not an external risk event with a session: {e}")


def is_external(e: RiskEvent) -> bool:
    """Events a backtest cannot produce itself: operator actions and health lockouts."""
    if e.kind is EventKind.MARK:
        return False
    if e.actor == "operator" or e.kind is EventKind.PEAK_RESET:
        return True
    return e.cause in EXTERNAL_CAUSES


class PanelCalendar:
    """Every panel date is a trading day, and ``extra`` (the session after it); nothing else."""

    def __init__(self, dates: np.ndarray, extra: date | None = None) -> None:
        self._days = {d.astype("datetime64[D]").item() for d in dates}
        if extra is not None:
            self._days.add(extra)

    def is_trading_day(self, d: date) -> bool:
        return d in self._days

    def is_verified(self, year: int) -> bool:
        return True


def _day(d: np.datetime64) -> date:
    result: date = d.astype("datetime64[D]").item()
    return result


@dataclass
class RiskLedger:
    """What risk did during a run: every lockout event and every rejection."""

    events: list[RiskEvent] = field(default_factory=list)
    size_factors: dict[date, float] = field(default_factory=dict)  # sessions sized below 1x
    # (recorded at every close, whether or not an entry was proposed)
    rejected: list[RiskDecision] = field(default_factory=list)
    approved: int = 0
    rejected_total: int = 0  # still counted after ``compact`` empties ``rejected``
    rejections_by_rule: Counter[str] = field(default_factory=Counter)

    def compact(self) -> RiskLedger:
        """Counts and lockout changes only: no per-decision records, no daily marks."""
        changes = [e for e in self.events if e.kind is not EventKind.MARK]
        return replace(self, rejected=[], events=changes)

    def lockouts_entered(self) -> Counter[str]:
        return Counter(
            e.cause.value for e in self.events if e.kind is EventKind.ENTER and e.cause is not None
        )


class RiskBridge:
    def __init__(self, md: MarketData, risk: BacktestRisk) -> None:
        self.md, self.risk = md, risk
        self.calendar = PanelCalendar(md.dates, risk.next_session)
        self.ledger = RiskLedger()
        self.state = RiskState()
        self.approved_ids: set[str] = set()
        self._external: dict[date, list[RiskEvent]] = {}
        for e in risk.external_events:
            if e.session is not None:  # always: checked by BacktestRisk
                self._external.setdefault(e.session, []).append(e)

    def _append(self, events: list[RiskEvent]) -> None:
        if events:
            self.ledger.events.extend(events)
            self.state = fold(self.ledger.events)

    def session_of(self, t: int) -> date:
        """The session orders decided at the close of row ``t`` are for."""
        if t + 1 < len(self.md.dates):
            return _day(self.md.dates[t + 1])
        if self.risk.next_session is not None:
            return self.risk.next_session
        return _day(self.md.dates[t]) + timedelta(days=1)

    def before_decisions(self, t: int) -> None:
        """Apply the recorded external events that preceded the next session's checks."""
        self._append(self._external.pop(self.session_of(t), []))

    def close(self, t: int, equity: float) -> None:
        """Record the close of row ``t``, then open the next session's lockout state."""
        session, nxt = _day(self.md.dates[t]), self.session_of(t)
        at = datetime.combine(session, time(15, 30), IST).astimezone(UTC)
        self._append(
            on_close(
                self.state,
                session=session,
                next_session=nxt,
                equity=equity,
                at=at,
                limits=self.risk.limits,
            )
        )
        self._append(on_session_start(self.state, session=nxt, at=at, limits=self.risk.limits))
        f = self.size_factor(
            RiskContext(
                mode=TradingMode.RESEARCH,
                now=at,
                equity=equity,
                cash=equity,
                peak_equity=risk_peak(self.state, equity),
                lockout=view(self.state, self.risk.limits, equity),
            )
        )
        if f < 1:
            self.ledger.size_factors[nxt] = f

    def context(  # noqa: PLR0913 - the portfolio's state at the decision
        self,
        t: int,
        *,
        equity: float,
        cash: float,
        holdings: tuple[Holding, ...],
        pending: tuple[PendingEntry, ...],
        entries_today: dict[str, int],
    ) -> RiskContext:
        j_flags = self.md.ca_review[t]
        if self.md.surveillance is not None:
            j_flags = j_flags | self.md.surveillance[t]
        restricted = frozenset(str(s) for s in self.md.symbols[np.flatnonzero(j_flags)])
        return RiskContext(
            mode=TradingMode.RESEARCH,
            now=datetime.combine(self.session_of(t), SUBMIT_AT, IST),
            equity=equity,
            cash=cash,
            peak_equity=risk_peak(self.state, equity),
            lockout=view(self.state, self.risk.limits, equity),
            holdings=holdings,
            pending_entries=pending,
            entries_today=dict(entries_today),
            intents_approved=frozenset(self.approved_ids),
            latest_session=_day(self.md.dates[t]),
            data_status=DataStatus.CURRENT,
            restricted=restricted,
            broker=Health.HEALTHY,
            reconciliation=Reconciliation.MATCHED,
        )

    def size_factor(self, context: RiskContext) -> float:
        """The sizing multiplier risk publishes (soft drawdown, lockout). The
        allocator sizes with it; risk itself never resizes an order (D4)."""
        return size_factor(context, self.risk.limits)

    def check(self, intent: OrderIntent, context: RiskContext) -> bool:
        d = decide(intent, context, self.risk.limits, self.risk.config_hash, self.calendar)
        if d.approved:
            self.ledger.approved += 1
            self.approved_ids.add(intent.intent_id)
        else:
            self.ledger.rejected.append(d)
            self.ledger.rejected_total += 1
            self.ledger.rejections_by_rule.update(e.rule_id for e in d.failed)
        return d.approved


def entry_intent(  # noqa: PLR0913 - an entry's facts
    *,
    strategy_id: str,
    version: str,
    config_hash: str,
    symbol: str,
    quantity: int,
    reference_price: float,
    limit: float | None,
    stop_pct: float,
    signal: date,
    session: date,
) -> OrderIntent:
    return OrderIntent(
        strategy_id=strategy_id,
        strategy_version=version,
        strategy_config_hash=config_hash,
        symbol=symbol,
        side=Side.BUY,
        quantity=quantity,
        reference_price=reference_price,
        signal_date=signal,
        session=session,
        limit_price=limit,
        stop_pct=stop_pct,
        exit_rule=f"{strategy_id} {version} exit rules",
    )


def exit_intent(  # noqa: PLR0913
    *,
    strategy_id: str,
    version: str,
    config_hash: str,
    symbol: str,
    shares: float,
    reference_price: float,
    signal: date,
    session: date,
) -> OrderIntent:
    return OrderIntent(
        strategy_id=strategy_id,
        strategy_version=version,
        strategy_config_hash=config_hash,
        symbol=symbol,
        side=Side.SELL,
        quantity=max(1, math.floor(shares + 1e-9)),
        reference_price=reference_price,
        signal_date=signal,
        session=session,
    )
