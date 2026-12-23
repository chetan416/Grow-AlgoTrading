"""P3's read-only views of paper trading, risk and backtest trials (M10 frontend slice).

A real paper round trip (the step 4 scenario) is written to ``trading.db`` by
the paper jobs' code, then read back through the Control Center API.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.trials import RunContext
from growalgo.controlcenter.app import P3Config, create_app
from growalgo.controlcenter.p2_view import EVENING_DONE
from growalgo.controlcenter.schemas import IntentStatusName
from growalgo.domain.modes import TradingMode
from growalgo.execution.lifecycle import IntentStatus
from growalgo.paper.broker import PaperBroker
from growalgo.paper.evening import DONE
from growalgo.paper.run import PaperBooks, PaperRun
from growalgo.risk.limits import RiskLimits, StrategyLimit, load_risk_config
from growalgo.risk.lockout import Cause, EventKind, RiskEvent
from growalgo.storage.experiments import TrialRegistry
from growalgo.storage.paper_ledger import PaperLedger
from growalgo.storage.trading_db import TradingDB
from growalgo.strategies.base import StrategyIdentity
from strategy_fixtures import with_cells
from test_controlcenter import API, BASE, make_config
from test_engine import EXIT_AT, flat, stub_policy
from test_paper_evening import CAPITAL, PanelDays, Paper, day

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture(scope="module")
def limits() -> RiskLimits:
    """The approved PAPER limits, with the stub strategy enabled (as in step 4's tests)."""
    config, _ = load_risk_config(ROOT / "config" / "risk_limits.json")
    paper = config.for_mode(TradingMode.PAPER)
    extra = {"stub": StrategyLimit(enabled=True, max_positions=10, max_exposure=1.0)}
    return paper.model_copy(update={"strategies": {**paper.strategies, **extra}})


def paper_path(config: P3Config) -> Path:
    return config.db_path.parent / "paper" / "trading.db"


def client_for(config: P3Config) -> TestClient:
    return TestClient(create_app(config), base_url=BASE)


@pytest.fixture
def config(tmp_path: Path) -> P3Config:
    return make_config(tmp_path)


@pytest.fixture
def client(config: P3Config) -> Iterator[TestClient]:
    with client_for(config) as c:
        yield c


async def round_trip(config: P3Config, schedule: CostSchedule, limits: RiskLimits) -> Paper:
    md = with_cells(flat(), open=((EXIT_AT + 1, 0), 110.0))
    path = paper_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger = PaperLedger(TradingDB(path, TradingMode.PAPER))
    run = PaperRun(CAPITAL, day(md, 0), stub_policy(), limits, "risk-hash", schedule)
    paper = Paper(run, PaperBooks(ledger, PaperBroker(ledger), PanelDays(md)), md)
    reports = await paper.drive(range(len(md.dates)))
    assert all(r.clean for r in reports)
    return paper


def get(client: TestClient, path: str) -> dict[str, Any]:
    r = client.get(f"{API}{path}")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# --- nothing recorded yet ---------------------------------------------------------------


def test_says_plainly_when_paper_has_not_run(client: TestClient) -> None:
    p = get(client, "/paper/portfolio")["data"]
    assert p["simulated"] is True
    assert p["source"]["available"] is False
    assert "not run" in p["source"]["detail"]
    assert (p["latest"], p["positions"], p["history"], p["capital_inr"]) == (None, [], [], None)
    o = get(client, "/paper/intents")["data"]
    assert (o["source"]["available"], o["items"], o["total"]) == (False, [], 0)
    r = get(client, "/risk/status")["data"]
    assert (r["lockout"], r["exits_allowed"], r["decisions"]) == ("UNKNOWN", None, [])
    t = get(client, "/research/trials")["data"]
    assert (t["available"], t["items"], t["simulated"]) == (False, [], True)
    status = get(client, "/system/status")["data"]
    assert status["lockout"] == "UNKNOWN"
    p2 = next(c for c in status["components"] if c["component"] == "P2_TRADING_ENGINE")
    assert p2["state"] == "NOT_RUNNING" and "not run" in p2["detail"]
    # P3 must not create the file by looking at it.
    assert not paper_path(client.app.state.config).exists()  # type: ignore[attr-defined]


# --- after a real paper round trip ------------------------------------------------------


@pytest.mark.asyncio
async def test_round_trip_is_shown_as_recorded(
    config: P3Config, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = await round_trip(config, schedule, limits)
    ledger = paper.books.ledger
    snaps = ledger.snapshots()
    (buy, _), (sell, _) = ledger.fills()
    with client_for(config) as client:
        p = get(client, "/paper/portfolio")["data"]
        assert p["source"]["available"] is True
        assert p["capital_inr"] == CAPITAL and p["start"] == str(day(paper.md, 0))
        assert [h["equity"] for h in p["history"]] == pytest.approx([s.equity for s in snaps])
        last = snaps[-1]
        assert p["latest"]["session"] == str(last.session)
        assert p["net_return"] == pytest.approx(last.equity / CAPITAL - 1)
        assert p["gross_return"] == pytest.approx((last.equity + last.costs_cum) / CAPITAL - 1)
        assert p["positions"] == []  # sold by the end
        [stub] = p["strategies"]
        assert stub["gross_pnl"] == pytest.approx(stub["net_pnl"] + stub["costs"])
        assert stub["net_pnl"] == pytest.approx(last.equity - CAPITAL, abs=0.01)
        assert p["last_evening"] == str(last.session)
        assert any(s["step"] == EVENING_DONE for s in p["recent_steps"])

        o = get(client, "/paper/intents")["data"]
        assert o["total"] == 2 and o["counts"] == {"FILLED": 2}
        sell_view, buy_view = o["items"]  # newest first
        assert (buy_view["side"], buy_view["status"], buy_view["risk_verdict"]) == (
            "BUY",
            "FILLED",
            "APPROVED",
        )
        assert [h["status"] for h in buy_view["history"]] == [
            "PROPOSED",
            "RISK_APPROVED",
            "SUBMITTING",
            "SUBMITTED",
            "FILLED",
        ]
        [f] = buy_view["fills"]
        assert (f["quantity"], f["price"], f["costs"]) == (
            buy.quantity,
            pytest.approx(buy.price),
            pytest.approx(buy.costs),
        )
        assert sell_view["side"] == "SELL" and sell_view["fills"][0]["quantity"] == sell.quantity
        assert buy_view["failed_rules"] == []

        r = get(client, "/risk/status")["data"]
        assert (r["lockout"], r["exits_allowed"], r["causes"]) == ("UNLOCKED", True, [])
        assert r["approved"] == 2 and r["rejected"] == 0
        assert r["last_mark"] == pytest.approx(last.equity)
        assert r["peak_equity"] == pytest.approx(max(s.equity for s in snaps))
        assert {e["kind"] for e in r["events"]} >= {"MARK"}

        status = get(client, "/system/status")["data"]
        assert status["lockout"] == "UNLOCKED"
        p2 = next(c for c in status["components"] if c["component"] == "P2_TRADING_ENGINE")
        assert p2["state"] == "NOT_RUNNING" and str(last.session) in p2["detail"]
        assert p2["last_heartbeat"] is not None

        # Paper events reach the Control Center's stream, labelled simulated.
        deadline = time.monotonic() + 5
        trades: list[dict[str, Any]] = []
        while time.monotonic() < deadline and len(trades) < 2:
            items = get(client, "/events?type=TRADE_RECORDED")["data"]["items"]
            trades = [i["event"] for i in items]
            time.sleep(0.1)
        assert len(trades) == 2
        assert all(t["mode"] == "PAPER" and t["payload"]["simulated"] for t in trades)
        assert all("SIMULATED" in t["summary"] for t in trades)


@pytest.mark.asyncio
async def test_reconciliation_halt_is_shown_with_how_it_clears(
    config: P3Config, schedule: CostSchedule, limits: RiskLimits
) -> None:
    paper = await round_trip(config, schedule, limits)
    nxt = paper.books.calendar.next_trading_day(day(paper.md, len(paper.md.dates) - 1))
    paper.books.db.append_risk_events(
        [
            RiskEvent(
                EventKind.ENTER,
                datetime(2026, 12, 1, 14, 30, tzinfo=UTC),
                Cause.RECONCILIATION,
                session=nxt,
                detail="test: broker holds an order paper does not know",
            )
        ]
    )
    with client_for(config) as client:
        r = get(client, "/risk/status")["data"]
        assert (r["lockout"], r["exits_allowed"]) == ("HALTED", False)
        [cause] = r["causes"]
        assert cause["cause"] == "RECONCILIATION" and cause["session"] == str(nxt)
        assert "RESUME" in cause["clears"] and "reconciliation matches" in cause["clears"]
        assert r["events"][0]["kind"] == "ENTER"  # newest first
        assert get(client, "/system/status")["data"]["lockout"] == "HALTED"


def test_live_file_is_never_shown_as_paper(config: P3Config) -> None:
    path = paper_path(config)
    path.parent.mkdir(parents=True)
    TradingDB(path, TradingMode.LIVE).close()
    with client_for(config) as client:
        p = get(client, "/paper/portfolio")["data"]
        assert p["source"]["available"] is False
        assert "LIVE" in p["source"]["detail"]
        assert get(client, "/risk/status")["data"]["lockout"] == "UNKNOWN"


# --- backtest trials -----------------------------------------------------------------------


def test_trials_are_listed_newest_first(config: P3Config) -> None:
    config.db_path.parent.mkdir(parents=True, exist_ok=True)
    reg = TrialRegistry(config.db_path.parent / "experiments.db")
    ids = [StrategyIdentity("tf1", "1.0.0", "h1")]
    ctx = RunContext("fp-1", "costs-1", "abc123")
    summary = {
        "net": {"total_return": -0.02, "sharpe": -0.4, "max_drawdown": 0.08},
        "gross": {"total_return": 0.01},
        "trades_net": {"count": 7},
        "costs_paid": 1234.5,
    }
    reg.record(
        identities=ids,
        params={},
        segment="discovery",
        dates=("2025-01-01", "2025-06-30"),
        context=ctx,
        metrics=summary,
    )
    reg.record(
        identities=ids,
        params={},
        segment="discovery",
        dates=("2025-01-01", "2025-06-30"),
        context=ctx,
        metrics={"net_return": 0.0, "trades": 3},
        note="gate run",
    )
    reg.close()
    with client_for(config) as client:
        t = get(client, "/research/trials")["data"]
    assert t["available"] is True and t["total"] == 2
    gate, full = t["items"]
    assert (gate["note"], gate["trades"], gate["net_sharpe"]) == ("gate run", 3, None)
    assert full["strategies"] == ["tf1"] and full["trades"] == 7
    assert (full["net_total_return"], full["gross_total_return"]) == (-0.02, 0.01)
    assert (full["net_max_drawdown"], full["costs_paid"]) == (0.08, 1234.5)
    assert full["first_date"] == str(date(2025, 1, 1))


# --- contract stays in step with the engine ----------------------------------------------


def test_contract_names_match_the_engine() -> None:
    assert set(get_args(IntentStatusName)) == {s.value for s in IntentStatus}
    assert EVENING_DONE == DONE
