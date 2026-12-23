"""P3 Control Center: contract, guardrails, local web security, control.db, demo data."""

from __future__ import annotations

import io
import logging
import sqlite3
import stat
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from growalgo.config.settings import Settings
from growalgo.controlcenter.__main__ import configure_logging
from growalgo.controlcenter.app import CREDENTIAL_NAMES, P3Config, create_app
from growalgo.controlcenter.contract_export import build_api_contract_files
from growalgo.controlcenter.demo import demo_events, demo_trace_ids
from growalgo.controlcenter.schemas import HealthMetrics
from growalgo.controlcenter.security import TOKEN_HEADER
from growalgo.controlcenter.session import market_session
from growalgo.controlcenter.telemetry import CachedTelemetry
from growalgo.domain.modes import TradingMode
from growalgo.observability.events import EventCategory, EventType
from growalgo.observability.ids import new_id
from growalgo.observability.services import SERVICE_REGISTRY
from growalgo.security.secret_scan import scan_text
from growalgo.security.secrets import SecretName
from growalgo.storage.control_db import ControlDB, EventFilter

BASE = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000"
API = "/api/v1"
PAUSABLE = sorted(s.service_id for s in SERVICE_REGISTRY if s.pausable)
NOT_PAUSABLE = sorted(s.service_id for s in SERVICE_REGISTRY if not s.pausable)


def make_config(tmp_path: Path, dist: Path | None = None) -> P3Config:
    settings = Settings(
        data_dir=tmp_path / "data", compliance_record_path=tmp_path / "missing.json"
    )
    return P3Config(
        settings=settings,
        db_path=tmp_path / "data" / "control.db",
        dist_dir=dist or tmp_path / "no-dist",
        port=8000,
    )


@pytest.fixture
def config(tmp_path: Path) -> P3Config:
    return make_config(tmp_path)


@pytest.fixture
def client(config: P3Config) -> Iterator[TestClient]:
    with TestClient(create_app(config), base_url=BASE) as c:
        yield c


def auth(config: P3Config) -> dict[str, str]:
    return {TOKEN_HEADER: config.token}


