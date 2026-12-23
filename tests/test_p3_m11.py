"""P3's M11 views: overview, job runs, signals, performance, settings (read-only).

The paper records come from a real round trip by the paper code (the step 4
scenario, as in ``test_p3_paper``), read back through the API.
"""

from __future__ import annotations

import dataclasses
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.trials import RunContext
from growalgo.controlcenter import paper_views
from growalgo.controlcenter.app import P3Config
from growalgo.controlcenter.paper_views import closed_trades
from growalgo.paper import evening as paper_evening
from growalgo.paper import morning as paper_morning
from growalgo.risk.limits import RiskLimits
from growalgo.storage.experiments import TrialRegistry
from growalgo.strategies.base import StrategyIdentity
from test_engine import BUY_AT, EXIT_AT
from test_p3_paper import (
    ROOT,
    client_for,
    config,  # noqa: F401 - fixture
    get,
    limits,  # noqa: F401 - fixture
    round_trip,
    schedule,  # noqa: F401 - fixture
)
from test_paper_evening import CAPITAL, day


def test_constants_match_the_paper_code() -> None:
    assert paper_views.MORNING_DONE == paper_morning.DONE
    assert paper_views.MORNING_BLOCKED == paper_morning.BLOCKED
    assert paper_views.MATCHED == paper_evening.MATCHED


def test_nothing_yet(config: P3Config) -> None:  # noqa: F811
    with client_for(config) as client:
        o = get(client, "/paper/overview")["data"]
        assert (o["source"]["available"], o["equity"], o["alerts"], o["jobs"]) == (
            False, None, [], [],
        )  # fmt: skip
        assert o["simulated"] is True and o["lockout"] == "UNKNOWN"
        assert get(client, "/paper/signals")["data"]["days"] == []
        p = get(client, "/paper/performance")["data"]
        assert (p["curve"], p["strategies"], p["trades"], p["replay_matched"]) == ([], [], [], None)
        assert get(client, "/health/jobs")["data"]["items"] == []
    assert not (config.db_path.parent / "paper" / "trading.db").exists()


@pytest.mark.asyncio
async def test_a_round_trip_read_back(
    config: P3Config,  # noqa: F811
    schedule: CostSchedule,  # noqa: F811
    limits: RiskLimits,  # noqa: F811
) -> None:
    paper = await round_trip(config, schedule, limits)
    md = paper.md
    with client_for(config) as client:
        o = get(client, "/paper/overview")["data"]
        s = get(client, "/paper/signals")["data"]
        p = get(client, "/paper/performance")["data"]
    snaps = paper.books.ledger.snapshots()
    last = snaps[-1]
    assert o["as_of"] == str(last.session) and o["equity"] == pytest.approx(last.equity)
    assert o["net_return"] == pytest.approx(last.equity / CAPITAL - 1)
    assert o["day_change"] == pytest.approx(last.equity - snaps[-2].equity)
    assert (o["lockout"], o["open_positions"]) == ("UNLOCKED", 0)
    assert not [a for a in o["alerts"] if a["level"] == "ERROR"], o["alerts"]

    buy_day = next(d for d in s["days"] if d["signal_session"] == str(day(md, BUY_AT)))
    [proposal] = buy_day["proposals"]
    assert (proposal["symbol"], proposal["side"], proposal["risk_verdict"]) == (
        "AAA", "BUY", "APPROVED",
    )  # fmt: skip
    assert buy_day["for_session"] == str(day(md, BUY_AT + 1)) and buy_day["declined"] == []

    [trade] = p["trades"]
    assert (trade["entry_session"], trade["exit_session"]) == (
        str(day(md, BUY_AT + 1)), str(day(md, EXIT_AT + 1)),
    )  # fmt: skip
    [stub] = p["strategies"]
    assert trade["net_pnl"] == pytest.approx(stub["total_net"], abs=0.01)  # all closed
    assert trade["gross_pnl"] == pytest.approx(trade["net_pnl"] + trade["costs"])
    assert stub["insufficient_sample"] is True and stub["closed_trades"] == 1
    assert (stub["win_rate"], stub["expectancy"], stub["profit_factor"]) == (None, None, None)
    assert p["replay_matched"] is True
    assert len(p["curve"]) == len(snaps) and p["curve"][-1]["drawdown"] >= 0
    assert p["backtest"] is None and "stub 1.0.0" in p["backtest_note"]


