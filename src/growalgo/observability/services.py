"""Registry of runtime services shown in the Control Center (SYSTEM_ARCHITECTURE.md §5).

Every runtime service is deterministic Python code (``kind = DETERMINISTIC``).
The AI research assistant is listed for visibility only (``kind = AI_OFFLINE``,
``process = OFFLINE``): it has no runtime presence and can never execute,
authorise, or place orders.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ServiceKind(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    AI_OFFLINE = "AI_OFFLINE"


class ServiceStatus(StrEnum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    WAITING = "WAITING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    PAUSED = "PAUSED"
    DISCONNECTED = "DISCONNECTED"
    DISABLED = "DISABLED"


class Process(StrEnum):
    P1_MARKET_DATA = "P1_MARKET_DATA"
    P2_TRADING_ENGINE = "P2_TRADING_ENGINE"
    P3_CONTROL_CENTER = "P3_CONTROL_CENTER"
    BATCH = "BATCH"
    OFFLINE = "OFFLINE"


class ServiceDescriptor(BaseModel):
    """Static description of a service. Live status comes from heartbeat events."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    service_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,47}$")
    name: str
    kind: ServiceKind
    process: Process
    responsibility: str
    modules: tuple[str, ...]
    pausable: bool = Field(description="May an operator pause it without unsafe side effects?")


SERVICE_REGISTRY: tuple[ServiceDescriptor, ...] = (
    ServiceDescriptor(
        service_id="market-scanner",
        name="Market Scanner",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P1_MARKET_DATA,
        responsibility="Acquire market data and maintain the eligible instrument universe",
        modules=("universe", "marketdata"),
        pausable=True,
    ),
    ServiceDescriptor(
        service_id="data-validator",
        name="Market Data Validator",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P1_MARKET_DATA,
        responsibility="Reject or quarantine invalid, stale or inconsistent market data",
        modules=("validation",),
        pausable=False,
    ),
    ServiceDescriptor(
        service_id="strategy-evaluator",
        name="Strategy Evaluator",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P2_TRADING_ENGINE,
        responsibility="Compute causal features and evaluate enabled strategies",
        modules=("features", "strategies"),
        pausable=True,
    ),
    ServiceDescriptor(
        service_id="signal-generator",
        name="Signal Generator",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P2_TRADING_ENGINE,
        responsibility="Emit and pre-validate trading signals from strategy outputs",
        modules=("strategies", "signals"),
        pausable=True,
    ),
    ServiceDescriptor(
        service_id="risk-manager",
        name="Risk Manager",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P2_TRADING_ENGINE,
        responsibility="Independently authorise or reject every order intent; enforce lockouts",
        modules=("risk",),
        pausable=False,
    ),
    ServiceDescriptor(
        service_id="execution-manager",
        name="Execution Manager",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P2_TRADING_ENGINE,
        responsibility=(
            "Persist approved intents and submit orders (paper or live) without blind retries"
        ),
        modules=("execution", "paper"),
        pausable=False,
    ),
    ServiceDescriptor(
        service_id="portfolio-reconciler",
        name="Portfolio Reconciler",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P2_TRADING_ENGINE,
        responsibility="Reconcile orders, fills and positions with broker or paper state",
        modules=("reconciliation", "portfolio"),
        pausable=False,
    ),
    ServiceDescriptor(
        service_id="analytics-engine",
        name="Analytics Engine",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.BATCH,
        responsibility="Compute costs, P&L attribution and performance metrics",
        modules=("analytics",),
        pausable=True,
    ),
    ServiceDescriptor(
        service_id="supervisor",
        name="Supervisor",
        kind=ServiceKind.DETERMINISTIC,
        process=Process.P2_TRADING_ENGINE,
        responsibility="Preflight, heartbeats, staleness and kill-switch supervision",
        modules=("system", "monitoring"),
        pausable=False,
    ),
    ServiceDescriptor(
        service_id="research-assistant",
        name="AI Research Assistant",
        kind=ServiceKind.AI_OFFLINE,
        process=Process.OFFLINE,
        responsibility=(
            "Offline, human-reviewed research and post-trade diagnostics on read-only exports;"
            " no credentials, no execution, no risk authority"
        ),
        modules=(),
        pausable=False,
    ),
)
