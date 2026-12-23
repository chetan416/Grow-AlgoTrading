"""The paper evening cycle and the replay check (M10 step 4). Synthetic data only.

The scenario drives paper trading session by session on a 12-row synthetic
panel, exactly as the jobs will: the morning of row ``t`` sees the panel up to
``t-1``; the evening of ``t`` sees it up to ``t``. Every evening runs the
replay check, which re-runs the M8 engine over the paper period.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from growalgo.backtest.costs import CostSchedule, order_costs
from growalgo.backtest.engine import BacktestConfig, run_backtest
from growalgo.backtest.fills import FillRules
from growalgo.backtest.risk_bridge import BacktestRisk
from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.execution.lifecycle import IntentStatus
from growalgo.execution.submit import order_request
from growalgo.paper.broker import PaperBroker
from growalgo.paper.evening import DONE, STEPS, EveningReport, run_evening, step_name
from growalgo.paper.morning import run_morning
from growalgo.paper.replay import replay
from growalgo.paper.run import (
    CalendarNotVerifiedError,
    DataMissingError,
    OutOfOrderError,
    PaperBooks,
    PaperRun,
)
from growalgo.risk.limits import RiskLimits, StrategyLimit, load_risk_config
from growalgo.risk.lockout import Cause, EventKind, RiskEvent
from growalgo.storage.paper_ledger import PaperLedger
from growalgo.storage.trading_db import TradingDB
from growalgo.strategies.market import MarketData
from strategy_fixtures import drop_bar, with_cells
from test_engine import BUY_AT, EXIT_AT, Stub, StubConfig, flat, stub_policy
from test_risk_gateway import IST

ROOT = Path(__file__).resolve().parent.parent
CAPITAL = 1_000_000.0  # test capital only; nothing here approves an amount
S = IntentStatus


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture(scope="module")
def limits() -> RiskLimits:
    """The approved PAPER limits, with the stub strategy enabled."""
    config, _ = load_risk_config(ROOT / "config" / "risk_limits.json")
    paper = config.for_mode(TradingMode.PAPER)
    extra = {"stub": StrategyLimit(enabled=True, max_positions=10, max_exposure=1.0)}
    return paper.model_copy(update={"strategies": {**paper.strategies, **extra}})


def day(md: MarketData, t: int) -> date:
    out: date = md.dates[t].astype("datetime64[D]").item()
    return out


class PanelDays:
    """The panel's dates are the trading days, plus the one after its end."""

    def __init__(self, md: MarketData, unverified: tuple[int, ...] = ()) -> None:
        self.days = [day(md, t) for t in range(len(md.dates))]
        self.days.append(self.days[-1] + timedelta(days=1))
        self.unverified = unverified

    def is_trading_day(self, d: date) -> bool:
        return d in self.days

    def is_verified(self, year: int) -> bool:
        return year not in self.unverified

    def next_trading_day(self, d: date) -> date:
        return next(x for x in self.days if x > d)

    def previous_trading_day(self, d: date) -> date:
        before = [x for x in self.days if x < d]
        return before[-1] if before else d - timedelta(days=1)


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


@dataclasses.dataclass
class Paper:
    run: PaperRun
    books: PaperBooks
    md: MarketData  # the whole synthetic panel; each cycle sees a prefix of it

    def strategies(self, md: MarketData) -> list[Stub]:
        return [Stub(StubConfig(version="1.0.0"), md)]

    control_db: Path | None = None  # none: the Control Center never ran

    async def morning(self, t: int, hh: int = 9, mm: int = 5) -> Any:
        d = day(self.md, t)
        return await run_morning(
            self.run,
            self.books,
            self.md.truncate(t - 1),
            d,
            clock=lambda: at(d, hh, mm),
            control_db=self.control_db or self.books.db.path.parent / "no-control.db",
            p1_latest=day(self.md, t - 1),
            delay_s=0,
        )

    async def evening(self, t: int) -> EveningReport:
        md, d = self.md.truncate(t), day(self.md, t)
        return await run_evening(self.run, self.books, md, self.strategies(md), d, now=at(d, 20, 0))

    async def drive(
        self, rows: range, *, skip: tuple[int, ...] = (), late: tuple[int, ...] = ()
    ) -> list[EveningReport]:
        out = []
        for t in rows:
            if t > rows.start and t not in skip:
                await (self.morning(t, 9, 20) if t in late else self.morning(t))
            out.append(await self.evening(t))
        return out


