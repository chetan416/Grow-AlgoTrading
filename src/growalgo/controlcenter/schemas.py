"""P3 response models — the REST contract (API_CONTRACTS.md §4-§7, ADR-0009).

Every model here is exported as JSON Schema to ``shared/contracts/api/`` and
the frontend generates its TypeScript types and ajv validators from those
files, so a change here that the UI does not handle fails ``npm test``.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from growalgo.domain.modes import TradingMode
from growalgo.observability.events import EventEnvelope
from growalgo.observability.services import ServiceDescriptor, ServiceStatus

CONTROL_CENTER_SOURCE = "control-center"
"""``source`` of events P3 itself emits. P3 is a process, not a registry service."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Meta(_Model):
    generated_at: AwareDatetime
    mode: TradingMode
    is_mock: bool = Field(description="True only for the labelled demo dataset")
    data_as_of: AwareDatetime | None = None
    stale: bool = False
    next_cursor: str | None = None


class ApiError(_Model):
    code: str
    message: str
    trace_id: str | None = None


class ErrorResponse(_Model):
    error: ApiError


# --- /session ------------------------------------------------------------------


class SessionInfo(_Model):
    token: str = Field(description="Per-run token required on every POST and on the WebSocket")
    started_at: AwareDatetime


# --- /health/metrics -------------------------------------------------------------


class Check(_Model):
    name: str
    ok: bool | None = Field(description="None when this process cannot check it")
    detail: str


class HostInfo(_Model):
    machine: str
    python_version: str
    cpu_count: int | None
    load_avg: tuple[float, float, float] | None


class MemoryInfo(_Model):
    total_bytes: int | None
    pressure: Literal["NORMAL", "WARN", "CRITICAL", "UNKNOWN"]
    swap_used_bytes: int | None
    swap_total_bytes: int | None


class DiskInfo(_Model):
    path: str
    free_bytes: int
    total_bytes: int
    min_free_bytes: int


class ProcessInfo(_Model):
    process: Literal["P1_MARKET_DATA", "P2_TRADING_ENGINE", "P3_CONTROL_CENTER"]
    running: bool | None = Field(description="None until P1/P2 report heartbeats (M4)")
    pid: int | None
    rss_bytes: int | None
    rss_budget_bytes: int
    uptime_s: float | None
    detail: str


class HealthMetrics(_Model):
    host: HostInfo
    memory: MemoryInfo
    disk: DiskInfo
    processes: tuple[ProcessInfo, ...]
    preflight: tuple[Check, ...]
    preflight_ok: bool


class HealthResponse(_Model):
    data: HealthMetrics
    meta: Meta


# --- /system/status ------------------------------------------------------------


SessionPhase = Literal["PRE_OPEN", "OPEN", "POST_CLOSE", "CLOSED", "WEEKEND", "HOLIDAY"]


class MarketSession(_Model):
    phase: SessionPhase
    now_ist: str
    note: str


class ComponentStatus(_Model):
    component: Literal["P1_MARKET_DATA", "P2_TRADING_ENGINE", "P3_CONTROL_CENTER"]
    state: Literal["RUNNING", "NOT_RUNNING", "UNKNOWN"]
    last_heartbeat: AwareDatetime | None
    detail: str


class SystemStatus(_Model):
    mode: TradingMode
    live_activation_from_ui: Literal[False] = Field(
        default=False, description="Always false: LIVE is activated only on the host (ADR-0003)"
    )
    live_readiness: tuple[Check, ...]
    session: MarketSession
    components: tuple[ComponentStatus, ...]
    lockout: Literal["UNKNOWN", "UNLOCKED", "REDUCE_ONLY", "HALTED"]
    lockout_detail: str
    recorded_commands: int


class SystemStatusResponse(_Model):
    data: SystemStatus
    meta: Meta


# --- /settings -------------------------------------------------------------------


class CredentialStatus(_Model):
    name: str
    configured: bool | None = Field(description="Reported by P2 only; None until P2 reports")
    detail: str


