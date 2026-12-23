"""The replay check: the M8 engine must reproduce paper trading (M10_PLAN §3.4).

Each evening the backtest engine is run over the paper period, on the same
panel, strategies, allocation, limits, costs and capital, and compared with what
paper recorded: every proposed order, every risk verdict, every fill (to the
paisa), every close and every risk mark.

The engine is given the operational facts paper recorded and a backtest cannot
know, so that it follows the same path instead of diverging forever after the
first missed morning:

- the external risk events (operator lockouts and resumes, health lockouts),
  each applied before the decisions of the session it preceded;
- ``not_sent``: orders paper decided but never took to an open (missed or
  expired morning, broker refusal, unknown outcome, cancellation). They are
  every intent up to the session with no fill record.

Everything else is recomputed. A difference is **explained** only when paper's
risk rejected an order for an operational reason the engine assumes healthy
(the order window, data freshness, broker, reconciliation). Any other
difference is a bug until shown otherwise: the evening enters a RECONCILIATION
lockout (M10_PLAN §6).
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from growalgo.backtest.engine import BacktestConfig, BacktestResult, run_backtest
from growalgo.backtest.portfolio import SimPortfolio
from growalgo.backtest.risk_bridge import BacktestRisk, is_external
from growalgo.execution.lifecycle import IntentStatus
from growalgo.paper.run import PaperRun
from growalgo.risk.lockout import Cause, EventKind, RiskEvent
from growalgo.storage.paper_ledger import FillRecord, IntentRecord, PaperLedger
from growalgo.strategies.base import Strategy
from growalgo.strategies.market import MarketData

# Rules on facts a backtest assumes healthy (risk_bridge.ASSUMPTIONS), so a
# rejection by them alone is an explained difference.
OPERATIONAL_RULES = frozenset(
    {
        "session.window",
        "data.current",
        "broker.healthy",
        "reconciliation.matched",
        "context.complete",
        "risk.internal_error",
    }
)
PRICE_TOL = 0.005  # half a paisa
MONEY_TOL = 0.01
RECOMPUTED = frozenset({Cause.DAILY_LOSS, Cause.DRAWDOWN_HARD})


@dataclass(frozen=True, slots=True)
class Difference:
    session: date
    what: str
    explained: bool = False


@dataclass
class ReplayReport:
    sessions: int
    compared: Counter[str] = field(default_factory=Counter)
    differences: list[Difference] = field(default_factory=list)

    @property
    def unexplained(self) -> list[Difference]:
        return [d for d in self.differences if not d.explained]

    @property
    def matched(self) -> bool:
        return not self.unexplained

    def summary(self) -> str:
        counts = ", ".join(f"{n} {k}" for k, n in sorted(self.compared.items()))
        return (
            f"replay over {self.sessions} sessions: {counts};"
            f" {len(self.unexplained)} unexplained, "
            f"{len(self.differences) - len(self.unexplained)} explained differences"
        )


def replay(  # noqa: PLR0913 - the paper run and the panel it is compared on
    run: PaperRun,
    ledger: PaperLedger,
    md: MarketData,
    strategies: Sequence[Strategy],
    *,
    session: date,
    next_session: date,
) -> ReplayReport:
    """Run the engine over ``run.start .. session`` and compare it with paper's records."""
    try:
        first, last = md.date_index(str(run.start)), md.date_index(str(session))
    except KeyError as exc:
        raise ValueError(f"the panel does not cover the paper period: {exc}") from exc
    if last != len(md.dates) - 1:
        raise ValueError("the panel must end at the session replayed")
    intents = [r for r in ledger.intents() if r.intent.signal_date <= session]
    fills = ledger.fills()
    filled = {f.intent_id for f, _ in fills}
    report = ReplayReport(sessions=last - first + 1)

    external: list[RiskEvent] = []
    for e in ledger.db.risk_events():
        if not is_external(e):
            continue
        if e.session is None:
            when = e.at.date()
            report.differences.append(
                Difference(when, f"external risk event without a session: {e.kind} {e.cause}")
            )
            continue
        external.append(e)
    not_sent = frozenset(
        r.intent.intent_id
        for r in intents
        if r.intent.session <= session and r.intent.intent_id not in filled
    )
    config = BacktestConfig(
        run.capital,
        run.policy,
        run.fill_rules,
        first_row=first,
        last_row=last,
        risk=BacktestRisk(
            run.limits,
            run.risk_hash,
            next_session=next_session,
            external_events=tuple(external),
        ),
        not_sent=not_sent,
    )
    result = run_backtest(md, strategies, run.costs, config)
    by_id = {r.intent.intent_id: r for r in intents}
    _proposals(result, by_id, report)
    _verdicts(result, by_id, ledger, report)
    _fills(result, fills, run, report)
    _closes(result, ledger, report)
    _risk(result, ledger, report)
    return report