@pytest.mark.asyncio
async def test_backtest_context_only_for_the_same_versions(
    config: P3Config,  # noqa: F811
    schedule: CostSchedule,  # noqa: F811
    limits: RiskLimits,  # noqa: F811
) -> None:
    await round_trip(config, schedule, limits)
    reg = TrialRegistry(config.db_path.parent / "experiments.db")
    ctx = RunContext("fp-1", "costs-1", "abc123")
    metrics = {
        "net": {"total_return": 0.04, "sharpe": 0.7, "max_drawdown": 0.05},
        "trades_net": {"count": 40},
    }
    for version in ("0.9.0", "1.0.0"):
        reg.record(
            identities=[StrategyIdentity("stub", version, "h")],
            params={},
            segment="discovery",
            dates=("2025-01-01", "2025-06-30"),
            context=ctx,
            metrics=metrics,
        )
    reg.close()
    with client_for(config) as client:
        p = get(client, "/paper/performance")["data"]
    b = p["backtest"]
    assert b is not None and b["simulated"] is True and b["trades"] == 40
    assert b["net_total_return"] == pytest.approx(0.04) and "not a verdict" in p["backtest_note"]


@pytest.mark.asyncio
async def test_job_runs_and_their_alerts(
    config: P3Config,  # noqa: F811
    schedule: CostSchedule,  # noqa: F811
    limits: RiskLimits,  # noqa: F811
) -> None:
    paper = await round_trip(config, schedule, limits)
    led = paper.books.ledger
    now = datetime.now(UTC)
    led.record_job("r1", "evening", "START", at=now - timedelta(hours=2))
    led.record_job("r1", "evening", "END", at=now - timedelta(hours=2), exit_status="OK",
                   peak_rss_mb=1300.0)  # fmt: skip
    led.record_job("r2", "morning", "START", at=now - timedelta(hours=1))  # died
    led.record_job("r3", "evening", "START", at=now - timedelta(seconds=5))  # running now
    with client_for(dataclasses.replace(config, clock=lambda: now)) as client:
        j = get(client, "/health/jobs")["data"]
        o = get(client, "/paper/overview")["data"]
    assert [(x["run_id"], x["status"]) for x in j["items"]] == [
        ("r3", "RUNNING"), ("r2", "DID_NOT_FINISH"), ("r1", "OK"),
    ]  # fmt: skip
    assert j["items"][2]["over_budget"] is True and j["budget_mb"] == 1024
    assert [(x["job"], x["status"]) for x in o["jobs"]] == [
        ("evening", "RUNNING"), ("morning", "DID_NOT_FINISH"),
    ]  # fmt: skip
    codes = {a["code"] for a in o["alerts"]}
    assert "JOB_DID_NOT_FINISH" in codes


def test_closed_trades_survive_a_split() -> None:
    def fill(session: str, side: str, qty: int, price: float, costs: float) -> dict[str, Any]:
        return {"session": session, "side": side, "quantity": qty, "price": price,
                "costs": costs, "symbol": "X", "strategy_id": "s"}  # fmt: skip

    fills = [fill("2027-01-04", "BUY", 100, 10.0, 1.0), fill("2027-01-08", "SELL", 500, 2.1, 1.0)]
    rescales = [{"symbol": "X", "session": "2027-01-06", "ratio": 5.0}]
    [t] = closed_trades(fills, rescales)
    assert t.net_pnl == pytest.approx(500 * 2.1 - 1.0 - (100 * 10.0 + 1.0))
    assert t.gross_pnl == pytest.approx(t.net_pnl + 2.0)
    assert closed_trades(fills[:1], rescales) == []  # still open


def test_settings_show_the_config_in_force(config: P3Config) -> None:  # noqa: F811
    cfg = dataclasses.replace(config, config_dir=ROOT / "config")
    with client_for(cfg) as client:
        s = get(client, "/settings")["data"]
    assert s["editable"] is False
    files = {f["path"]: f for f in s["config_files"]}
    risk = files["config/risk_limits.json"]
    assert (
        risk["sha256"]
        == hashlib.sha256((ROOT / "config/risk_limits.json").read_bytes()).hexdigest()
    )
    assert "config/paper.json" in files
    assert all(c["configured"] is None for c in s["credentials"])