def live_events(client: TestClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get(f"{API}/events").json()["data"]["items"]
    return items


# --- reads ---------------------------------------------------------------------------


class TestReads:
    def test_session_and_meta(self, client: TestClient, config: P3Config) -> None:
        body = client.get(f"{API}/session").json()
        assert body["token"] == config.token
        meta = client.get(f"{API}/health/metrics").json()["meta"]
        assert meta["is_mock"] is False
        assert meta["mode"] == "RESEARCH"

    def test_health(self, client: TestClient) -> None:
        data = client.get(f"{API}/health/metrics").json()["data"]
        names = {c["name"] for c in data["preflight"]}
        assert {"architecture", "python_version", "free_disk", "swap"} <= names
        procs = {p["process"]: p for p in data["processes"]}
        assert procs["P3_CONTROL_CENTER"]["running"] is True
        assert procs["P1_MARKET_DATA"]["running"] is None
        assert procs["P3_CONTROL_CENTER"]["rss_budget_bytes"] == 250 * 1024 * 1024

    def test_system_status(self, client: TestClient) -> None:
        data = client.get(f"{API}/system/status").json()["data"]
        assert data["live_activation_from_ui"] is False
        assert data["mode"] == "RESEARCH"
        assert data["lockout"] == "UNKNOWN"
        states = {c["component"]: c["state"] for c in data["components"]}
        assert states == {
            "P1_MARKET_DATA": "UNKNOWN",  # P1 has never run: no evidence either way
            "P2_TRADING_ENGINE": "NOT_RUNNING",
            "P3_CONTROL_CENTER": "RUNNING",
        }
        readiness = {c["name"]: c["ok"] for c in data["live_readiness"]}
        assert readiness["mode_configured_live"] is False
        assert readiness["confirmation_phrase"] is None
        assert readiness["compliance_record"] is False

    def test_settings_credentials_unknown_and_names_in_step(self, client: TestClient) -> None:
        data = client.get(f"{API}/settings").json()["data"]
        assert data["editable"] is False
        creds = data["credentials"]
        assert [c["name"] for c in creds] == list(CREDENTIAL_NAMES)
        assert all(c["configured"] is None for c in creds)
        assert set(CREDENTIAL_NAMES) == {n.value for n in SecretName}

    def test_services(self, client: TestClient) -> None:
        data = client.get(f"{API}/services").json()["data"]
        assert len(data) == len(SERVICE_REGISTRY) == 10
        by_id = {s["descriptor"]["service_id"]: s for s in data}
        assert by_id["research-assistant"]["status"] == "DISABLED"
        assert by_id["risk-manager"]["status"] == "DISCONNECTED"
        assert by_id["risk-manager"]["descriptor"]["pausable"] is False


# --- operator commands and guardrails ------------------------------------------------


class TestCommands:
    def test_requires_session_token(self, client: TestClient) -> None:
        r = client.post(
            f"{API}/commands/lockout", json={"command": "LOCKOUT_NEW_ENTRIES", "reason": "test"}
        )
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "SESSION_TOKEN_REQUIRED"
        r = client.post(
            f"{API}/commands/lockout",
            json={"command": "LOCKOUT_NEW_ENTRIES", "reason": "test"},
            headers={TOKEN_HEADER: "wrong"},
        )
        assert r.status_code == 403
        assert [e["event"]["type"] for e in live_events(client)] == ["SERVICE_STARTED"]

    def test_rejects_foreign_origin(self, client: TestClient, config: P3Config) -> None:
        r = client.post(
            f"{API}/commands/lockout",
            json={"command": "LOCKOUT_NEW_ENTRIES", "reason": "test"},
            headers={**auth(config), "Origin": "https://evil.example"},
        )
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"

    @pytest.mark.parametrize(
        ("route", "command"),
        [
            ("lockout", "LOCKOUT_NEW_ENTRIES"),
            ("cancel-pending", "CANCEL_PENDING_ENTRIES"),
            ("resume", "RESUME"),
            ("mode-paper", "SET_MODE_PAPER"),
        ],
    )
    def test_command_recorded_and_audited(
        self, client: TestClient, config: P3Config, route: str, command: str
    ) -> None:
        r = client.post(
            f"{API}/commands/{route}",
            json={"command": command, "reason": "operator test"},
            headers={**auth(config), "Origin": "http://127.0.0.1:8000"},
        )
        assert r.status_code == 202, r.text
        data = r.json()["data"]
        assert data["status"] == "RECORDED"
        assert "next paper morning run" in data["detail"]
        event = live_events(client)[-1]["event"]
        assert event["type"] == "OPERATOR_COMMAND"
        assert event["category"] == "AUDIT"
        assert event["payload"]["command"] == command
        assert event["payload"]["reason"] == "operator test"
        assert event["trace_id"] == data["trace_id"]

    def test_command_must_match_route_and_reason_required(
        self, client: TestClient, config: P3Config
    ) -> None:
        r = client.post(
            f"{API}/commands/lockout",
            json={"command": "RESUME", "reason": "x" * 5},
            headers=auth(config),
        )
        assert r.status_code == 422
        r = client.post(
            f"{API}/commands/lockout",
            json={"command": "LOCKOUT_NEW_ENTRIES", "reason": "x"},
            headers=auth(config),
        )
        assert r.status_code == 422

    @pytest.mark.parametrize(
        ("route", "command"),
        [
            ("mode-live", "SET_MODE_LIVE"),
            ("lockout", "SET_MODE_LIVE"),
            ("flatten", "FLATTEN_ALL"),
            ("lockout", "FLATTEN_ALL"),
        ],
    )
    def test_live_and_flatten_impossible(
        self, client: TestClient, config: P3Config, route: str, command: str
    ) -> None:
        r = client.post(
            f"{API}/commands/{route}",
            json={"command": command, "reason": "should fail"},
            headers=auth(config),
        )
        assert r.status_code in (404, 422)
        assert [e["event"]["type"] for e in live_events(client)] == ["SERVICE_STARTED"]

    def test_no_dangerous_routes_exist(self, client: TestClient) -> None:
        paths = [getattr(r, "path", "") for r in client.app.routes]  # type: ignore[attr-defined]
        joined = " ".join(paths).lower()
        for word in ("live", "flatten", "order", "credential", "secret", "token"):
            assert word not in joined, word

    @pytest.mark.parametrize("service_id", PAUSABLE)
    @pytest.mark.parametrize("action", ["pause", "resume"])
    def test_pausable_services(
        self, client: TestClient, config: P3Config, service_id: str, action: str
    ) -> None:
        r = client.post(
            f"{API}/services/{service_id}/{action}",
            json={"reason": "maintenance"},
            headers=auth(config),
        )
        assert r.status_code == 202
        assert r.json()["data"]["target"] == service_id
        services = {
            s["descriptor"]["service_id"]: s for s in client.get(f"{API}/services").json()["data"]
        }
        assert services[service_id]["pending_commands"] == [
            "PAUSE_SERVICE" if action == "pause" else "RESUME_SERVICE"
        ]

    @pytest.mark.parametrize("service_id", NOT_PAUSABLE)
    def test_non_pausable_services_forbidden(
        self, client: TestClient, config: P3Config, service_id: str
    ) -> None:
        r = client.post(
            f"{API}/services/{service_id}/pause", json={"reason": "try it"}, headers=auth(config)
        )
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "SERVICE_NOT_PAUSABLE"

    def test_unknown_service_and_action(self, client: TestClient, config: P3Config) -> None:
        r = client.post(
            f"{API}/services/nope/pause", json={"reason": "try it"}, headers=auth(config)
        )
        assert r.status_code == 404
        r = client.post(
            f"{API}/services/market-scanner/kill", json={"reason": "try it"}, headers=auth(config)
        )
        assert r.status_code == 422


# --- web security ------------------------------------------------------------------


class TestWebSecurity:
    def test_rejects_foreign_host(self, config: P3Config) -> None:
        with TestClient(create_app(config), base_url="http://evil.example") as c:
            assert c.get(f"{API}/session").status_code == 400

    def test_security_headers(self, client: TestClient) -> None:
        r = client.get(f"{API}/health/metrics")
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in r.headers

    def test_no_secret_patterns_in_responses(self, client: TestClient, config: P3Config) -> None:
        for path in ("/health/metrics", "/system/status", "/settings", "/services", "/events"):
            text = client.get(API + path).text
            assert scan_text(path, text) == []
            assert config.token not in text


# --- events, traces, demo, stream ----------------------------------------------------


class TestEvents:
    def test_paging_and_cursor(self, client: TestClient, config: P3Config) -> None:
        for _ in range(3):
            client.post(
                f"{API}/commands/lockout",
                json={"command": "LOCKOUT_NEW_ENTRIES", "reason": "page"},
                headers=auth(config),
            )
        first = client.get(f"{API}/events", params={"limit": 2}).json()
        assert len(first["data"]["items"]) == 2
        cursor = first["meta"]["next_cursor"]
        rest = client.get(f"{API}/events", params={"after_event_id": cursor}).json()["data"][
            "items"
        ]
        seqs = [i["stream_seq"] for i in first["data"]["items"] + rest]
        assert seqs == sorted(seqs) == list(range(1, 5))
        assert client.get(f"{API}/events", params={"after_event_id": "0" * 26}).status_code == 400

    def test_filters_and_trace(self, client: TestClient, config: P3Config) -> None:
        r = client.post(
            f"{API}/commands/resume",
            json={"command": "RESUME", "reason": "trace me"},
            headers=auth(config),
        )
        trace_id = r.json()["data"]["trace_id"]
        items = client.get(f"{API}/events", params={"type": "OPERATOR_COMMAND"}).json()["data"][
            "items"
        ]
        assert len(items) == 1
        trace = client.get(f"{API}/traces/{trace_id}").json()
        assert [e["type"] for e in trace["data"]["events"]] == ["OPERATOR_COMMAND"]
        assert trace["meta"]["is_mock"] is False
        assert client.get(f"{API}/traces/{'0' * 26}").status_code == 404

    def test_demo_dataset_is_labelled_and_separate(self, client: TestClient) -> None:
        body = client.get(f"{API}/events", params={"dataset": "demo", "limit": 500}).json()
        assert body["meta"]["is_mock"] is True
        events = [i["event"] for i in body["data"]["items"]]
        assert len(events) == len(demo_events()) == 14
        assert all(e["summary"].startswith("[DEMO]") for e in events)
        assert all(e["mode"] == "RESEARCH" for e in events)
        assert all(e["payload"].get("demo") is True for e in events)
        assert [e["event"]["type"] for e in live_events(client)] == ["SERVICE_STARTED"]
        approved, rejected = demo_trace_ids()
        chain = client.get(f"{API}/traces/{approved}", params={"dataset": "demo"}).json()
        assert chain["meta"]["is_mock"] is True
        evs = chain["data"]["events"]
        assert evs[0]["parent_event_id"] is None
        assert all(evs[i]["parent_event_id"] == evs[i - 1]["event_id"] for i in range(1, len(evs)))
        risk = next(
            e
            for e in client.get(f"{API}/traces/{rejected}", params={"dataset": "demo"}).json()[
                "data"
            ]["events"]
            if e["type"] == "RISK_REJECTED"
        )
        failed = [r for r in risk["payload"]["rule_evaluations"] if not r["passed"]]
        assert [r["rule_id"] for r in failed] == ["risk.position_size"]
        assert client.get(f"{API}/traces/{approved}").status_code == 404  # not in live data


class TestStream:
    def test_rejects_bad_token(self, client: TestClient) -> None:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(f"{WS}/ws/stream?token=wrong") as ws,
        ):
            ws.receive_json()

    def test_rejects_foreign_host_and_origin(self, client: TestClient, config: P3Config) -> None:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(f"ws://evil.example/ws/stream?token={config.token}") as ws,
        ):
            ws.receive_json()
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                f"{WS}/ws/stream?token={config.token}", headers={"Origin": "https://evil.example"}
            ) as ws,
        ):
            ws.receive_json()

    def test_streams_new_events(self, client: TestClient, config: P3Config) -> None:
        started = live_events(client)[0]["event"]["event_id"]
        url = f"{WS}/ws/stream?token={config.token}&after_event_id={started}"
        with client.websocket_connect(url) as ws:
            client.post(
                f"{API}/commands/lockout",
                json={"command": "LOCKOUT_NEW_ENTRIES", "reason": "stream"},
                headers=auth(config),
            )
            for _ in range(20):
                msg = ws.receive_json()
                if msg["type"] == "event":
                    break
            assert msg["type"] == "event"
            assert msg["stream_seq"] == 2
            assert msg["is_mock"] is False
            assert msg["event"]["type"] == "OPERATOR_COMMAND"


