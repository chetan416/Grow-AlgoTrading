"""What P3 can honestly say about P2's paper records and the backtest registry.

Read-only, from ``trading.db`` (PAPER) and ``experiments.db``. Every view says
plainly when its file does not exist yet, and every paper view is labelled
simulated. The lockout state is computed with the risk engine's own fold
(``risk.lockout``), so the UI cannot disagree with what risk enforces.

P2 runs as scheduled jobs (ADR-0014), not a resident process: between runs it
is not running, and that is normal. The Control Center shows when the last
evening run completed instead of a heartbeat.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Literal

from growalgo.controlcenter.schemas import (
    ComponentStatus,
    CycleStepView,
    HoldoutClaimView,
    LockoutCauseView,
    LockoutStateName,
    PaperFillView,
    PaperOrders,
    PaperOrderView,
    PaperPortfolio,
    PaperPositionView,
    PaperSnapshotView,
    PaperSource,
    ResearchTrials,
    RiskDecisionView,
    RiskEventView,
    RiskStatus,
    StatusStepView,
    StrategyPnlView,
    TrialView,
)
from growalgo.risk.lockout import BLOCKS_EXITS, SEVERITY, Cause, fold
from growalgo.risk.model import LockoutState
from growalgo.storage.trading_reader import TradingReader, TrialReader, failed_rules

EVENING_DONE = "evening.done"  # paper.evening.DONE (P3 may not import paper; a test checks)
ORDERS_SHOWN = 200
DECISIONS_SHOWN = 100
RISK_EVENTS_SHOWN = 100
STEPS_SHOWN = 12

CLEARS: dict[Cause, str] = {
    Cause.DAILY_LOSS: "After the blocked session (or operator RESUME if the limits say manual)",
    Cause.OPERATOR: "Operator RESUME",
    Cause.STALE_DATA: "Automatically, once market data is current again",
    Cause.BROKER: "Automatically, once the broker is healthy again",
    Cause.DRAWDOWN_HARD: "Operator RESUME with a reason; risk's peak then resets",
    Cause.RECONCILIATION: "Operator RESUME with a reason, once reconciliation matches",
}


def source(reader: TradingReader) -> PaperSource:
    stored = reader.stored_mode()
    if not reader.exists:
        detail = "No paper records yet: the paper jobs have not run"
    elif stored is None:
        detail = "trading.db exists but holds no records yet"
    elif stored != reader.mode.value:
        detail = f"This file holds {stored} records; it is not shown as {reader.mode.value}"
    else:
        detail = "Simulated paper records written by the P2 jobs"
    return PaperSource(available=reader.available, path=str(reader.path), detail=detail)


def _snapshot(r: Any) -> PaperSnapshotView:
    return PaperSnapshotView(
        session=date.fromisoformat(r["session"]),
        equity=r["equity"],
        cash=r["cash"],
        exposure=r["exposure"],
        costs_cum=r["costs_cum"],
    )


def paper_portfolio(reader: TradingReader) -> PaperPortfolio:
    account = reader.account()
    snaps = reader.snapshots()
    latest_row = snaps[-1] if snaps else None
    latest = _snapshot(latest_row) if latest_row is not None else None
    capital = account[0] if account else None

    positions: list[PaperPositionView] = []
    strategies: list[StrategyPnlView] = []
    if latest_row is not None:
        buys = reader.buys_by_symbol()
        held: dict[str, float] = json.loads(latest_row["positions"])
        for symbol, shares in sorted(held.items()):
            b = buys.get(symbol)
            positions.append(
                PaperPositionView(
                    symbol=symbol,
                    shares=shares,
                    strategy_id=b["strategy_id"] if b else None,
                    entry_session=date.fromisoformat(b["session"]) if b else None,
                    entry_price=b["price"] if b else None,
                )
            )
        for sid, (net, costs) in sorted(json.loads(latest_row["strategy_pnl"]).items()):
            strategies.append(
                StrategyPnlView(strategy_id=sid, net_pnl=net, costs=costs, gross_pnl=net + costs)
            )

    net_return = gross_return = None
    if latest is not None and capital:
        net_return = latest.equity / capital - 1
        gross_return = (latest.equity + latest.costs_cum) / capital - 1

    evening = reader.last_session_with(EVENING_DONE)
    return PaperPortfolio(
        source=source(reader),
        capital_inr=capital,
        start=account[1] if account else None,
        latest=latest,
        net_return=net_return,
        gross_return=gross_return,
        positions=tuple(positions),
        strategies=tuple(strategies),
        history=tuple(_snapshot(r) for r in snaps),
        last_evening=evening[0] if evening else None,
        last_evening_at=evening[1] if evening else None,
        recent_steps=tuple(
            CycleStepView(
                session=date.fromisoformat(r["session"]),
                step=r["step"],
                completed_at=datetime.fromisoformat(r["completed_at"]),
                detail=r["detail"],
            )
            for r in reader.cycle_steps(STEPS_SHOWN)
        ),
    )


def paper_orders(reader: TradingReader) -> PaperOrders:
    counts = reader.status_counts()
    return PaperOrders(
        source=source(reader),
        counts=counts,
        total=sum(counts.values()),
        items=order_views(reader, reader.intents(ORDERS_SHOWN)),
    )


def order_views(reader: TradingReader, intents: list[Any]) -> tuple[PaperOrderView, ...]:
    """Intent rows with their status history, risk decision and fills."""
    ids = [r["intent_id"] for r in intents]
    history = reader.status_history(ids)
    decisions = reader.decisions_for(ids)
    fills: dict[str, list[PaperFillView]] = {i: [] for i in ids}
    for f in reader.fills(ids):
        fills[f["intent_id"]].append(
            PaperFillView(
                session=date.fromisoformat(f["session"]),
                status=f["status"],
                quantity=f["quantity"],
                price=f["price"],
                costs=f["costs"],
                slippage_bps=f["slippage_bps"],
            )
        )
    items = []
    for r in intents:
        steps = history[r["intent_id"]]
        d = decisions.get(r["intent_id"])
        items.append(
            PaperOrderView(
                intent_id=r["intent_id"],
                session=date.fromisoformat(r["session"]),
                signal_date=date.fromisoformat(r["signal_date"]),
                strategy_id=r["strategy_id"],
                strategy_version=r["strategy_version"],
                symbol=r["symbol"],
                side=r["side"],
                quantity=r["quantity"],
                reference_price=r["reference_price"],
                limit_price=r["limit_price"],
                exit_reasons=tuple(json.loads(r["exit_reasons"])),
                status=steps[-1]["status"] if steps else None,
                history=tuple(
                    StatusStepView(
                        status=s["status"], at=datetime.fromisoformat(s["at"]), detail=s["detail"]
                    )
                    for s in steps
                ),
                risk_verdict=d["verdict"] if d else None,
                risk_decision_id=d["decision_id"] if d else None,
                failed_rules=tuple(failed_rules(d["evaluations"])) if d else (),
                fills=tuple(fills[r["intent_id"]]),
            )
        )
    return tuple(items)


def lockout_state(reader: TradingReader) -> tuple[LockoutStateName, bool | None, str]:
    """The lockout as risk computes it, or UNKNOWN when there is no paper record."""
    if not reader.available:
        return "UNKNOWN", None, "No paper records yet: the paper jobs have not run"
    state = fold(reader.risk_events())
    causes = sorted(state.active)
    if not causes:
        return "UNLOCKED", True, "No lockout active (paper)"
    halted = any(SEVERITY[c] is LockoutState.HALTED for c in causes)
    exits = not any(c in BLOCKS_EXITS for c in causes)
    detail = "Paper: " + ", ".join(c.value for c in causes)
    return ("HALTED" if halted else "REDUCE_ONLY"), exits, detail


def risk_status(reader: TradingReader) -> RiskStatus:
    events = reader.risk_events()
    state = fold(events)
    lockout, exits, _ = lockout_state(reader)
    last = state.last_mark
    dd = None
    if last is not None and last.value is not None and state.peak:
        dd = max(0.0, (state.peak - last.value) / state.peak)
    verdicts = reader.verdict_counts()
    return RiskStatus(
        source=source(reader),
        lockout=lockout,
        causes=tuple(
            LockoutCauseView(
                cause=c.value,
                since=e.at,
                session=e.session,
                actor=e.actor,
                detail=e.detail,
                clears=CLEARS[c],
            )
            for c, e in sorted(state.active.items())
        ),
        exits_allowed=exits,
        peak_equity=state.peak,
        last_mark=None if last is None else last.value,
        last_mark_session=None if last is None else last.session,
        drawdown=dd,
        approved=verdicts.get("APPROVED", 0),
        rejected=verdicts.get("REJECTED", 0),
        rejections_by_rule=dict(sorted(reader.rejected_rules().items(), key=lambda kv: -kv[1])),
        decisions=tuple(
            RiskDecisionView(
                decision_id=r["decision_id"],
                decided_at=datetime.fromisoformat(r["decided_at"]),
                intent_id=r["intent_id"],
                verdict=r["verdict"],
                strategy_id=r["strategy_id"],
                symbol=r["symbol"],
                side=r["side"],
                session=date.fromisoformat(r["session"]),
                failed_rules=tuple(failed_rules(r["evaluations"])),
                config_hash=r["config_hash"],
            )
            for r in reader.decisions(DECISIONS_SHOWN)
        ),
        events=tuple(
            RiskEventView(
                at=e.at,
                kind=e.kind.value,
                cause=None if e.cause is None else e.cause.value,
                session=e.session,
                value=e.value,
                actor=e.actor,
                detail=e.detail,
            )
            for e in reversed(events[-RISK_EVENTS_SHOWN:])
        ),
    )


def p2_component(reader: TradingReader) -> ComponentStatus:
    state: Literal["NOT_RUNNING", "UNKNOWN"] = "NOT_RUNNING"
    evening = reader.last_session_with(EVENING_DONE)
    if not reader.available:
        detail = "Paper jobs have not run yet (scheduled jobs, ADR-0014)"
        at = None
    elif evening is None:
        detail = "Scheduled jobs (ADR-0014): no evening run has completed yet"
        at = None
    else:
        detail = f"Scheduled jobs (ADR-0014), idle between runs: evening for {evening[0]} completed"
        at = evening[1]
    return ComponentStatus(
        component="P2_TRADING_ENGINE", state=state, last_heartbeat=at, detail=detail
    )


# --- research ------------------------------------------------------------------------


def _num(d: Any, *path: str) -> float | None:
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return float(d) if isinstance(d, int | float) else None


def research_trials(reader: TrialReader) -> ResearchTrials:
    items = []
    for r in reader.trials():
        m = json.loads(r["metrics"])
        trades = _num(m, "trades_net", "count")
        if trades is None:
            trades = _num(m, "trades")
        items.append(
            TrialView(
                trial_id=r["trial_id"],
                recorded_at=datetime.fromisoformat(r["recorded_at"]),
                evaluation_set=r["evaluation_set"],
                strategies=tuple(str(i.get("strategy_id")) for i in json.loads(r["identities"])),
                segment=r["segment"],
                first_date=date.fromisoformat(r["first_date"]),
                last_date=date.fromisoformat(r["last_date"]),
                code_version=r["code_version"],
                cost_version=r["cost_version"],
                dataset_fingerprint=r["dataset_fingerprint"],
                note=r["note"],
                net_total_return=_num(m, "net", "total_return")
                if "net" in m
                else _num(m, "net_return"),
                gross_total_return=_num(m, "gross", "total_return"),
                net_sharpe=_num(m, "net", "sharpe"),
                net_max_drawdown=_num(m, "net", "max_drawdown"),
                trades=None if trades is None else int(trades),
                costs_paid=_num(m, "costs_paid"),
            )
        )
    return ResearchTrials(
        available=reader.exists,
        path=str(reader.path),
        total=reader.count(),
        items=tuple(items),
        holdout_claims=tuple(
            HoldoutClaimView(
                evaluation_set=c["evaluation_set"],
                claimed_at=datetime.fromisoformat(c["claimed_at"]),
                code_version=c["code_version"],
            )
            for c in reader.holdout_claims()
        ),
    )
