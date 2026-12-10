"""Tests for ULIDs, the event envelope, the service registry and contract export."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from growalgo.domain.modes import TradingMode
from growalgo.observability import ids
from growalgo.observability.contracts import build_contract_files
from growalgo.observability.events import (
    EVENT_CATEGORY,
    EntityRefs,
    ErrorInfo,
    EventCategory,
    EventEnvelope,
    EventType,
    Outcome,
    RuleEvaluation,
    make_event,
)
from growalgo.observability.services import SERVICE_REGISTRY, Process, ServiceKind

CONTRACTS = Path(__file__).resolve().parent.parent / "shared" / "contracts"


class TestUlid:
    def test_format(self) -> None:
        value = ids.new_id()
        assert len(value) == 26
        assert ids.is_ulid(value)

    def test_strictly_increasing_within_process(self) -> None:
        values = [ids.new_id() for _ in range(5000)]
        assert values == sorted(values)
        assert len(set(values)) == len(values)

    def test_same_millisecond_increments(self) -> None:
        gen = ids._MonotonicUlidGenerator()
        a, b = gen.new(now_ms=1_000), gen.new(now_ms=1_000)
        assert a < b
        assert ids.timestamp_ms(a) == ids.timestamp_ms(b) == 1_000

    def test_clock_step_back_stays_monotonic(self) -> None:
        gen = ids._MonotonicUlidGenerator()
        a = gen.new(now_ms=2_000)
        b = gen.new(now_ms=1_500)  # clock moved backwards
        assert a < b

    @given(st.integers(min_value=0, max_value=(1 << 48) - 1))
    def test_timestamp_round_trip(self, ms: int) -> None:
        gen = ids._MonotonicUlidGenerator()
        assert ids.timestamp_ms(gen.new(now_ms=ms)) == ms

    def test_rejects_out_of_range_timestamp(self) -> None:
        with pytest.raises(ValueError, match="out of ULID range"):
            ids._MonotonicUlidGenerator().new(now_ms=1 << 48)

    @pytest.mark.parametrize("bad", ["", "abc", "0" * 25, "I" * 26, "u" * 26])
    def test_is_ulid_rejects(self, bad: str) -> None:
        assert not ids.is_ulid(bad)


def _event(**overrides: object) -> EventEnvelope:
    base: dict[str, object] = {
        "source": "risk-manager",
        "sequence": 1,
        "type": EventType.RISK_REJECTED,
        "mode": TradingMode.PAPER,
        "summary": "Rejected: max open positions reached",
        "trace_id": ids.new_id(),
        "outcome": Outcome.REJECTED,
    }
    base.update(overrides)
    return make_event(**base)  # type: ignore[arg-type]


class TestEventEnvelope:
    def test_every_event_type_has_a_category(self) -> None:
        assert set(EVENT_CATEGORY) == set(EventType)

    def test_make_event_sets_category(self) -> None:
        event = _event()
        assert event.category is EventCategory.RISK
        assert event.occurred_at.tzinfo is not None

    def test_wrong_category_rejected(self) -> None:
        data = _event().model_dump()
        data["category"] = EventCategory.EXECUTION
        with pytest.raises(ValidationError, match="belongs to"):
            EventEnvelope.model_validate(data)

    def test_non_utc_timestamp_rejected(self) -> None:
        ist = timezone(timedelta(hours=5, minutes=30))
        with pytest.raises(ValidationError, match="UTC"):
            _event(occurred_at=datetime.now(ist))

    def test_naive_timestamp_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _event(occurred_at=datetime.now())  # noqa: DTZ005 - deliberately naive

    def test_error_outcome_requires_details(self) -> None:
        with pytest.raises(ValidationError, match="requires error details"):
            _event(outcome=Outcome.ERROR)
        event = _event(
            outcome=Outcome.ERROR, error=ErrorInfo(category="NETWORK", message="timeout")
        )
        assert event.error is not None

    def test_self_parent_rejected(self) -> None:
        event = _event()
        data = event.model_dump()
        data["parent_event_id"] = data["event_id"]
        with pytest.raises(ValidationError, match="own parent"):
            EventEnvelope.model_validate(data)

    def test_unknown_fields_rejected(self) -> None:
        data = _event().model_dump()
        data["chain_of_thought"] = "..."
        with pytest.raises(ValidationError):
            EventEnvelope.model_validate(data)

    def test_order_ref_must_match_groww_constraint(self) -> None:
        with pytest.raises(ValidationError):
            EntityRefs(order_ref="TREND-RELIANCE-1700000000-1")  # hyphens, > 20 chars
        assert EntityRefs(order_ref="AB12CD34EF56GH78").order_ref == "AB12CD34EF56GH78"

    def test_events_are_immutable(self) -> None:
        event = _event()
        with pytest.raises(ValidationError):
            event.summary = "changed"

    def test_json_round_trip(self) -> None:
        event = _event(payload={"rule": "max_open_positions", "limit": 8, "current": 8})
        again = EventEnvelope.model_validate_json(event.model_dump_json())
        assert again == event

    def test_events_sort_by_id_in_creation_order(self) -> None:
        events = [_event(sequence=i, occurred_at=datetime.now(UTC)) for i in range(50)]
        assert [e.event_id for e in events] == sorted(e.event_id for e in events)


class TestServiceRegistry:
    def test_ids_unique(self) -> None:
        service_ids = [s.service_id for s in SERVICE_REGISTRY]
        assert len(service_ids) == len(set(service_ids))

    def test_all_runtime_services_are_deterministic(self) -> None:
        # Only deterministic code runs; AI appears solely as an offline entry.
        for s in SERVICE_REGISTRY:
            if s.process is Process.OFFLINE:
                assert s.kind is ServiceKind.AI_OFFLINE
                assert not s.pausable and s.modules == ()
            else:
                assert s.kind is ServiceKind.DETERMINISTIC

    def test_safety_critical_services_not_pausable(self) -> None:
        by_id = {s.service_id: s for s in SERVICE_REGISTRY}
        for sid in ("risk-manager", "portfolio-reconciler", "supervisor", "execution-manager"):
            assert not by_id[sid].pausable


class TestContracts:
    def test_committed_contracts_match_code(self) -> None:
        generated = build_contract_files()
        for name, content in generated.items():
            path = CONTRACTS / name
            assert path.is_file(), f"missing {path}; run tools/export_contracts.py"
            assert path.read_text(encoding="utf-8") == content, (
                f"{name} is stale; run: uv run python tools/export_contracts.py"
            )

    def test_generation_is_deterministic(self) -> None:
        assert build_contract_files() == build_contract_files()


class TestRuleEvaluation:
    def test_rejection_evidence_round_trips_in_payload(self) -> None:
        rule = RuleEvaluation(
            rule_id="risk.max_open_positions",
            passed=False,
            threshold=8,
            actual=8,
            message="8 of 8 position slots in use",
        )
        event = _event(payload={"rule_evaluations": [rule.model_dump(mode="json")]})
        stored = event.payload["rule_evaluations"]
        assert isinstance(stored, list)
        assert RuleEvaluation.model_validate(stored[0]) == rule

    def test_rule_id_format_enforced(self) -> None:
        with pytest.raises(ValidationError):
            RuleEvaluation(rule_id="Max Open!", passed=True, message="x")