# --- static frontend ------------------------------------------------------------------


class TestStatic:
    def test_not_built(self, client: TestClient) -> None:
        r = client.get("/")
        assert r.status_code == 503
        assert "not built" in r.text

    def test_serves_spa(self, tmp_path: Path) -> None:
        dist = tmp_path / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<html>QUANTPILOT</html>")
        (dist / "assets" / "app.js").write_text("console.log(1)")
        (tmp_path / "secret.txt").write_text("outside")
        with TestClient(create_app(make_config(tmp_path, dist)), base_url=BASE) as c:
            assert "QUANTPILOT" in c.get("/").text
            assert "QUANTPILOT" in c.get("/agents").text
            assert c.get("/assets/app.js").text == "console.log(1)"
            assert "outside" not in c.get("/../secret.txt").text
            assert "outside" not in c.get("/%2e%2e/secret.txt").text
            r = c.get(f"{API}/does-not-exist")
            assert r.status_code == 404
            assert r.json()["error"]["code"] == "NOT_FOUND"


# --- control.db -----------------------------------------------------------------------


class TestControlDB:
    def test_append_only_sequences_and_persistence(self, tmp_path: Path) -> None:
        path = tmp_path / "control.db"
        db = ControlDB(path)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        a = db.record(
            source="control-center",
            type=EventType.HEARTBEAT,
            mode=TradingMode.RESEARCH,
            summary="a",
        )
        b = db.record(
            source="control-center",
            type=EventType.HEARTBEAT,
            mode=TradingMode.RESEARCH,
            summary="b",
        )
        assert (a.event.sequence, b.event.sequence) == (0, 1)
        assert (a.stream_seq, b.stream_seq) == (1, 2)
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db._conn.execute("UPDATE events SET mode = 'LIVE'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db._conn.execute("DELETE FROM events")
        db.close()
        db = ControlDB(path)
        c = db.record(
            source="control-center",
            type=EventType.HEARTBEAT,
            mode=TradingMode.RESEARCH,
            summary="c",
        )
        assert (c.event.sequence, c.stream_seq) == (2, 3)
        assert [
            s.event.summary
            for s in db.events(where=EventFilter(category=EventCategory.SYSTEM.value))
        ] == ["a", "b", "c"]
        db.close()

    def test_command_and_event_are_atomic(self, tmp_path: Path) -> None:
        db = ControlDB(tmp_path / "control.db")
        stored = db.record_command(
            source="control-center",
            mode=TradingMode.PAPER,
            command="RESUME",
            target=None,
            reason="r" * 5,
            summary="s",
            trace_id=stored_trace(),
        )
        (cmd,) = db.commands()
        assert cmd.command_id == stored.event.event_id
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db._conn.execute("DELETE FROM commands")
        db.close()


def stored_trace() -> str:
    return new_id()


# --- small units ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utc", "phase"),
    [
        (datetime(2026, 12, 10, 3, 29, tzinfo=UTC), "CLOSED"),  # 08:59 IST
        (datetime(2026, 12, 10, 3, 35, tzinfo=UTC), "PRE_OPEN"),  # 09:05 IST
        (datetime(2026, 12, 10, 3, 45, tzinfo=UTC), "OPEN"),  # 09:15 IST
        (datetime(2026, 12, 10, 10, 0, tzinfo=UTC), "POST_CLOSE"),  # 15:30 IST
        (datetime(2026, 12, 10, 10, 30, tzinfo=UTC), "CLOSED"),  # 16:00 IST
        (datetime(2026, 12, 12, 5, 0, tzinfo=UTC), "WEEKEND"),  # Saturday
    ],
)
def test_market_session(utc: datetime, phase: str) -> None:
    assert market_session(utc).phase == phase