# --- comparisons -----------------------------------------------------------------------


def _day(d: object) -> date:
    out: date = d.astype("datetime64[D]").item()  # type: ignore[attr-defined]
    return out


def _proposals(result: BacktestResult, paper: dict[str, IntentRecord], rep: ReplayReport) -> None:
    engine = {p.intent_id: p for p in result.proposals}
    for iid, p in engine.items():
        o, day = p.order, _day(p.decided)
        r = paper.get(iid)
        rep.compared["proposals"] += 1
        if r is None:
            rep.differences.append(
                Difference(
                    day,
                    f"engine proposed {o.side.value} {o.quantity} {o.symbol}"
                    f" ({o.identity.strategy_id}); paper did not",
                )
            )
            continue
        i = r.intent
        same = (
            i.side is o.side
            and i.quantity == o.quantity
            and i.symbol == o.symbol
            and i.strategy_id == o.identity.strategy_id
            and _same_price(i.limit_price, o.limit)
            and math.isclose(r.slippage_bps, o.slippage_bps)
            and tuple(r.exit_reasons) == tuple(x.value for x in o.exit_reasons)
        )
        if not same:
            rep.differences.append(
                Difference(
                    day,
                    f"{o.symbol} {o.side.value}: engine {o.quantity} @ limit {o.limit},"
                    f" paper {i.quantity} @ limit {i.limit_price}",
                )
            )
    for iid, r in paper.items():
        if iid not in engine:
            i = r.intent
            rep.differences.append(
                Difference(
                    i.signal_date,
                    f"paper proposed {i.side.value} {i.quantity} {i.symbol}"
                    f" ({i.strategy_id}); the engine did not",
                )
            )


def _verdict(ledger: PaperLedger, iid: str) -> bool | None:
    seen = {s for s, _ in ledger.history(iid)}
    if IntentStatus.RISK_APPROVED in seen:
        return True
    if IntentStatus.RISK_REJECTED in seen:
        return False
    return None


def _failed_rules(ledger: PaperLedger, iid: str) -> set[str]:
    rows = ledger.db.read(
        "SELECT evaluations FROM risk_decisions WHERE intent_id = ? ORDER BY decided_at DESC"
        " LIMIT 1",
        (iid,),
    )
    if not rows:
        return set()
    return {e["rule_id"] for e in json.loads(rows[0][0]) if not e["passed"]}


def _verdicts(
    result: BacktestResult, paper: dict[str, IntentRecord], ledger: PaperLedger, rep: ReplayReport
) -> None:
    for p in result.proposals:
        if p.intent_id not in paper:
            continue  # reported by _proposals
        verdict = _verdict(ledger, p.intent_id)
        if verdict is None:
            continue  # not decided in paper (missed, expired, or still to come)
        rep.compared["verdicts"] += 1
        if verdict == p.approved:
            continue
        failed = _failed_rules(ledger, p.intent_id)
        explained = not verdict and bool(failed) and failed <= OPERATIONAL_RULES
        word = "approved" if p.approved else "rejected"
        rep.differences.append(
            Difference(
                _day(p.decided),
                f"{p.order.symbol} {p.order.side.value}: engine {word}, paper"
                f" {'approved' if verdict else 'rejected'}"
                + (f" ({', '.join(sorted(failed))})" if failed else ""),
                explained,
            )
        )


