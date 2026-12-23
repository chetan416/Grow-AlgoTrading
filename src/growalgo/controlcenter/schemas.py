"""P3 response models — the REST contract (API_CONTRACTS.md §4-§7, ADR-0009).

Every model here is exported as JSON Schema to ``shared/contracts/api/`` and
the frontend generates its TypeScript types and ajv validators from those
files, so a change here that the UI does not handle fails ``npm test``.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue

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


class ConfigFileView(_Model):
    path: str
    sha256: str
    content: dict[str, JsonValue] = Field(description="The file as stored; config holds no secrets")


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
    config_files: tuple[ConfigFileView, ...] = Field(
        default=(), description="The versioned config in force, read-only (ADR-0015)"
    )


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


# --- paper trading, risk, research (M10) -------------------------------------------------
# Paper records are simulated. Every paper model carries ``simulated: true`` so the
# UI can never show them as real trading (CLAUDE.md §8.2).

IntentStatusName = Literal[
    "PROPOSED",
    "RISK_APPROVED",
    "RISK_REJECTED",
    "SUBMITTING",
    "SUBMITTED",
    "UNKNOWN_PENDING_RECON",
    "NOT_SENT",
    "BROKER_REJECTED",
    "RECON_NOT_FOUND",
    "FILLED",
    "PARTIAL",
    "NOT_FILLED",
    "CANCELLED",
    "MISSED",
    "EXPIRED",
]
"""Same values as ``execution.lifecycle.IntentStatus`` (P3 may not import it; a test
keeps them in step)."""

LockoutStateName = Literal["UNKNOWN", "UNLOCKED", "REDUCE_ONLY", "HALTED"]


class PaperSource(_Model):
    available: bool = Field(description="False until the paper jobs have written trading.db")
    path: str
    detail: str


class CycleStepView(_Model):
    session: date
    step: str
    completed_at: AwareDatetime
    detail: str


class PaperSnapshotView(_Model):
    session: date
    equity: float
    cash: float
    exposure: float
    costs_cum: float


class PaperPositionView(_Model):
    symbol: str
    shares: float
    strategy_id: str | None = Field(description="Strategy of the last filled BUY")
    entry_session: date | None
    entry_price: float | None = Field(description="Fill price of the last BUY, before any split")


class StrategyPnlView(_Model):
    strategy_id: str
    net_pnl: float
    costs: float
    gross_pnl: float = Field(description="net_pnl + costs: what the trades made before costs")


class PaperPortfolio(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    capital_inr: float | None
    start: date | None
    latest: PaperSnapshotView | None
    net_return: float | None = Field(description="latest equity / capital - 1, after costs")
    gross_return: float | None = Field(description="(latest equity + costs paid) / capital - 1")
    positions: tuple[PaperPositionView, ...]
    strategies: tuple[StrategyPnlView, ...]
    history: tuple[PaperSnapshotView, ...] = Field(description="Session closes, oldest first")
    last_evening: date | None = Field(description="Last session whose evening run completed")
    last_evening_at: AwareDatetime | None
    recent_steps: tuple[CycleStepView, ...]


class PaperPortfolioResponse(_Model):
    data: PaperPortfolio
    meta: Meta


class StatusStepView(_Model):
    status: IntentStatusName
    at: AwareDatetime
    detail: str


class PaperFillView(_Model):
    session: date
    status: str = Field(description="FILLED, PARTIAL or a reason it did not fill")
    quantity: int
    price: float
    costs: float
    slippage_bps: float


class PaperOrderView(_Model):
    intent_id: str
    session: date = Field(description="The session whose open the order is for")
    signal_date: date
    strategy_id: str
    strategy_version: str
    symbol: str
    side: Literal["BUY", "SELL"]
    quantity: int
    reference_price: float
    limit_price: float | None
    exit_reasons: tuple[str, ...]
    status: IntentStatusName | None
    history: tuple[StatusStepView, ...]
    risk_verdict: Literal["APPROVED", "REJECTED"] | None
    risk_decision_id: str | None
    failed_rules: tuple[str, ...]
    fills: tuple[PaperFillView, ...]


class PaperOrders(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    counts: dict[str, int] = Field(description="Every intent by its latest status")
    total: int
    items: tuple[PaperOrderView, ...] = Field(description="Newest first, at most 200")


class PaperOrdersResponse(_Model):
    data: PaperOrders
    meta: Meta


class LockoutCauseView(_Model):
    cause: str
    since: AwareDatetime
    session: date | None
    actor: str
    detail: str
    clears: str = Field(description="How this cause is lifted")


class RiskEventView(_Model):
    at: AwareDatetime
    kind: Literal["ENTER", "CLEAR", "MARK", "PEAK_RESET"]
    cause: str | None
    session: date | None
    value: float | None
    actor: str
    detail: str


class RiskDecisionView(_Model):
    decision_id: str
    decided_at: AwareDatetime
    intent_id: str
    verdict: Literal["APPROVED", "REJECTED"]
    strategy_id: str
    symbol: str
    side: Literal["BUY", "SELL"]
    session: date
    failed_rules: tuple[str, ...]
    config_hash: str


class RiskStatus(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    lockout: LockoutStateName
    causes: tuple[LockoutCauseView, ...]
    exits_allowed: bool | None
    peak_equity: float | None = Field(description="Risk's own peak, from its close marks")
    last_mark: float | None
    last_mark_session: date | None
    drawdown: float | None = Field(description="From risk's peak to its last mark")
    approved: int
    rejected: int
    rejections_by_rule: dict[str, int]
    decisions: tuple[RiskDecisionView, ...] = Field(description="Newest first, at most 100")
    events: tuple[RiskEventView, ...] = Field(description="Newest first, at most 100")


class RiskStatusResponse(_Model):
    data: RiskStatus
    meta: Meta


class TrialView(_Model):
    trial_id: int
    recorded_at: AwareDatetime
    evaluation_set: str
    strategies: tuple[str, ...]
    segment: str
    first_date: date
    last_date: date
    code_version: str
    cost_version: str
    dataset_fingerprint: str
    note: str
    net_total_return: float | None
    gross_total_return: float | None
    net_sharpe: float | None
    net_max_drawdown: float | None
    trades: int | None
    costs_paid: float | None


class HoldoutClaimView(_Model):
    evaluation_set: str
    claimed_at: AwareDatetime
    code_version: str


class ResearchTrials(_Model):
    simulated: Literal[True] = True
    available: bool = Field(description="False until a backtest has been recorded")
    path: str
    total: int
    items: tuple[TrialView, ...] = Field(description="Newest first, at most 200")
    holdout_claims: tuple[HoldoutClaimView, ...]


class ResearchTrialsResponse(_Model):
    data: ResearchTrials
    meta: Meta


# --- M11: overview, job runs, signals, performance ---------------------------------

JobStatusName = Literal["OK", "BLOCKED", "FAILED", "RUNNING", "DID_NOT_FINISH"]
JOB_MEMORY_BUDGET_MB = 1024.0  # ADR-0014 as amended 2026-12-23


class JobRunView(_Model):
    run_id: str
    job: Literal["evening", "morning"]
    started_at: AwareDatetime
    ended_at: AwareDatetime | None
    status: JobStatusName = Field(
        description="DID_NOT_FINISH: started, never ended, and older than a job can take"
    )
    detail: str = Field(description="The recorded exit status, e.g. 'FAILED: ValueError'")
    duration_s: float | None
    peak_rss_mb: float | None
    over_budget: bool = Field(description="Peak memory above the 1 GB paper-job budget")


class JobRuns(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    budget_mb: float = JOB_MEMORY_BUDGET_MB
    items: tuple[JobRunView, ...] = Field(description="Newest first")


class JobRunsResponse(_Model):
    data: JobRuns
    meta: Meta


class AlertView(_Model):
    level: Literal["INFO", "WARN", "ERROR"]
    code: str
    message: str


class PaperOverview(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    capital_inr: float | None
    as_of: date | None = Field(description="The session close the numbers are from")
    equity: float | None
    cash: float | None
    net_return: float | None
    gross_return: float | None
    day_change: float | None = Field(description="Equity change from the previous close")
    drawdown: float | None = Field(description="Paper equity's fall from its own peak, 0..1")
    open_positions: int
    lockout: LockoutStateName
    exits_allowed: bool | None
    last_evening: date | None
    last_evening_at: AwareDatetime | None
    last_morning: date | None
    last_morning_at: AwareDatetime | None
    p1_latest: date | None = Field(description="Latest session P1 has stored")
    jobs: tuple[JobRunView, ...] = Field(description="The last run of each job")
    alerts: tuple[AlertView, ...]


class PaperOverviewResponse(_Model):
    data: PaperOverview
    meta: Meta


class DeclinedView(_Model):
    strategy_id: str
    symbol: str
    decision: str = Field(description="The allocator's reason, e.g. STRATEGY_MAX_POSITIONS")
    detail: str


class SignalDayView(_Model):
    signal_session: date = Field(description="The close the strategies decided at")
    for_session: date | None = Field(description="The session the orders were for")
    proposals: tuple[PaperOrderView, ...]
    declined: tuple[DeclinedView, ...]


class PaperSignals(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    days: tuple[SignalDayView, ...] = Field(description="Newest first, at most 30 sessions")


class PaperSignalsResponse(_Model):
    data: PaperSignals
    meta: Meta


class CurvePointView(_Model):
    session: date
    equity: float
    drawdown: float = Field(description="Fall from the running peak, 0..1")
    costs_cum: float


class ClosedTradeView(_Model):
    strategy_id: str
    symbol: str
    entry_session: date
    exit_session: date
    net_pnl: float
    costs: float
    gross_pnl: float


class StrategyPerformanceView(_Model):
    strategy_id: str
    closed_trades: int
    insufficient_sample: bool = Field(description="Fewer than 30 closed trades: ratios withheld")
    win_rate: float | None
    expectancy: float | None = Field(description="Mean net P&L per closed trade (INR)")
    profit_factor: float | None
    avg_win: float | None
    avg_loss: float | None
    realized_net: float = Field(description="Closed trades only, after costs")
    realized_costs: float
    total_net: float = Field(description="From the last snapshot: closed and open, after costs")
    total_costs: float


class BacktestContextView(_Model):
    simulated: Literal[True] = True
    trial_id: int
    segment: str
    first_date: date
    last_date: date
    net_total_return: float | None
    net_sharpe: float | None
    net_max_drawdown: float | None
    trades: int | None


class PaperPerformance(_Model):
    simulated: Literal[True] = True
    source: PaperSource
    min_sample: int = 30
    curve: tuple[CurvePointView, ...] = Field(description="Session closes, oldest first")
    strategies: tuple[StrategyPerformanceView, ...]
    trades: tuple[ClosedTradeView, ...] = Field(description="Closed trades, newest first")
    replay_matched: bool | None = Field(description="The last evening's replay check")
    replay_detail: str
    backtest: BacktestContextView | None = Field(
        description="The newest trial on the same strategy versions; context only, BACKTEST"
    )
    backtest_note: str


class PaperPerformanceResponse(_Model):
    data: PaperPerformance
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
    "paper_portfolio_response": PaperPortfolioResponse,
    "paper_orders_response": PaperOrdersResponse,
    "risk_status_response": RiskStatusResponse,
    "research_trials_response": ResearchTrialsResponse,
    "paper_overview_response": PaperOverviewResponse,
    "paper_signals_response": PaperSignalsResponse,
    "paper_performance_response": PaperPerformanceResponse,
    "job_runs_response": JobRunsResponse,
}
"""Exported to ``shared/contracts/api/<name>.schema.json``."""
