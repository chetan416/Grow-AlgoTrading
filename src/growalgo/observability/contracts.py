"""Generate machine-readable contracts for the frontend track.

Output files live in ``shared/contracts/`` and are regenerated with
``uv run python tools/export_contracts.py``. A test fails if the committed
files differ from what the code would generate, so the backend and the
frontend can never silently drift apart.
"""

from __future__ import annotations

import json
from typing import Any

from growalgo.domain.modes import TradingMode
from growalgo.observability.events import (
    EVENT_CATEGORY,
    SCHEMA_VERSION,
    EventEnvelope,
    RuleEvaluation,
)
from growalgo.observability.services import (
    SERVICE_REGISTRY,
    ServiceDescriptor,
    ServiceKind,
    ServiceStatus,
)


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def build_contract_files() -> dict[str, str]:
    """Return ``{filename: content}`` for every shared contract file."""
    envelope_schema = EventEnvelope.model_json_schema()
    envelope_schema["$id"] = "growalgo/event_envelope.schema.json"
    envelope_schema["x-schema-version"] = SCHEMA_VERSION

    catalogue = {
        "schema_version": SCHEMA_VERSION,
        "event_types": {t.value: c.value for t, c in EVENT_CATEGORY.items()},
        "trading_modes": [m.value for m in TradingMode],
    }

    registry = {
        "schema_version": SCHEMA_VERSION,
        "service_kinds": [k.value for k in ServiceKind],
        "service_statuses": [s.value for s in ServiceStatus],
        "services": [s.model_dump(mode="json") for s in SERVICE_REGISTRY],
    }

    descriptor_schema = ServiceDescriptor.model_json_schema()
    descriptor_schema["$id"] = "growalgo/service_descriptor.schema.json"

    rule_schema = RuleEvaluation.model_json_schema()
    rule_schema["$id"] = "growalgo/rule_evaluation.schema.json"

    return {
        "rule_evaluation.schema.json": _dump(rule_schema),
        "event_envelope.schema.json": _dump(envelope_schema),
        "event_catalogue.json": _dump(catalogue),
        "service_registry.json": _dump(registry),
        "service_descriptor.schema.json": _dump(descriptor_schema),
    }
