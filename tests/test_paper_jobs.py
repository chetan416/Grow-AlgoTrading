"""The paper jobs as launchd runs them (M10 step 6).

Two kinds of test:

- the jobs on the synthetic stub panel (same scenario as ``test_paper_evening``),
  through ``Jobs`` with an in-memory ``PanelSource``: start, catch-up, waiting
  for data, a stalled morning, the lock, restarts;
- the real wiring: ``HistoryPanels`` over a real ``market.db`` and Parquet
  history with the real TF-1/VB-1 configs, and the ``quantpilot-paper`` CLI.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import plistlib
import shutil
from datetime import date, datetime, time
from pathlib import Path

import pytest

from bhav_fixtures import CAL, bhav, good_rows, name_for, row
from growalgo.backtest.costs import CostSchedule, order_costs
from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.paper import launchd
from growalgo.paper.__main__ import HistoryPanels, main
from growalgo.paper.config import PaperSetup, load_paper_setup
from growalgo.paper.evening import DONE as EVENING_DONE
from growalgo.paper.jobs import JobBusyError, Jobs, PaperNotStartedError, PaperPaths
from growalgo.paper.morning import BLOCKED
from growalgo.paper.run import OutOfOrderError
from growalgo.portfolio.allocation import AllocationPolicy, StrategyBudget
from growalgo.risk.limits import RiskLimits, StrategyLimit, load_risk_config
from growalgo.storage.paper_ledger import AccountMismatchError, PaperLedger
from growalgo.storage.trading_db import TradingDB
from growalgo.strategies.base import EntryCandidate
from growalgo.strategies.market import MarketData
from growalgo.strategies.registry import build
from storage_env import Env
from test_engine import BUY_AT, EXIT_AT, Stub, StubConfig, flat, stub_policy
from test_paper_evening import CAPITAL, ROOT, PanelDays, S, at, day
from test_surveillance import line, surv_csv

IST_9_05 = time(9, 5)


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture(scope="module")
def limits() -> RiskLimits:
    config, _ = load_risk_config(ROOT / "config" / "risk_limits.json")
    paper = config.for_mode(TradingMode.PAPER)
    extra = {"stub": StrategyLimit(enabled=True, max_positions=10, max_exposure=1.0)}
    return paper.model_copy(update={"strategies": {**paper.strategies, **extra}})


class Panels:
    """The synthetic panel, with P1's latest session set by the test."""

    def __init__(self, md: MarketData, latest: int) -> None:
        self.md, self.latest, self.loads = md, latest, 0

    def load(self, start: date, end: date) -> MarketData:
        self.loads += 1
        rows = [
            t for t in range(min(self.latest, len(self.md.dates) - 1) + 1) if day(self.md, t) <= end
        ]
        return self.md.truncate(rows[-1])

    def p1_latest(self) -> date | None:
        return day(self.md, self.latest)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def stub_setup(schedule: CostSchedule, limits: RiskLimits, capital: float = CAPITAL) -> PaperSetup:
    real = load_paper_setup(ROOT)
    file = real.file.model_copy(update={"capital_inr": capital})
    return dataclasses.replace(real, file=file, policy=stub_policy(), limits=limits, costs=schedule)


def stub_jobs(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits, latest: int
) -> tuple[Jobs, Panels, Clock]:
    md = flat()
    panels = Panels(md, latest)
    clock = Clock(at(day(md, 0), 20, 0))
    jobs = Jobs(
        stub_setup(schedule, limits),
        PaperPaths(tmp_path / "data"),
        PanelDays(md),
        panels,
        lambda m: [Stub(StubConfig(version="1.0.0"), m)],
        clock,
    )
    return jobs, panels, clock


def ledger(jobs: Jobs) -> PaperLedger:
    return PaperLedger(TradingDB(jobs.paths.trading_db, TradingMode.PAPER))


