"""M11 views of the paper records: overview, job runs, signals, performance, config.

Read-only, like ``p2_view``. Two rules the numbers here keep:

- **No ratio from a small sample.** Below ``MIN_SAMPLE`` closed trades a
  strategy's win rate, expectancy, profit factor and averages are withheld
  (``None``); counts and P&L are still shown (CLAUDE.md §7.4).
- **Paper is compared only with like.** The replay check is the exact
  comparison. A backtest trial is shown as context only, and only when it ran
  on the same strategy versions as paper; otherwise the page says why not.

Closed trades are rebuilt from the fills: one position per symbol at a time
(the allocator refuses a symbol already held), so a trade runs from the first
BUY while flat to the SELL that brings the shares back to zero. A split in
between rescales the shares, not the money.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from growalgo.controlcenter.p2_view import EVENING_DONE, lockout_state, order_views, source
from growalgo.controlcenter.schemas import (
    JOB_MEMORY_BUDGET_MB,
    AlertView,
    BacktestContextView,
    ClosedTradeView,
    ConfigFileView,
    CurvePointView,
    DeclinedView,
    JobRuns,
    JobRunView,
    JobStatusName,
    PaperOverview,
    PaperPerformance,
    PaperSignals,
    SignalDayView,
    StrategyPerformanceView,
)
from growalgo.storage.trading_reader import TradingReader, TrialReader

MIN_SAMPLE = 30
SIGNAL_DAYS = 30
JOB_STALE = timedelta(minutes=15)  # a paper job takes seconds; longer than this, it died
MORNING_DONE = "morning.done"  # paper.morning.DONE (a test keeps these in step)
MORNING_BLOCKED = "morning.blocked"
MATCHED = "matched"  # paper.evening.MATCHED
EPS = 1e-6


# --- job runs --------------------------------------------------------------------


def job_view(r: Any, now: datetime) -> JobRunView:
    started = datetime.fromisoformat(r["started_at"])
    ended = datetime.fromisoformat(r["ended_at"]) if r["ended_at"] else None
    raw = r["exit_status"] or ""
    status: JobStatusName
    if ended is None:
        status = "DID_NOT_FINISH" if now - started > JOB_STALE else "RUNNING"
    elif raw == "OK":
        status = "OK"
    elif raw == "BLOCKED":
        status = "BLOCKED"
    else:
        status = "FAILED"
    peak = r["peak_rss_mb"]
    return JobRunView(
        run_id=r["run_id"],
        job=r["job"],
        started_at=started,
        ended_at=ended,
        status=status,
        detail=raw or ("no END record" if status == "DID_NOT_FINISH" else "running"),
        duration_s=(ended - started).total_seconds() if ended else None,
        peak_rss_mb=peak,
        over_budget=peak is not None and peak > JOB_MEMORY_BUDGET_MB,
    )


def job_runs(reader: TradingReader, now: datetime) -> JobRuns:
    return JobRuns(source=source(reader), items=tuple(job_view(r, now) for r in reader.job_runs()))


# --- overview --------------------------------------------------------------------


def _alerts(  # noqa: PLR0913 - every input is a reason to warn
    reader: TradingReader,
    *,
    lockout: str,
    lock_detail: str,
    jobs: list[JobRunView],
    p1_latest: date | None,
    expected: date | None,
) -> list[AlertView]:
    out: list[AlertView] = []
    if lockout in ("REDUCE_ONLY", "HALTED"):
        out.append(
            AlertView(
                level="ERROR" if lockout == "HALTED" else "WARN",
                code="LOCKOUT",
                message=f"{lockout}: {lock_detail}",
            )
        )
    done = reader.last_session_with(MORNING_DONE)
    blocked = reader.last_session_with(MORNING_BLOCKED)
    if blocked is not None and (done is None or blocked[0] > done[0]):
        why = reader.step_details(blocked[0]).get(MORNING_BLOCKED, "")
        out.append(
            AlertView(
                level="ERROR",
                code="MORNING_BLOCKED",
                message=f"The morning of {blocked[0]} did not run: {why}",
            )
        )
    evening = reader.last_session_with(EVENING_DONE)
    if evening is not None:
        steps = reader.step_details(evening[0])
        for step in ("evening.reconcile", "evening.replay"):
            detail = steps.get(step, "")
            if not detail.startswith(MATCHED):
                out.append(
                    AlertView(
                        level="ERROR",
                        code="RECONCILIATION_DIFFERENCE",
                        message=f"{step} on {evening[0]}: {detail}"[:500],
                    )
                )
    for j in jobs:
        if j.status in ("FAILED", "DID_NOT_FINISH"):
            out.append(
                AlertView(
                    level="ERROR",
                    code=f"JOB_{j.status}",
                    message=f"The {j.job} job started {j.started_at:%Y-%m-%d %H:%M} UTC:"
                    f" {j.detail}",
                )
            )
        if j.over_budget:
            out.append(
                AlertView(
                    level="WARN",
                    code="JOB_MEMORY",
                    message=f"The {j.job} job peaked at {j.peak_rss_mb:,.0f} MB"
                    f" (budget {JOB_MEMORY_BUDGET_MB:,.0f} MB)",
                )
            )
    if expected is not None and (p1_latest is None or p1_latest < expected):
        out.append(
            AlertView(
                level="WARN",
                code="WAITING_FOR_DATA",
                message=f"No bhavcopy stored for {expected} yet: drop it into data/inbox",
            )
        )
    if p1_latest is not None and evening is not None and p1_latest > evening[0]:
        out.append(
            AlertView(
                level="INFO",
                code="EVENING_PENDING",
                message=f"Data for {p1_latest} is stored; the next evening run processes it",
            )
        )
    return out


def paper_overview(
    reader: TradingReader,
    *,
    now: datetime,
    p1_latest: date | None,
    expected: date | None,
) -> PaperOverview:
    """``expected``: the latest session whose bhavcopy should exist by now (P1's calendar)."""
    account = reader.account()
    snaps = reader.snapshots()
    capital = account[0] if account else None
    last = snaps[-1] if snaps else None
    lockout, exits, lock_detail = lockout_state(reader)
    latest_by_job: dict[str, JobRunView] = {}
    for r in reader.job_runs(20):
        latest_by_job.setdefault(r["job"], job_view(r, now))
    jobs = [latest_by_job[j] for j in ("evening", "morning") if j in latest_by_job]
    peak = max((s["equity"] for s in snaps), default=None)
    evening = reader.last_session_with(EVENING_DONE)
    morning = reader.last_session_with(MORNING_DONE)
    equity = last["equity"] if last is not None else None
    return PaperOverview(
        source=source(reader),
        capital_inr=capital,
        as_of=date.fromisoformat(last["session"]) if last is not None else None,
        equity=equity,
        cash=last["cash"] if last is not None else None,
        net_return=equity / capital - 1 if equity is not None and capital else None,
        gross_return=(equity + last["costs_cum"]) / capital - 1
        if equity is not None and last is not None and capital
        else None,
        day_change=equity - snaps[-2]["equity"] if equity is not None and len(snaps) > 1 else None,
        drawdown=1 - equity / peak if equity is not None and peak else None,
        open_positions=len(json.loads(last["positions"])) if last is not None else 0,
        lockout=lockout,
        exits_allowed=exits,
        last_evening=evening[0] if evening else None,
        last_evening_at=evening[1] if evening else None,
        last_morning=morning[0] if morning else None,
        last_morning_at=morning[1] if morning else None,
        p1_latest=p1_latest,
        jobs=tuple(jobs),
        alerts=tuple(
            _alerts(
                reader,
                lockout=lockout,
                lock_detail=lock_detail,
                jobs=jobs,
                p1_latest=p1_latest,
                expected=expected,
            )
            if reader.available
            else []
        ),
    )


# --- signals ---------------------------------------------------------------------


def paper_signals(reader: TradingReader) -> PaperSignals:
    sessions = reader.signal_sessions(SIGNAL_DAYS)
    proposals = order_views(reader, reader.intents_signalled(sessions))
    declined: dict[date, list[Any]] = defaultdict(list)
    for r in reader.declined(sessions):
        declined[date.fromisoformat(r["signal_session"])].append(r)
    days = []
    for d in sessions:
        mine = tuple(p for p in proposals if p.signal_date == d)
        dec = declined.get(d, [])
        for_session = (
            mine[0].session if mine else date.fromisoformat(dec[0]["for_session"]) if dec else None
        )
        days.append(
            SignalDayView(
                signal_session=d,
                for_session=for_session,
                proposals=mine,
                declined=tuple(
                    DeclinedView(
                        strategy_id=r["strategy_id"],
                        symbol=r["symbol"],
                        decision=r["decision"],
                        detail=r["detail"],
                    )
                    for r in dec
                ),
            )
        )
    return PaperSignals(source=source(reader), days=tuple(days))


# --- performance -----------------------------------------------------------------


@dataclass
class _Open:
    strategy_id: str
    entry: date
    shares: float = 0.0
    outlay: float = 0.0  # money paid for the shares, costs included
    proceeds: float = 0.0  # money received, after costs
    costs: float = 0.0


def closed_trades(fills: list[Any], rescales: list[Any]) -> list[ClosedTradeView]:
    """Round trips from fills (oldest first) and split rescales; see the module notes."""
    events: list[tuple[date, int, Any]] = [
        (date.fromisoformat(r["session"]), 0, r)
        for r in rescales  # rescale before fills
    ]
    events += [(date.fromisoformat(f["session"]), 1, f) for f in fills]
    events.sort(key=lambda e: (e[0], e[1]))
    open_: dict[str, _Open] = {}
    out: list[ClosedTradeView] = []
    for day, kind, r in events:
        sym = r["symbol"]
        if kind == 0:
            if sym in open_:
                open_[sym].shares *= r["ratio"]
            continue
        value = r["quantity"] * r["price"]
        if r["side"] == "BUY":
            pos = open_.setdefault(sym, _Open(r["strategy_id"], day))
            pos.shares += r["quantity"]
            pos.outlay += value + r["costs"]
        else:
            held = open_.get(sym)
            if held is None:
                continue  # a sell with no recorded buy: reconciliation's business, not a trade
            pos = held
            pos.shares -= r["quantity"]
            pos.proceeds += value - r["costs"]
        pos.costs += r["costs"]
        if pos.shares < 1 - EPS:  # flat (a fraction left by a split is not sellable)
            net = pos.proceeds - pos.outlay
            out.append(
                ClosedTradeView(
                    strategy_id=pos.strategy_id,
                    symbol=sym,
                    entry_session=pos.entry,
                    exit_session=day,
                    net_pnl=net,
                    costs=pos.costs,
                    gross_pnl=net + pos.costs,
                )
            )
            del open_[sym]
    return out


def strategy_stats(
    sid: str, trades: list[ClosedTradeView], total: tuple[float, float]
) -> StrategyPerformanceView:
    n = len(trades)
    small = n < MIN_SAMPLE
    wins = [t.net_pnl for t in trades if t.net_pnl > 0]
    losses = [t.net_pnl for t in trades if t.net_pnl <= 0]

    def ratio(v: float | None) -> float | None:
        return None if small else v

    return StrategyPerformanceView(
        strategy_id=sid,
        closed_trades=n,
        insufficient_sample=small,
        win_rate=ratio(len(wins) / n if n else None),
        expectancy=ratio(sum(t.net_pnl for t in trades) / n if n else None),
        profit_factor=ratio(sum(wins) / -sum(losses) if losses and sum(losses) < 0 else None),
        avg_win=ratio(sum(wins) / len(wins) if wins else None),
        avg_loss=ratio(sum(losses) / len(losses) if losses else None),
        realized_net=sum(t.net_pnl for t in trades),
        realized_costs=sum(t.costs for t in trades),
        total_net=total[0],
        total_costs=total[1],
    )


def _versions(reader: TradingReader) -> set[tuple[str, str]]:
    rows = reader.rows("SELECT DISTINCT strategy_id, strategy_version FROM order_intents")
    return {(r[0], r[1]) for r in rows}


def _backtest(
    trials: TrialReader, versions: set[tuple[str, str]]
) -> tuple[BacktestContextView | None, str]:
    if not versions:
        return None, "No paper order yet, so no strategy versions to compare"
    for r in trials.trials():
        ids = {
            (str(i.get("strategy_id")), str(i.get("version"))) for i in json.loads(r["identities"])
        }
        if ids != versions:
            continue
        m = json.loads(r["metrics"])
        net = m.get("net") if isinstance(m.get("net"), dict) else {}

        def num(d: dict[str, Any], k: str) -> float | None:
            v = d.get(k)
            return float(v) if isinstance(v, int | float) else None

        trades = (
            m.get("trades_net", {}).get("count")
            if isinstance(m.get("trades_net"), dict)
            else m.get("trades")
        )
        return (
            BacktestContextView(
                trial_id=r["trial_id"],
                segment=r["segment"],
                first_date=date.fromisoformat(r["first_date"]),
                last_date=date.fromisoformat(r["last_date"]),
                net_total_return=num(net, "total_return") if net else num(m, "net_return"),
                net_sharpe=num(net, "sharpe"),
                net_max_drawdown=num(net, "max_drawdown"),
                trades=int(trades) if isinstance(trades, int | float) else None,
            ),
            "BACKTEST context only: a different period, so not a verdict on paper",
        )
    names = ", ".join(f"{s} {v}" for s, v in sorted(versions))
    return None, f"No backtest trial on the same strategy versions as paper ({names})"


def paper_performance(reader: TradingReader, trials: TrialReader) -> PaperPerformance:
    snaps = reader.snapshots()
    curve, peak = [], 0.0
    for s in snaps:
        peak = max(peak, s["equity"])
        curve.append(
            CurvePointView(
                session=date.fromisoformat(s["session"]),
                equity=s["equity"],
                drawdown=1 - s["equity"] / peak if peak else 0.0,
                costs_cum=s["costs_cum"],
            )
        )
    trades = closed_trades(reader.fills_with_intents(), reader.rescales())
    totals: dict[str, tuple[float, float]] = {}
    if snaps:
        for sid, (net, costs) in json.loads(snaps[-1]["strategy_pnl"]).items():
            totals[sid] = (net, costs)
    by_sid: dict[str, list[ClosedTradeView]] = defaultdict(list)
    for t in trades:
        by_sid[t.strategy_id].append(t)
    sids = sorted(set(totals) | set(by_sid))
    evening = reader.last_session_with(EVENING_DONE)
    replay = reader.step_details(evening[0]).get("evening.replay", "") if evening else ""
    backtest, note = _backtest(trials, _versions(reader)) if reader.available else (None, "")
    return PaperPerformance(
        source=source(reader),
        min_sample=MIN_SAMPLE,
        curve=tuple(curve),
        strategies=tuple(strategy_stats(s, by_sid[s], totals.get(s, (0.0, 0.0))) for s in sids),
        trades=tuple(reversed(trades)),
        replay_matched=replay.startswith(MATCHED) if replay else None,
        replay_detail=replay or "No evening has run yet",
        backtest=backtest,
        backtest_note=note,
    )


# --- settings ----------------------------------------------------------------------


def config_files(config_dir: Path) -> tuple[ConfigFileView, ...]:
    """Every JSON file under ``config/``, with its SHA-256, as stored. Read-only."""
    if not config_dir.is_dir():
        return ()
    out = []
    for p in sorted(config_dir.rglob("*.json")):
        raw = p.read_bytes()
        try:
            content = json.loads(raw)
        except ValueError:
            content = {"_unreadable": "not valid JSON"}
        if not isinstance(content, dict):
            content = {"_value": content}
        out.append(
            ConfigFileView(
                path=str(p.relative_to(config_dir.parent)),
                sha256=hashlib.sha256(raw).hexdigest(),
                content=content,
            )
        )
    return tuple(out)