def make(tmp_path: Path, md: MarketData, schedule: CostSchedule, limits: RiskLimits) -> Paper:
    ledger = PaperLedger(TradingDB(tmp_path / "trading.db", TradingMode.PAPER))
    run = PaperRun(CAPITAL, day(md, 0), stub_policy(), limits, "risk-hash", schedule)
    return Paper(run, PaperBooks(ledger, PaperBroker(ledger), PanelDays(md)), md)


def engine(paper: Paper, md: MarketData) -> Any:
    """The plain M8 engine with the same risk limits (no paper facts fed in)."""
    risk = BacktestRisk(paper.run.limits, paper.run.risk_hash)
    config = BacktestConfig(CAPITAL, stub_policy(), risk=risk)
    return run_backtest(md, paper.strategies(md), paper.run.costs, config)


def statuses(paper: Paper) -> list[tuple[str, str, list[IntentStatus]]]:
    ledger = paper.books.ledger
    return [
        (
            str(r.intent.session),
            r.intent.side.value,
            [s for s, _ in ledger.history(r.intent.intent_id)],
        )
        for r in ledger.intents()
    ]


# --- the scenario, session by session -----------------------------------------------


@pytest.mark.asyncio
async def test_round_trip_matches_the_engine_every_evening(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = with_cells(flat(), open=((EXIT_AT + 1, 0), 110.0))
    paper = make(tmp_path, md, schedule, limits)
    reports = await paper.drive(range(len(md.dates)))
    assert all(r.clean for r in reports), [r.replay.unexplained for r in reports if r.replay]
    assert all(r.ran[-1] == DONE for r in reports)
    final = reports[-1].replay
    assert final is not None and final.compared["fills"] == 2 and final.compared["verdicts"] == 2
    # The hand-computed round trip of test_engine: 999 shares at 100.10, sold at 109.89.
    ledger = paper.books.ledger
    (buy, _), (sell, _) = ledger.fills()
    assert (buy.session, buy.quantity) == (day(md, BUY_AT + 1), 999)
    assert buy.price == pytest.approx(100.10)
    assert sell.session == day(md, EXIT_AT + 1) and sell.price == pytest.approx(110 * 0.999)
    c_buy = order_costs(schedule, Side.BUY, 999 * 100.10, buy.session).total
    assert buy.costs == pytest.approx(c_buy)
    # Every intent took the full path; nothing was left half-way.
    full = [S.PROPOSED, S.RISK_APPROVED, S.SUBMITTING, S.SUBMITTED, S.FILLED]
    assert statuses(paper) == [
        (str(day(md, BUY_AT + 1)), "BUY", full),
        (str(day(md, EXIT_AT + 1)), "SELL", full),
    ]
    # Snapshots equal the plain engine's closes; P&L reconciles: gross = net + costs.
    r = engine(paper, md)
    snaps = ledger.snapshots()
    assert [s.equity for s in snaps] == pytest.approx(list(r.equity), abs=0.01)
    [trade] = r.trades
    last = snaps[-1]
    assert last.equity - CAPITAL == pytest.approx(trade.net_pnl, abs=0.01)
    assert last.strategy_pnl["stub"][0] == pytest.approx(trade.gross_pnl - trade.costs, abs=0.01)
    assert last.costs_cum == pytest.approx(trade.costs, abs=0.01)
    # The paper broker agrees: cash and no holdings.
    funds = await paper.books.broker.get_funds()
    assert float(funds.available_cash) == pytest.approx(last.cash, abs=0.01)
    assert await paper.books.broker.get_holdings() == ()


@pytest.mark.asyncio
async def test_replay_detects_an_injected_difference(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = flat()
    paper = make(tmp_path, md, schedule, limits)
    await paper.drive(range(EXIT_AT + 3))
    t = EXIT_AT + 2
    mdt = md.truncate(t)
    nxt = paper.books.calendar.next_trading_day(day(md, t))
    ok = replay(
        paper.run,
        paper.books.ledger,
        mdt,
        paper.strategies(mdt),
        session=day(md, t),
        next_session=nxt,
    )
    assert ok.matched
    stressed = dataclasses.replace(
        paper.run, fill_rules=FillRules(cost_stress=1.5)
    )  # 15 bps, not 10
    bad = replay(
        stressed,
        paper.books.ledger,
        mdt,
        paper.strategies(mdt),
        session=day(md, t),
        next_session=nxt,
    )
    assert not bad.matched
    found = " | ".join(d.what for d in bad.unexplained)
    assert "BUY AAA: engine FILLED" in found and "equity" in found


@pytest.mark.asyncio
async def test_a_late_morning_is_missed_and_the_replay_follows(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = flat()
    paper = make(tmp_path, md, schedule, limits)
    reports = await paper.drive(range(len(md.dates)), late=(BUY_AT + 1,))
    assert all(r.clean for r in reports)
    [(_, side, history)] = statuses(paper)
    assert (side, history) == ("BUY", [S.PROPOSED, S.MISSED])
    assert paper.books.ledger.fills() == [] and paper.books.broker.calls.count("place_order") == 0
    assert paper.books.ledger.snapshots()[-1].equity == CAPITAL  # nothing bought, nothing paid


@pytest.mark.asyncio
async def test_no_morning_at_all_expires_the_intent(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = flat()
    paper = make(tmp_path, md, schedule, limits)
    reports = await paper.drive(range(BUY_AT + 3), skip=(BUY_AT + 1,))
    assert all(r.clean for r in reports) and reports[BUY_AT + 1].expired == 1
    [(_, _, history)] = statuses(paper)
    assert history == [S.PROPOSED, S.EXPIRED]


@pytest.mark.asyncio
async def test_an_exit_without_a_bar_is_reissued_with_a_new_approval(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = drop_bar(flat(), EXIT_AT + 1, 0)
    paper = make(tmp_path, md, schedule, limits)
    reports = await paper.drive(range(len(md.dates)))
    assert all(r.clean for r in reports)
    sells = [x for x in statuses(paper) if x[1] == "SELL"]
    assert [x[2][-1] for x in sells] == [S.NOT_FILLED, S.FILLED]
    assert sells[0][0] == str(day(md, EXIT_AT + 1)) and sells[1][0] == str(day(md, EXIT_AT + 2))
    ids = [r.intent.intent_id for r in paper.books.ledger.intents() if r.intent.side is Side.SELL]
    assert len(set(ids)) == 2  # a new intent (new signal date), so a new approval
    exit_reasons = {
        r.exit_reasons for r in paper.books.ledger.intents() if r.intent.side is Side.SELL
    }
    assert exit_reasons == {("TIME_STOP",)}  # carried from the first decision


@pytest.mark.asyncio
async def test_a_split_during_the_hold_is_recorded_and_replayed(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    f = np.ones((12, 2))
    f[:5, 0] = 0.2  # 1:5 split at row 5; AAA held from row 4
    md = flat(factor=f)
    paper = make(tmp_path, md, schedule, limits)
    reports = await paper.drive(range(len(md.dates)))
    assert all(r.clean for r in reports)
    [x] = paper.books.ledger.rescales()
    assert (x.symbol, x.session) == ("AAA", day(md, 5)) and x.ratio == pytest.approx(5.0)
    (buy, _), (sell, _) = paper.books.ledger.fills()
    # Raw 500 before the split (adjusted 100): 199 shares bought, 995 sold.
    assert (buy.quantity, buy.raw_open, sell.quantity) == (199, 500.0, 199 * 5)


@pytest.mark.asyncio
async def test_reruns_and_interrupted_runs_write_nothing_twice(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits, monkeypatch: pytest.MonkeyPatch
) -> None:
    md = flat()
    paper = make(tmp_path, md, schedule, limits)
    await paper.drive(range(BUY_AT + 1))
    await paper.morning(BUY_AT + 1)
    # The run dies after the fills are recorded, before the step is marked done.
    ledger = paper.books.ledger
    real = PaperLedger.mark_step

    def dies(self: PaperLedger, session: date, step: str, **kw: Any) -> None:
        if step == step_name("fills"):
            raise RuntimeError("killed")
        real(self, session, step, **kw)

    monkeypatch.setattr(PaperLedger, "mark_step", dies)
    with pytest.raises(RuntimeError, match="killed"):
        await paper.evening(BUY_AT + 1)
    monkeypatch.setattr(PaperLedger, "mark_step", real)
    assert len(ledger.fills()) == 1
    again = await paper.evening(BUY_AT + 1)
    assert again.ran[0] == step_name("fills") and again.clean
    assert len(ledger.fills()) == 1  # not settled twice
    assert len(ledger.snapshots()) == BUY_AT + 2
    assert (await paper.evening(BUY_AT + 1)).ran == []  # complete: nothing to do
    morning = {"morning.checks", "morning.done"}
    evening = {step_name(s) for s in STEPS} | {DONE}
    assert evening | morning == ledger.steps_done(day(md, BUY_AT + 1))


@pytest.mark.asyncio
async def test_reconciliation_against_the_broker_halts_the_next_session(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = flat()
    paper = make(tmp_path, md, schedule, limits)
    await paper.drive(range(BUY_AT + 1))
    # Someone places and fills an order on the paper broker outside the cycle.
    broker = paper.books.broker
    stray = dataclasses.replace(
        paper.books.ledger.intents()[0].intent, symbol="BBB", quantity=10, signal_date=day(md, 0)
    )
    await broker.place_order(order_request(stray))
    ref = stray.intent_id
    broker.settle(ref, session=day(md, BUY_AT), filled=10, price=100.0, costs=0.0)
    await paper.morning(BUY_AT + 1)
    rep = await paper.evening(BUY_AT + 1)
    assert not rep.clean and any("broker" in d for d in rep.reconciliation)
    active = {e.cause for e in paper.books.db.risk_events() if e.kind is EventKind.ENTER}
    assert Cause.RECONCILIATION in active
    # The halt is applied before the next session's decisions: exits included (D3).
    await paper.drive(range(BUY_AT + 2, EXIT_AT + 3))
    *decided, pending = [x for x in statuses(paper) if x[1] == "SELL"]
    assert len(decided) == 2 and all(x[2] == [S.PROPOSED, S.RISK_REJECTED] for x in decided)
    assert pending[2] == [S.PROPOSED]  # re-issued for the next morning, still halted


@pytest.mark.asyncio
async def test_cycles_refuse_what_they_cannot_run(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    md = flat()
    paper = make(tmp_path, md, schedule, limits)
    with pytest.raises(OutOfOrderError):
        await paper.evening(2)  # the evenings of rows 0 and 1 have not run
    await paper.evening(0)
    with pytest.raises(DataMissingError):
        await run_evening(
            paper.run, paper.books, md.truncate(0), paper.strategies(md.truncate(0)), day(md, 1),
            now=at(day(md, 1), 20, 0),
        )  # fmt: skip
    unverified = dataclasses.replace(paper.books, calendar=PanelDays(md, unverified=(2020,)))
    with pytest.raises(CalendarNotVerifiedError, match="2020"):
        await run_evening(
            paper.run, unverified, md.truncate(1), paper.strategies(md.truncate(1)), day(md, 1),
            now=at(day(md, 1), 20, 0),
        )  # fmt: skip


# --- the engine side of the bridge ----------------------------------------------------


def test_engine_rechecks_a_decided_exit_each_session(
    schedule: CostSchedule, limits: RiskLimits
) -> None:
    """A reconciliation halt blocks the exit at EXIT_AT; the exit stands and is
    approved the session after the owner's resume, without asking the strategy."""
    md = flat()
    halt_for = day(md, EXIT_AT + 1)
    events = (
        RiskEvent(EventKind.ENTER, at(halt_for, 9, 0), Cause.RECONCILIATION, session=halt_for),
        RiskEvent(
            EventKind.CLEAR, at(halt_for, 12, 0), Cause.RECONCILIATION,
            session=day(md, EXIT_AT + 2), actor="operator", detail="checked",
        ),
    )  # fmt: skip
    risk = BacktestRisk(limits, "h", external_events=events)
    stub = Stub(StubConfig(version="1.0.0"), md)
    r = run_backtest(md, [stub], schedule, BacktestConfig(CAPITAL, stub_policy(), risk=risk))
    sells = [
        (day(md, md.date_index(p.decided)), p.approved)
        for p in r.proposals
        if p.order.side is Side.SELL
    ]
    assert sells == [(day(md, EXIT_AT), False), (day(md, EXIT_AT + 1), True)]
    [trade] = r.trades
    assert trade.exit_date == md.dates[EXIT_AT + 2]