def _fills(
    result: BacktestResult,
    fills: list[tuple[FillRecord, IntentRecord]],
    run: PaperRun,
    rep: ReplayReport,
) -> None:
    costing = SimPortfolio(run.capital, run.costs)
    engine = {(_day(f.session), f.order.symbol, f.order.side): f for f in result.fills}
    paper = {(f.session, r.intent.symbol, r.intent.side): f for f, r in fills}
    for key in sorted(set(engine) | set(paper), key=lambda k: (k[0], k[1], k[2].value)):
        day, sym, side = key
        e, p = engine.get(key), paper.get(key)
        rep.compared["fills"] += 1
        if e is None or p is None:
            who = "paper" if e is None else "engine"
            rep.differences.append(
                Difference(day, f"{side.value} {sym}: only {who} has a fill record")
            )
            continue
        e_costs = costing.costs_for(e) if e.quantity else 0.0
        if (
            e.status.value != p.status
            or e.quantity != p.quantity
            or abs(e.price - p.price) > PRICE_TOL
            or abs(e_costs - p.costs) > PRICE_TOL
        ):
            rep.differences.append(
                Difference(
                    day,
                    f"{side.value} {sym}: engine {e.status.value} {e.quantity} @ {e.price:.4f}"
                    f" (costs {e_costs:.2f}), paper {p.status} {p.quantity} @ {p.price:.4f}"
                    f" (costs {p.costs:.2f})",
                )
            )


def _closes(result: BacktestResult, ledger: PaperLedger, rep: ReplayReport) -> None:
    snaps = {s.session: s for s in ledger.snapshots()}
    for k, d in enumerate(result.dates):
        day = _day(d)
        s = snaps.get(day)
        rep.compared["closes"] += 1
        if s is None:
            rep.differences.append(Difference(day, "no paper snapshot for this close"))
            continue
        pairs = [
            ("equity", result.equity[k], s.equity),
            ("cash", result.cash[k], s.cash),
            ("costs", result.costs_cum[k], s.costs_cum),
        ]
        for sid, series in result.strategy_pnl.items():
            pairs.append((f"{sid} net P&L", series[k], s.strategy_pnl.get(sid, (0.0, 0.0))[0]))
        for name, e, p in pairs:
            if abs(float(e) - p) > MONEY_TOL:
                rep.differences.append(
                    Difference(day, f"{name}: engine {float(e):,.2f}, paper {p:,.2f}")
                )
    if len(result.dates):
        last = snaps.get(_day(result.dates[-1]))
        if last is not None:
            e_pos = {k: round(v, 6) for k, v in result.open_positions.items()}
            p_pos = {k: round(v, 6) for k, v in last.positions.items()}
            if e_pos != p_pos:
                rep.differences.append(
                    Difference(last.session, f"positions: engine {e_pos}, paper {p_pos}")
                )


def _risk(result: BacktestResult, ledger: PaperLedger, rep: ReplayReport) -> None:
    if result.risk is None:
        return
    first = _day(result.dates[0]) if len(result.dates) else None

    def facts(events: Sequence[RiskEvent]) -> tuple[dict[date, float], Counter[tuple[str, date]]]:
        marks: dict[date, float] = {}
        entered: Counter[tuple[str, date]] = Counter()
        for e in events:
            if e.session is None or (first is not None and e.session < first):
                continue
            if e.kind is EventKind.MARK and e.value is not None:
                marks[e.session] = e.value
            elif e.kind is EventKind.ENTER and e.cause in RECOMPUTED and not is_external(e):
                entered[(e.cause.value, e.session)] += 1
        return marks, entered

    e_marks, e_enter = facts(result.risk.events)
    p_marks, p_enter = facts(ledger.db.risk_events())
    for day in sorted(set(e_marks) | set(p_marks)):
        rep.compared["risk marks"] += 1
        e, p = e_marks.get(day), p_marks.get(day)
        if e is None or p is None or abs(e - p) > MONEY_TOL:
            rep.differences.append(Difference(day, f"risk mark: engine {e}, paper {p}"))
    for (cause, day), _ in (e_enter - p_enter).items():
        rep.differences.append(Difference(day, f"engine entered {cause}; paper did not"))
    for (cause, day), _ in (p_enter - e_enter).items():
        rep.differences.append(Difference(day, f"paper entered {cause}; the engine did not"))


def _same_price(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=0, abs_tol=1e-9)
