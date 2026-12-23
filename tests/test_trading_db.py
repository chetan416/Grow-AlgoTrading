"""Approvals and trading.db (M9 step 4, T-39)."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from growalgo.domain.modes import TradingMode
from growalgo.risk.approvals import (
    ApprovalRefusedError,
    Refusal,
    approval_for,
    authorize,
    problems,
)
from growalgo.risk.gateway import decide
from growalgo.risk.lockout import Cause, EventKind, RiskEvent, fold, on_operator_lockout
from growalgo.risk.model import RiskDecision
from growalgo.storage.trading_db import ModeMismatchError, TradingDB
from test_risk_gateway import CONFIG_HASH, LIMITS, Calendar, at, ctx, intent

NOW = at(9, 15)


@pytest.fixture
def db(tmp_path: Path) -> TradingDB:
    return TradingDB(tmp_path / "paper" / "trading.db", TradingMode.PAPER)


def approve(db: TradingDB, **intent_kw: object):  # type: ignore[no-untyped-def]
    i = intent(**intent_kw)
    a = authorize(db, i, context=ctx(), limits=LIMITS, config_hash=CONFIG_HASH, calendar=Calendar())
    assert a.approval is not None, a.decision.failed
    return i, a


def test_approval_is_persisted_and_consumed_once(db: TradingDB) -> None:
    i, a = approve(db)
    assert a.approval is not None
    assert db.approval(a.approval.approval_id) == a.approval
    assert a.approval.expires_at - a.approval.issued_at == timedelta(seconds=60)
    got = db.consume(a.approval.approval_id, i, now=NOW + timedelta(seconds=5), consumer="paper")
    assert got.intent_id == i.intent_id
    with pytest.raises(ApprovalRefusedError) as err:
        db.consume(a.approval.approval_id, i, now=NOW + timedelta(seconds=6), consumer="paper")
    assert err.value.reasons == (Refusal.CONSUMED,)


@pytest.mark.parametrize(
    ("change", "when", "reason"),
    [
        ({"quantity": 101}, 5, Refusal.MISMATCH),
        ({"limit_price": 501.0}, 5, Refusal.MISMATCH),
        ({"symbol": "BBB"}, 5, Refusal.MISMATCH),
        ({}, 61, Refusal.EXPIRED),
        ({}, -1, Refusal.NOT_YET_VALID),
    ],
)
def test_changed_or_late_intents_are_refused_and_recorded(
    db: TradingDB, change: dict[str, object], when: int, reason: Refusal
) -> None:
    i, a = approve(db)
    assert a.approval is not None
    sent = dataclasses.replace(i, **change)
    with pytest.raises(ApprovalRefusedError) as err:
        db.consume(a.approval.approval_id, sent, now=NOW + timedelta(seconds=when), consumer="x")
    assert reason in err.value.reasons
    [row] = db.refusals()
    assert reason.value in json.loads(str(row["reasons"]))
    # the refusal did not use it up: the right intent in time still goes through
    db.consume(a.approval.approval_id, i, now=NOW + timedelta(seconds=1), consumer="x")


def test_missing_approval_is_refused(db: TradingDB) -> None:
    with pytest.raises(ApprovalRefusedError) as err:
        db.consume("01JAAAAAAAAAAAAAAAAAAAAAAA", intent(), now=NOW, consumer="x")
    assert err.value.reasons == (Refusal.MISSING,)


def test_wrong_mode_is_refused_everywhere(db: TradingDB, tmp_path: Path) -> None:
    d = decide(intent(), ctx(), LIMITS, CONFIG_HASH, Calendar())
    ap = approval_for(d, decision_id="d", approval_id="a", ttl_seconds=60)
    assert Refusal.WRONG_MODE in problems(ap, intent(), TradingMode.LIVE, NOW, consumed=False)
    db.close()
    with pytest.raises(ModeMismatchError, match="holds PAPER"):
        TradingDB(tmp_path / "paper" / "trading.db", TradingMode.LIVE)
    live = TradingDB(tmp_path / "live" / "trading.db", TradingMode.LIVE)
    with pytest.raises(ValueError, match="PAPER decision cannot go into a LIVE store"):
        authorize(
            live,
            intent(),
            context=ctx(),
            limits=LIMITS,
            config_hash=CONFIG_HASH,
            calendar=Calendar(),
        )
    with pytest.raises(ModeMismatchError):
        live.record_decision(d, ttl_seconds=60)
    with pytest.raises(ValueError, match="PAPER or LIVE"):
        TradingDB(tmp_path / "r.db", TradingMode.RESEARCH)


def test_rejections_are_recorded_without_an_approval(db: TradingDB) -> None:
    a = authorize(
        db,
        intent(quantity=999),
        context=ctx(),
        limits=LIMITS,
        config_hash=CONFIG_HASH,
        calendar=Calendar(),
    )
    assert a.approval is None and not a.decision.approved
    conn = sqlite3.connect(db.path)
    verdicts = conn.execute("SELECT verdict, evaluations FROM risk_decisions").fetchall()
    assert verdicts[0][0] == "REJECTED"
    assert any(not e["passed"] for e in json.loads(verdicts[0][1]))
    types = [r[0] for r in conn.execute("SELECT type FROM events")]
    assert types == ["RISK_REJECTED"]
    assert conn.execute("SELECT count(*) FROM risk_approvals").fetchone()[0] == 0


def test_one_approval_per_intent_even_if_the_gateway_is_bypassed(db: TradingDB) -> None:
    i, _ = approve(db)
    assert db.approved_intent_ids() == {i.intent_id}
    # the gateway refuses a repeat when told what is approved...
    again = authorize(
        db,
        i,
        context=ctx(intents_approved=db.approved_intent_ids()),
        limits=LIMITS,
        config_hash=CONFIG_HASH,
        calendar=Calendar(),
    )
    assert "duplicate.intent" in {e.rule_id for e in again.decision.failed}
    # ...and the database refuses a second approval even if it is not
    forged: RiskDecision = decide(i, ctx(), LIMITS, CONFIG_HASH, Calendar())
    with pytest.raises(sqlite3.IntegrityError):
        db.record_decision(forged, ttl_seconds=60)


def test_entries_approved_counts_per_strategy_and_session(db: TradingDB) -> None:
    approve(db, symbol="AAA")
    approve(db, symbol="BBB")
    approve(db, symbol="CCC", strategy_id="vb1")
    assert db.entries_approved(NOW.date()) == {"tf1": 2, "vb1": 1}
    assert db.entries_approved(NOW.date() + timedelta(days=1)) == {}


def test_every_table_is_append_only(db: TradingDB) -> None:
    i, a = approve(db)
    assert a.approval is not None
    db.consume(a.approval.approval_id, i, now=NOW, consumer="x")
    db.append_risk_events(on_operator_lockout(fold([]), at=NOW, reason="test"))
    conn = sqlite3.connect(db.path)
    for table in (
        "risk_decisions",
        "risk_approvals",
        "approval_consumptions",
        "risk_events",
        "events",
    ):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute(f"UPDATE {table} SET rowid = rowid")  # noqa: S608


def test_lockout_log_round_trips_and_emits_events(db: TradingDB, tmp_path: Path) -> None:
    events = [
        RiskEvent(EventKind.MARK, NOW, session=NOW.date(), value=1e6),
        *on_operator_lockout(fold([]), at=NOW, reason="results day"),
    ]
    db.append_risk_events(events)
    db.close()
    again = TradingDB(tmp_path / "paper" / "trading.db", TradingMode.PAPER)  # restart
    assert again.risk_events() == events
    assert Cause.OPERATOR in fold(again.risk_events()).active
    conn = sqlite3.connect(again.path)
    rows = conn.execute("SELECT type, envelope FROM events").fetchall()
    assert [r[0] for r in rows] == ["LOCKOUT_ENTERED"]
    assert json.loads(rows[0][1])["mode"] == "PAPER"


def test_an_unwritable_store_issues_nothing() -> None:
    class Broken:
        mode = TradingMode.PAPER

        def record_decision(self, decision: RiskDecision, *, ttl_seconds: int) -> None:
            raise sqlite3.OperationalError("disk I/O error")

    with pytest.raises(sqlite3.OperationalError):
        authorize(
            Broken(),  # type: ignore[arg-type]
            intent(),
            context=ctx(),
            limits=LIMITS,
            config_hash=CONFIG_HASH,
            calendar=Calendar(),
        )
