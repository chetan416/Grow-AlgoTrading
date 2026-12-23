"""Application settings and the LIVE-mode activation guard (ADR-0003).

Settings come from environment variables prefixed ``GROWALGO_``. They are
deliberately **not** read from a ``.env`` file automatically: a ``.env`` may
contain credentials, and secrets have their own provider
(:mod:`growalgo.security.secrets`).

LIVE trading requires three independent conditions; if any fails, the caller
must refuse to start. There is no silent downgrade from LIVE to PAPER.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from growalgo.domain.modes import DEFAULT_MODE, TradingMode

LIVE_CONFIRMATION_ENV = "GROWALGO_LIVE_CONFIRMATION"
LIVE_CONFIRMATION_PHRASE = "I UNDERSTAND THIS PLACES REAL ORDERS WITH REAL MONEY"


class Settings(BaseSettings):
    """Non-secret runtime configuration."""

    model_config = SettingsConfigDict(env_prefix="GROWALGO_", env_file=None, extra="ignore")

    mode: TradingMode = DEFAULT_MODE
    data_dir: Path = Path("data")
    compliance_record_path: Path = Path("config/compliance_record.json")
    groww_data_enabled: bool = Field(
        default=False, description="Use Groww market-data APIs (requires the paid plan, C-18)"
    )
    groww_auth_method: Literal["manual_token", "approval"] = Field(
        default="manual_token",
        description="How the daily Groww token is obtained; both need a human each day (ADR-0007)",
    )
    duckdb_memory_limit_gb: float = Field(default=2.0, gt=0, le=8)
    backup_dir: Path | None = Field(
        default=None, description="Where P1 writes database backups (default: <data_dir>/backups)"
    )
    backup_keep: int = Field(default=14, ge=2, le=365, description="Backups kept per database")
    corporate_action_overrides_path: Path = Field(
        default=Path("config/corporate_action_overrides.json"),
        description="Owner-entered adjustment factors for actions held for review (ADR-0011)",
    )
    min_free_disk_gb: float = Field(default=10.0, ge=1)
    max_swap_used_gb: float = Field(default=12.0, gt=0)

    def resolved_backup_dir(self) -> Path:
        return self.backup_dir or self.data_dir / "backups"


class ComplianceRecord(BaseModel):
    """Evidence that every LIVE prerequisite is met (M13). All flags must be true."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tech_savvy_undertaking_completed: bool
    static_ip_registered: bool
    groww_written_answers_archived: bool
    strategy_validation_passed: bool
    m13_operational_signoff: bool
    signed_by: str = Field(min_length=1)
    signed_on: date


class LiveActivationError(RuntimeError):
    """Raised when LIVE mode is requested but not permitted. The process must not start."""


@dataclass(frozen=True, slots=True)
class ReadinessItem:
    name: str
    ok: bool | None  # None: not checked by this process
    detail: str


def live_readiness(settings: Settings) -> list[ReadinessItem]:
    """Read-only LIVE checklist for display, independent of the current mode.

    The confirmation phrase lives only in the trading engine's environment, so
    it is reported as "not checked here". Only the trading engine decides.
    """
    items = [
        ReadinessItem(
            "mode_configured_live",
            settings.mode is TradingMode.LIVE,
            f"configured mode is {settings.mode.value}",
        ),
        ReadinessItem(
            "confirmation_phrase",
            None,
            f"{LIVE_CONFIRMATION_ENV} is checked by the trading engine at start",
        ),
    ]
    path = settings.compliance_record_path
    if not path.is_file():
        items.append(ReadinessItem("compliance_record", False, "compliance record not found"))
        return items
    try:
        record = ComplianceRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        items.append(ReadinessItem("compliance_record", False, f"invalid: {type(exc).__name__}"))
        return items
    items.append(ReadinessItem("compliance_record", True, f"signed on {record.signed_on}"))
    for name, value in record.model_dump().items():
        if isinstance(value, bool):
            items.append(
                ReadinessItem(f"compliance.{name}", value, "signed" if value else "not satisfied")
            )
    return items


def live_activation_problems(
    settings: Settings, environ: Mapping[str, str] | None = None
) -> list[str]:
    """Return every reason LIVE mode is not permitted (empty list means permitted).

    Only meaningful when ``settings.mode`` is LIVE; other modes need no checks.
    """
    if settings.mode is not TradingMode.LIVE:
        return []
    env = os.environ if environ is None else environ
    problems: list[str] = []

    if env.get(LIVE_CONFIRMATION_ENV) != LIVE_CONFIRMATION_PHRASE:
        problems.append(f"{LIVE_CONFIRMATION_ENV} is missing or does not match the required phrase")

    path = settings.compliance_record_path
    if not path.is_file():
        problems.append(f"compliance record not found at {path}")
        return problems
    try:
        record = ComplianceRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        problems.append(f"compliance record is invalid: {type(exc).__name__}")
        return problems

    for name, value in record.model_dump().items():
        if isinstance(value, bool) and not value:
            problems.append(f"compliance item not satisfied: {name}")
    return problems


def assert_mode_permitted(settings: Settings, environ: Mapping[str, str] | None = None) -> None:
    """Raise :class:`LiveActivationError` if the configured mode may not run."""
    problems = live_activation_problems(settings, environ)
    if problems:
        raise LiveActivationError("LIVE mode refused: " + "; ".join(problems))