@pytest.mark.asyncio
async def test_nothing_runs_before_the_owner_starts_it(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    jobs, panels, _ = stub_jobs(tmp_path, schedule, limits, latest=3)
    with pytest.raises(PaperNotStartedError):
        await jobs.evening()
    with pytest.raises(PaperNotStartedError):
        await jobs.morning()
    assert panels.loads == 0
    jobs.start(day(panels.md, 0))
    jobs.start(day(panels.md, 0))  # the same account again: accepted
    other = dataclasses.replace(jobs, setup=stub_setup(schedule, limits, capital=2 * CAPITAL))
    with pytest.raises(AccountMismatchError):
        await other.evening()  # a new capital needs a new file
    with pytest.raises(ValueError, match="not an NSE trading day"):
        jobs.start(date(1999, 1, 1))


@pytest.mark.asyncio
async def test_evening_catches_up_then_waits_for_data(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    jobs, panels, clock = stub_jobs(tmp_path, schedule, limits, latest=BUY_AT)
    md = panels.md
    jobs.start(day(md, 0))
    ev = await jobs.evening()  # rows 0..BUY_AT in one run, in order
    assert [r.session for r in ev.reports] == [day(md, t) for t in range(BUY_AT + 1)]
    assert all(r.clean for r in ev.reports)
    assert ev.waiting_for == day(md, BUY_AT + 1)
    again = await jobs.evening()  # the 22:00 slot, no new file: nothing to do
    assert again.reports == [] and again.waiting_for == day(md, BUY_AT + 1)

    clock.now = at(day(md, BUY_AT + 1), 9, 5)
    rep = await jobs.morning()
    assert rep is not None and len(rep.approved) == 1 and rep.missed == []
    assert await jobs.morning() is not None  # a rerun: nothing decided twice
    panels.latest = BUY_AT + 1
    clock.now = at(day(md, BUY_AT + 1), 20, 0)
    [r] = (await jobs.evening()).reports
    assert r.fills == 1 and r.clean
    replay = jobs.replay()
    assert replay is not None and replay.matched


async def one_day(jobs: Jobs, panels: Panels, clock: Clock, t: int) -> None:
    """The morning of row ``t``, then its evening once its file is stored."""
    clock.now = at(day(panels.md, t), 9, 5)
    await jobs.morning()
    panels.latest = t
    clock.now = at(day(panels.md, t), 20, 0)
    await jobs.evening()


@pytest.mark.asyncio
async def test_a_stall_is_recorded_and_resumes(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    """The exit day's bhavcopy arrives a session late, with the next one (D6).
    The exit decided that evening finds its morning already gone: EXPIRED, then
    re-issued; the replay follows."""
    jobs, panels, clock = stub_jobs(tmp_path, schedule, limits, latest=0)
    md = panels.md
    jobs.start(day(md, 0))
    await jobs.evening()
    for t in range(1, EXIT_AT):
        await one_day(jobs, panels, clock, t)
    clock.now = at(day(md, EXIT_AT), 9, 5)
    await jobs.morning()  # the morning of EXIT_AT runs; its file does not come
    clock.now = at(day(md, EXIT_AT), 20, 0)
    assert (await jobs.evening()).waiting_for == day(md, EXIT_AT)
    clock.now = at(day(md, EXIT_AT + 1), 9, 5)
    loads = panels.loads
    with pytest.raises(OutOfOrderError):
        await jobs.morning()
    assert panels.loads == loads  # refused before loading a panel
    led = ledger(jobs)
    assert BLOCKED in led.steps_done(day(md, EXIT_AT + 1))
    panels.latest = EXIT_AT + 1  # both files arrive
    clock.now = at(day(md, EXIT_AT + 1), 20, 0)
    reports = (await jobs.evening()).reports
    assert [r.session for r in reports] == [day(md, EXIT_AT), day(md, EXIT_AT + 1)]
    assert all(r.clean for r in reports)
    sells = [(x.intent.session, led.status(x.intent.intent_id)) for x in led.intents()
             if x.intent.side.value == "SELL"]  # fmt: skip
    assert sells == [(day(md, EXIT_AT + 1), S.EXPIRED), (day(md, EXIT_AT + 2), S.PROPOSED)]
    await one_day(jobs, panels, clock, EXIT_AT + 2)
    assert led.status(led.intents(session=day(md, EXIT_AT + 2))[0].intent.intent_id) is S.FILLED
    replay = jobs.replay()
    assert replay is not None and replay.matched


@pytest.mark.asyncio
async def test_the_lock_keeps_jobs_apart_and_a_dead_job_releases_it(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    jobs, panels, _ = stub_jobs(tmp_path, schedule, limits, latest=2)
    jobs.start(day(panels.md, 0))
    held = jobs.lock()
    with pytest.raises(JobBusyError):
        await jobs.evening()
    with pytest.raises(JobBusyError):
        await jobs.morning()
    held.release()  # what the OS does when a job dies
    assert len((await jobs.evening()).reports) == 3


@pytest.mark.asyncio
async def test_a_job_killed_mid_evening_is_finished_by_the_next(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs, panels, _ = stub_jobs(tmp_path, schedule, limits, latest=BUY_AT)
    jobs.start(day(panels.md, 0))
    real = PaperLedger.mark_step

    def dies(self: PaperLedger, session: date, step: str, **kw: object) -> None:
        if session == day(panels.md, 2) and step == "evening.propose":
            raise RuntimeError("killed")
        real(self, session, step, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(PaperLedger, "mark_step", dies)
    with pytest.raises(RuntimeError, match="killed"):
        await jobs.evening()
    monkeypatch.setattr(PaperLedger, "mark_step", real)
    reports = (await jobs.evening()).reports
    assert [r.session for r in reports] == [day(panels.md, t) for t in (2, 3)]
    assert reports[0].ran[0] == "evening.propose" and all(r.clean for r in reports)


@pytest.mark.asyncio
async def test_mornings_with_nothing_to_do(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    jobs, panels, clock = stub_jobs(tmp_path, schedule, limits, latest=1)
    md = panels.md
    jobs.start(day(md, 1))
    clock.now = at(day(md, 1), 9, 5)
    assert await jobs.morning() is None  # paper starts with the evening of row 1
    clock.now = at(date(1999, 1, 2), 9, 5)
    assert await jobs.morning() is None  # not a trading day
    assert jobs.replay() is None  # no evening yet


# --- the real wiring -------------------------------------------------------------------


def owner_root(tmp_path: Path, capital: float | None) -> Path:
    """A copy of the repository's config with a test capital (not an approved amount)."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "config", root / "config")
    f = root / "config" / "paper.json"
    data = json.loads(f.read_text())
    data["capital_inr"] = capital
    f.write_text(json.dumps(data))
    return root


@pytest.mark.asyncio
async def test_real_stores_and_strategies(tmp_path: Path) -> None:
    """Two real bhavcopies through P1's ingestion and history export, the real
    TF-1/VB-1 configs: no signal (260 bars needed), but every step runs clean."""
    env = Env(tmp_path / "data")
    d1, d2 = date(2026, 12, 9), date(2026, 12, 10)
    env.ingest(d1)
    env.now = datetime(2026, 12, 10, 20, 0, tzinfo=launchd.IST)
    env.ingest(d2)
    env.exporter.sync()
    root = owner_root(tmp_path, 2_000_000.0)
    setup = load_paper_setup(root)
    panels = HistoryPanels(env.data)
    assert panels.p1_latest() == d2
    md = panels.load(date(2025, 6, 1), d1)
    assert md.dates[-1] == md.dates[md.date_index(str(d1))] and md.surveillance is not None
    clock = Clock(datetime(2026, 12, 9, 20, 0, tzinfo=launchd.IST))
    jobs = Jobs(
        setup, PaperPaths(env.data), CAL, panels, lambda m: [build(c, m) for c in setup.strategies],
        clock,
    )  # fmt: skip
    jobs.start(d1)
    ev = await jobs.evening()
    assert [r.session for r in ev.reports] == [d1, d2] and all(r.clean for r in ev.reports)
    assert ev.waiting_for == date(2026, 12, 11)
    assert EVENING_DONE in ledger(jobs).steps_done(d2)


def test_the_cli_refuses_and_reports(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    unset = owner_root(tmp_path / "a", None)
    caplog.set_level(logging.ERROR)
    assert main(["--root", str(unset), "--data-dir", str(data), "run", "evening"]) == 1
    assert "paper capital is not set" in caplog.text
    assert main(["--root", str(unset), "--data-dir", str(data), "status"]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED" in out and "not set" in out and "not started" in out
    assert not (data / "paper" / "trading.db").exists()  # status never creates it

    root = owner_root(tmp_path / "b", 2_000_000.0)
    caplog.clear()
    args = ["--root", str(root), "--data-dir", str(data)]
    assert main([*args, "start", "--session", "2026-12-09"]) == 1
    assert "2026 is not verified" in caplog.text  # the bundled calendar, fail closed
    assert main([*args, "replay"]) == 0


def test_launchd_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    schedule = load_paper_setup(ROOT).file.schedule_ist
    program = tmp_path / ".venv" / "bin" / "quantpilot-paper"
    monkeypatch.setattr(launchd, "local_is_ist", lambda year=2027: False)
    with pytest.raises(launchd.TimeZoneError):
        launchd.write_jobs(schedule, program=program, root=tmp_path, out=tmp_path / "jobs")
    monkeypatch.setattr(launchd, "local_is_ist", lambda year=2027: True)
    evening, morning = launchd.write_jobs(
        schedule, program=program, root=tmp_path, out=tmp_path / "jobs"
    )
    e = plistlib.loads(evening.read_bytes())
    m = plistlib.loads(morning.read_bytes())
    assert e["ProgramArguments"] == [str(program), "run", "evening"]
    assert [(x["Hour"], x["Minute"]) for x in e["StartCalendarInterval"]] == [
        (20, 0), (22, 0), (7, 30),
    ]  # fmt: skip
    assert m["StartCalendarInterval"] == [{"Hour": 9, "Minute": 2}]
    assert e["WorkingDirectory"] == str(tmp_path.resolve()) and not e["RunAtLoad"]


# --- acceptance 1: the hand-computed scenario through P1's interfaces --------------------


@pytest.mark.asyncio
async def test_hand_computed_round_trip_through_p1(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    """test_engine's known answer, but every bar arrives as a bhavcopy (and a
    surveillance list) through P1's inbox, history export and the real panel
    loader; the jobs run morning and evening each session as launchd would."""
    env = Env(tmp_path / "data")
    days = CAL.trading_days(date(2026, 12, 1), date(2026, 12, 11))
    assert len(days) == 9
    jobs = Jobs(
        stub_setup(schedule, limits),
        PaperPaths(env.data),
        CAL,
        HistoryPanels(env.data),
        lambda m: [Stub(StubConfig(version="1.0.0"), m)],
        Clock(at(days[0], 20, 0)),
    )
    clock = jobs.clock
    assert isinstance(clock, Clock)
    vol = 1_000_000

    def file_day(t: int) -> None:
        d = days[t]
        o = 110.0 if t == EXIT_AT + 1 else 100.0
        rows = [
            # a normal range: a bar with open = high = low = close reads as frozen (LOCKED)
            row("AAA", o, max(o, 101.0), 99.0, 100.0, 100.0, vol, d=d),
            row("BBB", 100.0, 101.0, 99.0, 100.0, 100.0, vol, d=d),
            *good_rows(120, d),
        ]
        env.now = at(d, 20, 0)
        for name, data in (
            (name_for(d), bhav(rows)),
            (f"REG1_IND{d:%d%m%y}.csv", surv_csv([line("AAA"), line("BBB"), line(f"DAY{t}")])),
        ):
            p = env.paths.inbox / name
            p.write_bytes(data)
            os.utime(p, (1_000_000_000, 1_000_000_000))
        results = env.proc.process_all()
        assert all(r.status == "ACCEPTED" for r in results), [(r.status, r.detail) for r in results]
        env.exporter.sync()

    jobs.start(days[0])
    for t in range(len(days)):
        if t > 0:
            clock.now = at(days[t], 9, 5)
            await jobs.morning()
        file_day(t)
        clock.now = at(days[t], 20, 0)
        [rep] = (await jobs.evening()).reports
        assert rep.clean, rep.replay.unexplained if rep.replay else rep.reconciliation

    led = ledger(jobs)
    (buy, _), (sell, _) = led.fills()
    assert (buy.session, buy.quantity, sell.session, sell.quantity) == (
        days[BUY_AT + 1], 999, days[EXIT_AT + 1], 999,
    )  # fmt: skip
    assert buy.price == pytest.approx(100.10) and sell.price == pytest.approx(110 * 0.999)
    assert buy.costs == pytest.approx(
        order_costs(schedule, Side.BUY, 999 * 100.10, buy.session).total
    )
    assert sell.costs == pytest.approx(
        order_costs(schedule, Side.SELL, 999 * 110 * 0.999, sell.session).total
    )
    last = led.snapshots()[-1]
    gross = 999 * (110 * 0.999 - 100.10)
    assert last.costs_cum == pytest.approx(buy.costs + sell.costs, abs=0.01)
    assert last.equity - CAPITAL == pytest.approx(gross - last.costs_cum, abs=0.01)  # net
    assert last.strategy_pnl["stub"][0] == pytest.approx(gross - last.costs_cum, abs=0.01)
    full = [S.PROPOSED, S.RISK_APPROVED, S.SUBMITTING, S.SUBMITTED, S.FILLED]
    assert [[s for s, _ in led.history(r.intent.intent_id)] for r in led.intents()] == [full, full]
    replay = jobs.replay()
    assert replay is not None and replay.matched and replay.compared["fills"] == 2


# --- M11: the records the Control Center reads -------------------------------------------


class TwoSignals(Stub):
    """Signals AAA and BBB at BUY_AT; with one slot, the allocator declines one."""

    def entries(self, t: int) -> list[EntryCandidate]:
        out = super().entries(t)
        return [*out, dataclasses.replace(out[0], symbol="BBB")] if out else []


def job_rows(jobs: Jobs) -> list[tuple[str, str, str | None]]:
    rows = ledger(jobs).db.read("SELECT job, kind, exit_status FROM job_run_events ORDER BY seq")
    return [(r[0], r[1], r[2]) for r in rows]


@pytest.mark.asyncio
async def test_declined_candidates_are_recorded_once(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    jobs, panels, _ = stub_jobs(tmp_path, schedule, limits, latest=BUY_AT)
    one_slot = AllocationPolicy(priority=("stub",), budgets={"stub": StrategyBudget(1, 1.0)})
    jobs = dataclasses.replace(
        jobs,
        setup=dataclasses.replace(jobs.setup, policy=one_slot),
        strategies=lambda m: [TwoSignals(StubConfig(version="1.0.0"), m)],
    )
    jobs.start(day(panels.md, 0))
    [*_, last] = (await jobs.evening()).reports
    assert last.proposed == 1 and last.clean  # the replay agrees: same allocator
    rows = ledger(jobs).db.read("SELECT * FROM declined_candidates")
    assert [(r["symbol"], r["decision"], r["for_session"]) for r in rows] == [
        ("BBB", "STRATEGY_MAX_POSITIONS", str(day(panels.md, BUY_AT + 1)))
    ]


@pytest.mark.asyncio
async def test_every_job_run_is_recorded_with_its_outcome(
    tmp_path: Path, schedule: CostSchedule, limits: RiskLimits
) -> None:
    jobs, panels, clock = stub_jobs(tmp_path, schedule, limits, latest=1)
    with pytest.raises(PaperNotStartedError):
        await jobs.evening()  # nothing recorded before the account exists
    jobs.start(day(panels.md, 0))
    await jobs.evening()
    clock.now = at(day(panels.md, 3), 9, 5)
    with pytest.raises(OutOfOrderError):
        await jobs.morning()  # the evening of row 2 has not run
    clock.now = at(day(panels.md, 2), 9, 5)
    await jobs.morning()
    assert job_rows(jobs) == [
        ("evening", "START", None), ("evening", "END", "OK"),
        ("morning", "START", None), ("morning", "END", "BLOCKED"),
        ("morning", "START", None), ("morning", "END", "OK"),
    ]  # fmt: skip
    rss = ledger(jobs).db.read("SELECT peak_rss_mb FROM job_run_events WHERE kind = 'END'")
    assert all(r[0] > 10 for r in rss)  # a real process measurement, in MB