def test_telemetry_is_cached(config: P3Config) -> None:
    calls: list[float] = []
    now = [0.0]

    def collector(_settings: Settings, _started: float) -> HealthMetrics:
        calls.append(now[0])
        return CachedTelemetry(config.settings).get()

    t = CachedTelemetry(config.settings, collector=collector, now=lambda: now[0])
    t.get()
    now[0] = 3.0
    t.get()
    now[0] = 6.0
    t.get()
    assert calls == [0.0, 6.0]


def test_committed_api_contracts_match_code() -> None:
    root = Path(__file__).resolve().parent.parent / "shared" / "contracts"
    for name, content in build_api_contract_files().items():
        path = root / name
        assert path.is_file(), f"missing {path}; run tools/export_contracts.py"
        assert path.read_text(encoding="utf-8") == content, (
            f"{name} is stale; run tools/export_contracts.py"
        )


# --- session token never reaches the terminal log -----------------------------------------


def test_uvicorn_websocket_log_lines_are_redacted(config: P3Config) -> None:
    """Uvicorn logs rejected WebSocket URLs (token in the query) on its own loggers."""
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    buf = io.StringIO()
    try:
        configure_logging(buf)
        create_app(config)  # registers this session's token as a secret
        logging.getLogger("uvicorn.error").info(
            '%s - "WebSocket /ws/stream?token=%s&after_event_id=%s" 403',
            "127.0.0.1:53491",
            config.token,
            "01M9HV6BTT5QZDEVXASQ75VEJ2",
        )
        logging.getLogger("uvicorn.error").info("echo %s", config.token)  # any format
    finally:
        root.handlers[:], root.level = saved
    out = buf.getvalue()
    assert config.token not in out
    assert "token=[REDACTED]&after_event_id=01M9HV6BTT5QZDEVXASQ75VEJ2" in out
    assert "echo [REDACTED]" in out
