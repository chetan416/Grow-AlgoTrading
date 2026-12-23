"""The labelled demo dataset (ADR-0009): shows Module C before M4-M10 produce real traces.

Rules:
- Served only with ``?dataset=demo``; responses carry ``meta.is_mock = true``.
- Never written to any database, never mixed with real events.
- Every summary starts with ``[DEMO]``; the instrument is ``DEMO_STOCK``; prices
  are round illustrative numbers in RESEARCH mode; the broker is the fake one.
- Built through the real :class:`EventEnvelope` model, so it is contract-valid.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any

from growalgo.domain.modes import TradingMode
from growalgo.observability.events import (
    EVENT_CATEGORY,
    EntityRefs,
    EventEnvelope,
    EventType,
    Outcome,
    RuleEvaluation,
)
from growalgo.observability.ids import encode

_BASE = datetime(2026, 12, 10, 3, 50, tzinfo=UTC)  # 09:20 IST
_SYMBOL = "DEMO_STOCK"
_STRATEGY = "demo_breakout"


def _id(offset_ms: int, n: int) -> str:
    ms = int(_BASE.timestamp() * 1000) + offset_ms
    return encode((ms << 80) | (0xDE40 << 32) | n)


def _rules(*items: tuple[str, bool, str, str, str]) -> list[Any]:
    return [
        RuleEvaluation(rule_id=r, passed=p, threshold=t, actual=a, message=m).model_dump(
            mode="json"
        )
        for r, p, t, a, m in items
    ]


Step = tuple[str, EventType, Outcome, str, dict[str, Any], dict[str, Any]]


def _trace(trace_n: int, start_ms: int, steps: list[Step]) -> list[EventEnvelope]:
    trace_id = _id(start_ms, trace_n * 1000)
    events: list[EventEnvelope] = []
    parent: str | None = None
    for i, (source, etype, outcome, summary, refs, payload) in enumerate(steps):
        offset = start_ms + i * 350
        event = EventEnvelope(
            event_id=_id(offset, trace_n * 1000 + i + 1),
            trace_id=trace_id,
            parent_event_id=parent,
            occurred_at=_BASE + timedelta(milliseconds=offset),
            source=source,
            sequence=trace_n * 100 + i,
            category=EVENT_CATEGORY[etype],
            type=etype,
            mode=TradingMode.RESEARCH,
            outcome=outcome,
            summary=f"[DEMO] {summary}",
            refs=EntityRefs(
                instrument=_SYMBOL, strategy_id=_STRATEGY, strategy_version="0.1-demo", **refs
            ),
            duration_ms=float(5 + i * 3),
            payload={"demo": True, **payload},
        )
        events.append(event)
        parent = event.event_id
    return events


@cache
def demo_events() -> tuple[EventEnvelope, ...]:
    signal_a, decision_a = _id(1200, 9001), _id(1500, 9002)
    signal_b, decision_b = _id(60_000 + 1200, 9003), _id(60_000 + 1500, 9004)
    approved: list[Step] = [
        (
            "market-scanner",
            EventType.DATA_FETCHED,
            Outcome.OK,
            "Daily bar fetched for DEMO_STOCK",
            {},
            {"bars": 1},
        ),
        (
            "data-validator",
            EventType.BAR_CLOSED,
            Outcome.OK,
            "Bar passed 6 validation checks",
            {},
            {
                "rule_evaluations": _rules(
                    (
                        "data.ohlc_consistent",
                        True,
                        "high>=max(open,close)",
                        "true",
                        "OHLC consistent",
                    ),
                    ("data.freshness", True, "<= 1 trading day", "0 days", "Fresh"),
                )
            },
        ),
        (
            "strategy-evaluator",
            EventType.STRATEGY_EVALUATED,
            Outcome.OK,
            "Breakout condition met",
            {},
            {"close": "105.00", "breakout_level": "104.00"},
        ),
        (
            "signal-generator",
            EventType.SIGNAL_GENERATED,
            Outcome.OK,
            "BUY signal proposed",
            {"signal_id": signal_a},
            {"side": "BUY", "proposed_qty": 10},
        ),
        (
            "risk-manager",
            EventType.RISK_APPROVED,
            Outcome.OK,
            "Approved: all 4 risk rules passed",
            {"signal_id": signal_a, "risk_decision_id": decision_a},
            {
                "rule_evaluations": _rules(
                    (
                        "risk.daily_loss",
                        True,
                        "-2.0% of capital",
                        "0.0%",
                        "Within daily loss limit",
                    ),
                    (
                        "risk.position_size",
                        True,
                        "<= 5% of capital",
                        "1.05%",
                        "Within position size cap",
                    ),
                    ("risk.open_positions", True, "<= 5", "1", "Open positions within cap"),
                    ("risk.data_fresh", True, "bar age <= 1 day", "0 days", "Market data fresh"),
                )
            },
        ),
        (
            "execution-manager",
            EventType.ORDER_INTENT_PERSISTED,
            Outcome.OK,
            "Order intent persisted before send",
            {"risk_decision_id": decision_a, "order_ref": "DEMOREFAAAAAAAAAAAAA"},
            {},
        ),
        (
            "execution-manager",
            EventType.ORDER_SUBMITTED,
            Outcome.OK,
            "Limit BUY 10 @ 105.00 sent to fake broker",
            {"order_ref": "DEMOREFAAAAAAAAAAAAA"},
            {"broker": "fake"},
        ),
        (
            "execution-manager",
            EventType.BROKER_RESPONSE,
            Outcome.OK,
            "Fake broker acknowledged order",
            {"order_ref": "DEMOREFAAAAAAAAAAAAA", "broker_order_id": "FAKE00000001"},
            {"broker_status": "OPEN"},
        ),
        (
            "portfolio-reconciler",
            EventType.ORDER_RECONCILED,
            Outcome.OK,
            "Filled 10 @ 105.00; reconciliation MATCHED",
            {"order_ref": "DEMOREFAAAAAAAAAAAAA", "broker_order_id": "FAKE00000001"},
            {"recon": "MATCHED"},
        ),
        (
            "portfolio-reconciler",
            EventType.PORTFOLIO_UPDATED,
            Outcome.OK,
            "Position DEMO_STOCK +10",
            {"order_ref": "DEMOREFAAAAAAAAAAAAA"},
            {},
        ),
    ]
    rejected: list[Step] = [
        (
            "market-scanner",
            EventType.DATA_FETCHED,
            Outcome.OK,
            "Daily bar fetched for DEMO_STOCK",
            {},
            {"bars": 1},
        ),
        (
            "strategy-evaluator",
            EventType.STRATEGY_EVALUATED,
            Outcome.OK,
            "Breakout condition met",
            {},
            {},
        ),
        (
            "signal-generator",
            EventType.SIGNAL_GENERATED,
            Outcome.OK,
            "BUY signal proposed",
            {"signal_id": signal_b},
            {"side": "BUY", "proposed_qty": 400},
        ),
        (
            "risk-manager",
            EventType.RISK_REJECTED,
            Outcome.REJECTED,
            "Rejected by risk.position_size",
            {"signal_id": signal_b, "risk_decision_id": decision_b},
            {
                "rule_evaluations": _rules(
                    (
                        "risk.daily_loss",
                        True,
                        "-2.0% of capital",
                        "0.0%",
                        "Within daily loss limit",
                    ),
                    (
                        "risk.position_size",
                        False,
                        "<= 5% of capital",
                        "42.0%",
                        "Position would exceed size cap",
                    ),
                )
            },
        ),
    ]
    return (*_trace(1, 0, approved), *_trace(2, 60_000, rejected))


def demo_trace_ids() -> tuple[str, ...]:
    return tuple(dict.fromkeys(e.trace_id for e in demo_events() if e.trace_id))
