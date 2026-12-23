"""M4/D5: P3 shows P1's real state from market.db (read-only)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bhav_fixtures import TRADE_DAY, bhav, good_rows, name_for
from growalgo.config.settings import Settings
from growalgo.controlcenter.app import P3Config, create_app
from growalgo.controlcenter.security import TOKEN_HEADER
from growalgo.domain.calendar import NseCalendar
from growalgo.domain.modes import TradingMode
from growalgo.marketdata.inbox import InboxPaths, InboxProcessor
from growalgo.marketdata.service import P1Service
from growalgo.storage.market_db import MarketDB

BASE = "http://127.0.0.1:8000"
API = "/api/v1"


class World:
    def __init__(self, tmp: Path) -> None:
        self.data = tmp / "data"
        self.config = P3Config(
            settings=Settings(_env_file=None, data_dir=self.data),  # type: ignore[call-arg]
            db_path=self.data / "control.db",
            dist_dir=tmp / "no-dist",
        )
        self.paths = InboxPaths.under(self.data)
        self.paths.ensure()
        self.db = MarketDB(self.data / "market.db", TradingMode.RESEARCH)
        cal = NseCalendar.bundled()
        self.p1 = P1Service(
            db=self.db,
            processor=InboxProcessor(self.db, self.paths, cal),
            calendar=cal,
            control_db=self.data / "control.db",
            pid=os.getpid(),
        )

    def drop(self) -> None:
        p = self.paths.inbox / name_for(TRADE_DAY)
        p.write_bytes(bhav(good_rows()))
        os.utime(p, (1_000_000_000, 1_000_000_000))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.config), base_url=BASE) as c:
        yield c


def wait_for(pred, timeout: float = 5.0) -> bool:  # type: ignore[no-untyped-def]
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


def services(client: TestClient) -> dict[str, dict]:  # type: ignore[type-arg]
    return {s["descriptor"]["service_id"]: s for s in client.get(f"{API}/services").json()["data"]}


def test_running_p1_shows_running_services_and_component(world: World, client: TestClient) -> None:
    world.p1.start()
    s = services(client)
    assert s["market-scanner"]["status"] == "RUNNING"
    assert s["data-validator"]["status"] == "RUNNING"
    assert s["risk-manager"]["status"] == "DISCONNECTED"  # P2 not built
    comps = {
        c["component"]: c for c in client.get(f"{API}/system/status").json()["data"]["components"]
    }
    assert comps["P1_MARKET_DATA"]["state"] == "RUNNING"
    procs = {
        p["process"]: p for p in client.get(f"{API}/health/metrics").json()["data"]["processes"]
    }
    assert procs["P1_MARKET_DATA"]["running"] is True
    assert procs["P1_MARKET_DATA"]["pid"] == os.getpid()


def test_stale_or_stopped_heartbeat_is_never_shown_as_running(
    world: World, client: TestClient
) -> None:
    old = datetime.now(UTC) - timedelta(minutes=5)
    world.db.heartbeat("market-scanner", "RUNNING", "x", 1, old)
    world.db.heartbeat("data-validator", "STOPPED", "x", 1, datetime.now(UTC))
    s = services(client)
    assert s["market-scanner"]["status"] == "DISCONNECTED"
    assert "may have crashed" in s["market-scanner"]["status_detail"]
    assert s["data-validator"]["status"] == "DISCONNECTED"


def test_p1_events_reach_the_event_api_and_trace(world: World, client: TestClient) -> None:
    world.p1.start()
    world.drop()
    world.p1.tick()

    def bar_closed() -> list[dict]:  # type: ignore[type-arg]
        items = client.get(f"{API}/events", params={"type": "BAR_CLOSED"}).json()["data"]["items"]
        return [i["event"] for i in items]

    assert wait_for(lambda: len(bar_closed()) == 1)
    trace_id = bar_closed()[0]["trace_id"]
    trace = client.get(f"{API}/traces/{trace_id}").json()["data"]["events"]
    assert [e["type"] for e in trace] == ["DATA_FETCHED", "BAR_CLOSED"]
    assert {e["source"] for e in trace} == {"market-scanner", "data-validator"}


def test_marketdata_status_endpoint(world: World, client: TestClient) -> None:
    empty = client.get(f"{API}/marketdata/status").json()
    assert empty["data"]["available"] is True  # market.db exists (World created it)
    assert empty["data"]["latest_trade_date"] is None
    assert empty["data"]["stale"] is True
    assert empty["meta"]["stale"] is True
    world.drop()
    world.p1.tick()
    d = client.get(f"{API}/marketdata/status").json()["data"]
    assert d["latest_trade_date"] == TRADE_DAY.isoformat()
    assert d["bar_count"] == 120
    assert d["recent_files"][0]["status"] == "ACCEPTED"
    assert d["calendar_verified"] is False
    assert "NSE terms" in d["source"]


def test_pause_round_trip_clears_pending(world: World, client: TestClient) -> None:
    world.p1.start()
    token = client.get(f"{API}/session").json()["token"]
    r = client.post(
        f"{API}/services/market-scanner/pause",
        json={"reason": "round trip"},
        headers={TOKEN_HEADER: token},
    )
    assert r.status_code == 202
    assert services(client)["market-scanner"]["pending_commands"] == ["PAUSE_SERVICE"]
    world.p1.tick()
    s = services(client)["market-scanner"]
    assert s["status"] == "PAUSED"
    assert s["pending_commands"] == []