class SettingsView(_Model):
    editable: Literal[False] = False
    mode: TradingMode
    data_dir: str
    compliance_record_path: str
    groww_data_enabled: bool
    groww_auth_method: str
    duckdb_memory_limit_gb: float
    min_free_disk_gb: float
    max_swap_used_gb: float
    credentials: tuple[CredentialStatus, ...]


class SettingsResponse(_Model):
    data: SettingsView
    meta: Meta


# --- /services -------------------------------------------------------------------


class ServiceView(_Model):
    descriptor: ServiceDescriptor
    status: ServiceStatus
    status_detail: str
    last_heartbeat: AwareDatetime | None
    pending_commands: tuple[str, ...] = Field(
        description="Recorded pause/resume requests P2 has not yet reported on"
    )


class ServicesResponse(_Model):
    data: tuple[ServiceView, ...]
    meta: Meta


# --- commands --------------------------------------------------------------------

OperatorCommandName = Literal[
    "LOCKOUT_NEW_ENTRIES",
    "CANCEL_PENDING_ENTRIES",
    "RESUME",
    "SET_MODE_PAPER",
    "PAUSE_SERVICE",
    "RESUME_SERVICE",
]


class CommandRequest(_Model):
    command: Literal["LOCKOUT_NEW_ENTRIES", "CANCEL_PENDING_ENTRIES", "RESUME", "SET_MODE_PAPER"]
    reason: str = Field(min_length=3, max_length=500)


class ServiceCommandRequest(_Model):
    reason: str = Field(min_length=3, max_length=500)


class CommandAccepted(_Model):
    command_id: str
    command: OperatorCommandName
    target: str | None
    status: Literal["RECORDED"]
    detail: str
    trace_id: str
    stream_seq: int


class CommandResponse(_Model):
    data: CommandAccepted
    meta: Meta


# --- /marketdata/status (M4) -----------------------------------------------------------


class IngestedFileView(_Model):
    file_name: str
    trade_date: date | None
    received_at: AwareDatetime
    status: Literal["ACCEPTED", "REJECTED"]
    total_rows: int
    accepted: int
    rejected: int
    flagged: int
    detail: str
    trace_id: str


class MarketDataStatus(_Model):
    available: bool = Field(description="False until P1 has created market.db")
    source: str
    inbox_path: str
    latest_trade_date: date | None
    expected_trade_date: date
    stale: bool
    calendar_verified: bool
    calendar_note: str
    accepted_days: int
    bar_count: int
    missing_days: tuple[date, ...] = Field(
        description="Trading days (per calendar) between the first and expected date with no file"
    )
    recent_files: tuple[IngestedFileView, ...]


class MarketDataStatusResponse(_Model):
    data: MarketDataStatus
    meta: Meta


# --- events / traces / stream --------------------------------------------------------


class StreamItem(_Model):
    stream_seq: int
    event: EventEnvelope


class EventPage(_Model):
    items: tuple[StreamItem, ...]


class EventsResponse(_Model):
    data: EventPage
    meta: Meta


class TraceView(_Model):
    trace_id: str
    events: tuple[EventEnvelope, ...]


class TraceResponse(_Model):
    data: TraceView
    meta: Meta


class StreamEventMessage(_Model):
    type: Literal["event"] = "event"
    stream_seq: int
    is_mock: Literal[False] = False
    event: EventEnvelope


class StreamPingMessage(_Model):
    type: Literal["ping"] = "ping"
    at: AwareDatetime
    latest_stream_seq: int


API_MODELS: dict[str, type[BaseModel]] = {
    "error_response": ErrorResponse,
    "session_info": SessionInfo,
    "health_response": HealthResponse,
    "system_status_response": SystemStatusResponse,
    "settings_response": SettingsResponse,
    "services_response": ServicesResponse,
    "command_request": CommandRequest,
    "service_command_request": ServiceCommandRequest,
    "command_response": CommandResponse,
    "events_response": EventsResponse,
    "trace_response": TraceResponse,
    "stream_event_message": StreamEventMessage,
    "stream_ping_message": StreamPingMessage,
    "market_data_status_response": MarketDataStatusResponse,
}
"""Exported to ``shared/contracts/api/<name>.schema.json``."""
