"""P3 Control Center API (ADR-0001, ADR-0009).

Reads: host telemetry, settings, registry, events. Writes: operator commands
into ``control.db`` only. P3 never imports broker, execution or credential code
(``tests/test_architecture.py``), so it cannot trade or read secrets. There is
no route for LIVE activation, arbitrary orders or FLATTEN_ALL.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from growalgo.config.settings import Settings, live_readiness
from growalgo.controlcenter.demo import demo_events
from growalgo.controlcenter.p1_view import (
    market_status,
    p1_component,
    p1_liveness,
    p1_process,
    service_status,
)
from growalgo.controlcenter.p2_view import (
    lockout_state,
    p2_component,
    paper_orders,
    paper_portfolio,
    research_trials,
    risk_status,
)
from growalgo.controlcenter.paper_views import (
    config_files,
    job_runs,
    paper_overview,
    paper_performance,
    paper_signals,
)
from growalgo.controlcenter.schemas import (
    CONTROL_CENTER_SOURCE,
    ApiError,
    Check,
    CommandAccepted,
    CommandRequest,
    CommandResponse,
    ComponentStatus,
    CredentialStatus,
    ErrorResponse,
    EventPage,
    EventsResponse,
    HealthResponse,
    JobRunsResponse,
    MarketDataStatusResponse,
    Meta,
    PaperOrdersResponse,
    PaperOverviewResponse,
    PaperPerformanceResponse,
    PaperPortfolioResponse,
    PaperSignalsResponse,
    ResearchTrialsResponse,
    RiskStatusResponse,
    ServiceCommandRequest,
    ServicesResponse,
    ServiceView,
    SessionInfo,
    SettingsResponse,
    SettingsView,
    StreamEventMessage,
    StreamItem,
    StreamPingMessage,
    SystemStatus,
    SystemStatusResponse,
    TraceResponse,
    TraceView,
)
from growalgo.controlcenter.security import (
    ALLOWED_HOSTS,
    SECURITY_HEADERS,
    TOKEN_HEADER,
    allowed_origins,
    new_session_token,
    origin_ok,
    token_ok,
)
from growalgo.controlcenter.session import market_session
from growalgo.controlcenter.telemetry import CachedTelemetry
from growalgo.domain.calendar import NseCalendar
from growalgo.domain.modes import TradingMode
from growalgo.observability.events import EventEnvelope, EventType, Outcome
from growalgo.observability.ids import new_id
from growalgo.observability.services import SERVICE_REGISTRY, Process, ServiceKind, ServiceStatus
from growalgo.security.redaction import register_secret
from growalgo.storage.control_db import ControlDB, EventFilter
from growalgo.storage.market_db import MarketReader
from growalgo.storage.trading_reader import TradingReader, TrialReader

API = "/api/v1"
# Names only (P3 may not import growalgo.security.secrets). A test keeps this in
# step with SecretName.
CREDENTIAL_NAMES = (
    "GROWW_ACCESS_TOKEN",
    "GROWW_API_KEY",
    "GROWW_API_SECRET",
    "GROWW_TOTP_SECRET",
    "ALERT_BOT_TOKEN",
)
COMMAND_ROUTES: dict[str, str] = {
    "lockout": "LOCKOUT_NEW_ENTRIES",
    "cancel-pending": "CANCEL_PENDING_ENTRIES",
    "resume": "RESUME",
    "mode-paper": "SET_MODE_PAPER",
}
AWAITING_P2 = (
    "Recorded in control.db. The next paper morning run applies it before any decision;"
    " its outcome appears on this trace."
)
AWAITING_P1 = (
    "Recorded in control.db. The market data process (P1) applies it on its next pass;"
    " its outcome appears on this trace."
)
STREAM_POLL_S = 0.5
STREAM_PING_S = 5.0
IMPORT_POLL_S = 1.0
IMPORT_BATCH = 500
MARKET_CURSOR = "import.market.rowid"
PAPER_CURSOR = "import.paper.rowid"


class ApiProblemError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class P3Config:
    settings: Settings
    db_path: Path
    dist_dir: Path
    port: int = 8000
    dev: bool = False
    market_db_path: Path | None = None  # default: next to control.db
    paper_db_path: Path | None = None  # default: <control.db dir>/paper/trading.db
    experiments_db_path: Path | None = None  # default: next to control.db
    config_dir: Path = Path("config")  # shown read-only on /settings (ADR-0015)
    token: str = field(default_factory=new_session_token)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


def _error(status: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(error=ApiError(code=code, message=message))
    return JSONResponse(body.model_dump(mode="json"), status_code=status)


def create_app(config: P3Config) -> FastAPI:  # noqa: PLR0915 - route table in one place
    settings = config.settings
    register_secret(config.token)  # redacted from every log line, whatever the format
    origins = allowed_origins(config.port, dev=config.dev)
    db = ControlDB(config.db_path)
    telemetry = CachedTelemetry(settings)
    started_at = config.clock()
    market_path = config.market_db_path or config.db_path.parent / "market.db"
    market = MarketReader(market_path)
    paper = TradingReader(
        config.paper_db_path or config.db_path.parent / "paper" / "trading.db", TradingMode.PAPER
    )
    trials = TrialReader(config.experiments_db_path or config.db_path.parent / "experiments.db")
    calendar = NseCalendar.bundled()
    inbox_display = str(market_path.parent / "inbox")

    def import_events(reader: MarketReader | TradingReader, key: str) -> int:
        """Copy new P1 or P2 events (read-only source) into control.db's stream."""
        cursor = db.meta_int(key)
        if reader.max_event_rowid() < cursor:
            cursor = 0  # source was recreated; event_id de-duplication makes this safe
        added = 0
        while True:
            batch = reader.events_after(cursor, IMPORT_BATCH)
            if not batch:
                return added
            cursor = batch[-1][0]
            added += db.import_events([e for _, e in batch], cursor_key=key, cursor=cursor)
            if len(batch) < IMPORT_BATCH:
                return added

    def import_p1_events() -> int:
        return import_events(market, MARKET_CURSOR)

    def import_paper_events() -> int:
        return import_events(paper, PAPER_CURSOR)

    async def importer() -> None:
        while True:
            await asyncio.to_thread(import_p1_events)
            await asyncio.to_thread(import_paper_events)
            await asyncio.sleep(IMPORT_POLL_S)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        health = await asyncio.to_thread(telemetry.get)
        db.record(
            source=CONTROL_CENTER_SOURCE,
            type=EventType.SERVICE_STARTED,
            mode=settings.mode,
            summary="Control Center (P3) started on 127.0.0.1",
            trace_id=new_id(),
            outcome=Outcome.OK if health.preflight_ok else Outcome.INFO,
            payload={"preflight": {c.name: c.ok for c in health.preflight}},
        )
        task = asyncio.create_task(importer())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            market.close()
            paper.close()
            trials.close()
            db.record(
                source=CONTROL_CENTER_SOURCE,
                type=EventType.SERVICE_STOPPED,
                mode=settings.mode,
                summary="Control Center (P3) stopped",
            )
            db.close()

    app = FastAPI(
        title="QuantPilot Control Center (P3)",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=f"{API}/openapi.json",
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(ALLOWED_HOSTS))

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response: Response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        return response

    @app.exception_handler(ApiProblemError)
    async def _problem(_: Request, exc: ApiProblemError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        return _error(422, "VALIDATION_ERROR", f"invalid fields: {fields}")

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, "HTTP_ERROR", str(exc.detail))

    def meta(*, is_mock: bool = False, next_cursor: str | None = None) -> Meta:
        return Meta(
            generated_at=config.clock(),
            mode=settings.mode,
            is_mock=is_mock,
            next_cursor=next_cursor,
        )

    def require_write_auth(request: Request) -> None:
        if not origin_ok(request.headers.get("origin"), origins):
            raise ApiProblemError(
                403, "ORIGIN_NOT_ALLOWED", "request origin is not the Control Center"
            )
        if not token_ok(request.headers.get(TOKEN_HEADER), config.token):
            raise ApiProblemError(403, "SESSION_TOKEN_REQUIRED", f"missing or wrong {TOKEN_HEADER}")

    # --- reads -------------------------------------------------------------------

    @app.get(f"{API}/session", response_model=SessionInfo)
    def session() -> SessionInfo:
        return SessionInfo(token=config.token, started_at=started_at)

    @app.get(f"{API}/health/metrics", response_model=HealthResponse)
    def health() -> HealthResponse:
        data = telemetry.get()
        live = p1_liveness(market.heartbeats(), config.clock())
        processes = tuple(
            p1_process(live) if p.process == "P1_MARKET_DATA" else p for p in data.processes
        )
        return HealthResponse(data=data.model_copy(update={"processes": processes}), meta=meta())

    @app.get(f"{API}/system/status", response_model=SystemStatusResponse)
    def system_status() -> SystemStatusResponse:
        p3 = ComponentStatus(
            component="P3_CONTROL_CENTER",
            state="RUNNING",
            last_heartbeat=config.clock(),
            detail="this process",
        )
        p1 = p1_component(p1_liveness(market.heartbeats(), config.clock()))
        p2 = p2_component(paper)
        lockout, _, lockout_detail = lockout_state(paper)
        status = SystemStatus(
            mode=settings.mode,
            live_readiness=tuple(
                Check(name=i.name, ok=i.ok, detail=i.detail) for i in live_readiness(settings)
            ),
            session=market_session(config.clock(), calendar),
            components=(p1, p2, p3),
            lockout=lockout,
            lockout_detail=lockout_detail,
            recorded_commands=len(db.commands(limit=500)),
        )
        return SystemStatusResponse(data=status, meta=meta())

    @app.get(f"{API}/settings", response_model=SettingsResponse)
    def settings_view() -> SettingsResponse:
        view = SettingsView(
            mode=settings.mode,
            data_dir=str(settings.data_dir),
            compliance_record_path=str(settings.compliance_record_path),
            groww_data_enabled=settings.groww_data_enabled,
            groww_auth_method=settings.groww_auth_method,
            duckdb_memory_limit_gb=settings.duckdb_memory_limit_gb,
            min_free_disk_gb=settings.min_free_disk_gb,
            max_swap_used_gb=settings.max_swap_used_gb,
            credentials=tuple(
                CredentialStatus(
                    name=n,
                    configured=None,
                    detail="Not needed for paper trading; checked by the live engine (M14)",
                )
                for n in CREDENTIAL_NAMES
            ),
            config_files=config_files(config.config_dir),
        )
        return SettingsResponse(data=view, meta=meta())

    @app.get(f"{API}/services", response_model=ServicesResponse)
    def services() -> ServicesResponse:
        recorded = db.commands(limit=500)
        applied = market.applied_command_ids()
        beats = market.heartbeats()
        now = config.clock()
        views = []
        for d in SERVICE_REGISTRY:
            hb = beats.get(d.service_id)
            if d.kind is ServiceKind.AI_OFFLINE:
                status, detail = (
                    ServiceStatus.DISABLED,
                    "Offline research only; no runtime presence",
                )
            elif d.process is Process.P1_MARKET_DATA:
                status, detail = service_status(hb, now)
            else:
                status = ServiceStatus.DISCONNECTED
                detail = f"No heartbeat yet: {d.process.value} is not running"
            pending = tuple(
                c.command
                for c in recorded
                if c.target == d.service_id and c.command_id not in applied
            )
            views.append(
                ServiceView(
                    descriptor=d,
                    status=status,
                    status_detail=detail,
                    last_heartbeat=hb.at if hb else None,
                    pending_commands=pending,
                )
            )
        return ServicesResponse(data=tuple(views), meta=meta())

    @app.get(f"{API}/marketdata/status", response_model=MarketDataStatusResponse)
    def marketdata_status() -> MarketDataStatusResponse:
        status = market_status(market, calendar, config.clock(), inbox_display)
        latest_file = status.recent_files[0].received_at if status.recent_files else None
        m = meta().model_copy(update={"data_as_of": latest_file, "stale": status.stale})
        return MarketDataStatusResponse(data=status, meta=m)

    # --- paper trading, risk, research (read-only; all simulated) ------------------

    @app.get(f"{API}/paper/portfolio", response_model=PaperPortfolioResponse)
    def paper_portfolio_view() -> PaperPortfolioResponse:
        view = paper_portfolio(paper)
        as_of = view.last_evening_at
        return PaperPortfolioResponse(
            data=view, meta=meta().model_copy(update={"data_as_of": as_of})
        )

    @app.get(f"{API}/paper/intents", response_model=PaperOrdersResponse)
    def paper_orders_view() -> PaperOrdersResponse:
        return PaperOrdersResponse(data=paper_orders(paper), meta=meta())

    @app.get(f"{API}/risk/status", response_model=RiskStatusResponse)
    def risk_status_view() -> RiskStatusResponse:
        return RiskStatusResponse(data=risk_status(paper), meta=meta())

    def p1_latest() -> date | None:
        days = market.accepted_dates()
        return days[-1] if days else None

    def expected_session() -> date | None:
        try:
            return calendar.expected_latest(config.clock())
        except Exception:  # noqa: BLE001 - an unknown calendar year: no data alert
            return None

    @app.get(f"{API}/paper/overview", response_model=PaperOverviewResponse)
    def paper_overview_view() -> PaperOverviewResponse:
        data = paper_overview(
            paper, now=config.clock(), p1_latest=p1_latest(), expected=expected_session()
        )
        return PaperOverviewResponse(data=data, meta=meta())

    @app.get(f"{API}/paper/signals", response_model=PaperSignalsResponse)
    def paper_signals_view() -> PaperSignalsResponse:
        return PaperSignalsResponse(data=paper_signals(paper), meta=meta())

    @app.get(f"{API}/paper/performance", response_model=PaperPerformanceResponse)
    def paper_performance_view() -> PaperPerformanceResponse:
        return PaperPerformanceResponse(data=paper_performance(paper, trials), meta=meta())

    @app.get(f"{API}/health/jobs", response_model=JobRunsResponse)
    def job_runs_view() -> JobRunsResponse:
        return JobRunsResponse(data=job_runs(paper, config.clock()), meta=meta())

    @app.get(f"{API}/research/trials", response_model=ResearchTrialsResponse)
    def research_trials_view() -> ResearchTrialsResponse:
        return ResearchTrialsResponse(data=research_trials(trials), meta=meta())

    # --- operator commands --------------------------------------------------------

    def _accepted(command: str, target: str | None, reason: str, summary: str) -> CommandResponse:
        stored = db.record_command(
            source=CONTROL_CENTER_SOURCE,
            mode=settings.mode,
            command=command,
            target=target,
            reason=reason,
            summary=summary,
            trace_id=new_id(),
        )
        assert stored.event.trace_id is not None  # noqa: S101 - set just above
        return CommandResponse(
            data=CommandAccepted(
                command_id=stored.event.event_id,
                command=command,  # type: ignore[arg-type]
                target=target,
                status="RECORDED",
                detail=AWAITING_P2 if target is None else AWAITING_P1,
                trace_id=stored.event.trace_id,
                stream_seq=stored.stream_seq,
            ),
            meta=meta(),
        )

    @app.post(
        f"{API}/commands/{{route}}",
        status_code=202,
        response_model=CommandResponse,
        dependencies=[Depends(require_write_auth)],
    )
    def command(route: str, body: CommandRequest) -> CommandResponse:
        expected = COMMAND_ROUTES.get(route)
        if expected is None:
            raise ApiProblemError(404, "UNKNOWN_COMMAND", f"no command route {route!r}")
        if body.command != expected:
            raise ApiProblemError(422, "COMMAND_MISMATCH", f"{route} accepts only {expected}")
        return _accepted(body.command, None, body.reason, f"Operator requested {body.command}")

    @app.post(
        f"{API}/services/{{service_id}}/{{action}}",
        status_code=202,
        response_model=CommandResponse,
        dependencies=[Depends(require_write_auth)],
    )
    def service_command(
        service_id: str, action: Literal["pause", "resume"], body: ServiceCommandRequest
    ) -> CommandResponse:
        descriptor = next((d for d in SERVICE_REGISTRY if d.service_id == service_id), None)
        if descriptor is None:
            raise ApiProblemError(404, "UNKNOWN_SERVICE", f"no service {service_id!r}")
        if not descriptor.pausable:
            raise ApiProblemError(
                403, "SERVICE_NOT_PAUSABLE", f"{service_id} cannot be paused or resumed from the UI"
            )
        name = "PAUSE_SERVICE" if action == "pause" else "RESUME_SERVICE"
        return _accepted(
            name, service_id, body.reason, f"Operator requested {name} for {service_id}"
        )

    # --- events and traces --------------------------------------------------------

    def _demo_page(after_event_id: str | None, limit: int, f: EventFilter) -> EventsResponse:
        events = list(demo_events())
        start = 0
        if after_event_id is not None:
            ids = [e.event_id for e in events]
            if after_event_id not in ids:
                raise ApiProblemError(400, "UNKNOWN_CURSOR", "after_event_id not found")
            start = ids.index(after_event_id) + 1
        picked = [
            StreamItem(stream_seq=i + 1, event=e)
            for i, e in enumerate(events)
            if i >= start and _matches(e, f)
        ][:limit]
        cursor = picked[-1].event.event_id if len(picked) == limit else None
        return EventsResponse(
            data=EventPage(items=tuple(picked)), meta=meta(is_mock=True, next_cursor=cursor)
        )

    @app.get(f"{API}/events", response_model=EventsResponse)
    def events(  # noqa: PLR0913 - query filters
        *,
        dataset: Literal["live", "demo"] = "live",
        after_event_id: str | None = None,
        source: str | None = None,
        type: str | None = None,  # noqa: A002 - contract filter name
        category: str | None = None,
        outcome: str | None = None,
        trace_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> EventsResponse:
        f = EventFilter(
            source=source, type=type, category=category, outcome=outcome, trace_id=trace_id
        )
        if dataset == "demo":
            return _demo_page(after_event_id, limit, f)
        after = 0
        if after_event_id is not None:
            seq = db.stream_seq_of(after_event_id)
            if seq is None:
                raise ApiProblemError(400, "UNKNOWN_CURSOR", "after_event_id not found")
            after = seq
        rows = db.events(after_stream_seq=after, limit=limit, where=f)
        cursor = rows[-1].event.event_id if len(rows) == limit else None
        return EventsResponse(
            data=EventPage(
                items=tuple(StreamItem(stream_seq=r.stream_seq, event=r.event) for r in rows)
            ),
            meta=meta(next_cursor=cursor),
        )

    @app.get(f"{API}/traces/{{trace_id}}", response_model=TraceResponse)
    def trace(trace_id: str, dataset: Literal["live", "demo"] = "live") -> TraceResponse:
        if dataset == "demo":
            found = [e for e in demo_events() if e.trace_id == trace_id]
        else:
            found = [r.event for r in db.events(limit=500, where=EventFilter(trace_id=trace_id))]
        if not found:
            raise ApiProblemError(404, "TRACE_NOT_FOUND", "no events for this trace_id")
        found.sort(key=lambda e: (e.occurred_at, e.source, e.sequence))
        return TraceResponse(
            data=TraceView(trace_id=trace_id, events=tuple(found)),
            meta=meta(is_mock=dataset == "demo"),
        )

    # --- WebSocket stream ------------------------------------------------------------

    @app.websocket("/ws/stream")
    async def stream(ws: WebSocket, token: str = "", after_event_id: str | None = None) -> None:
        if not origin_ok(ws.headers.get("origin"), origins) or not token_ok(token, config.token):
            await ws.close(code=1008)
            return
        if after_event_id is None:
            last = await asyncio.to_thread(db.latest_stream_seq)
        else:
            seq = await asyncio.to_thread(db.stream_seq_of, after_event_id)
            if seq is None:
                await ws.close(code=1008, reason="unknown after_event_id")
                return
            last = seq
        await ws.accept()
        loop = asyncio.get_running_loop()
        next_ping = loop.time()
        try:
            while True:
                rows = await asyncio.to_thread(db.events, after_stream_seq=last, limit=200)
                for r in rows:
                    msg = StreamEventMessage(stream_seq=r.stream_seq, event=r.event)
                    await ws.send_text(msg.model_dump_json())
                    last = r.stream_seq
                if loop.time() >= next_ping:
                    ping = StreamPingMessage(at=config.clock(), latest_stream_seq=last)
                    await ws.send_text(ping.model_dump_json())
                    next_ping = loop.time() + STREAM_PING_S
                await asyncio.sleep(STREAM_POLL_S)
        except (WebSocketDisconnect, RuntimeError):
            with contextlib.suppress(RuntimeError):
                await ws.close()

    # --- static frontend ------------------------------------------------------------

    dist = config.dist_dir.resolve()
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    def spa(path: str) -> Response:
        if path.startswith(("api/", "ws/")):
            raise ApiProblemError(404, "NOT_FOUND", f"no route /{path}")
        if not index.is_file():
            return HTMLResponse(
                "<h1>QuantPilot frontend not built</h1><p>Run <code>make run</code>.</p>",
                status_code=503,
            )
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        return FileResponse(index)

    app.state.config = config
    app.state.db = db
    return app


def _matches(e: EventEnvelope, f: EventFilter) -> bool:
    return (
        (f.source is None or e.source == f.source)
        and (f.type is None or e.type.value == f.type)
        and (f.category is None or e.category.value == f.category)
        and (f.outcome is None or e.outcome.value == f.outcome)
        and (f.trace_id is None or e.trace_id == f.trace_id)
    )
