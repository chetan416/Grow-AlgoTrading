"""Paper records in trading.db and the portfolio fold (M10 step 2). Synthetic data."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest

from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.engine import BacktestResult
from growalgo.backtest.portfolio import SimPortfolio
from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.execution.lifecycle import (
    TERMINAL,
    IllegalTransitionError,
    IntentStatus,
    check_transition,
)
from growalgo.paper.book import fold, split_ratio
from growalgo.risk.model import OrderIntent
from growalgo.storage.paper_ledger import (
    AccountMismatchError,
    FillRecord,
    IntentRecord,
    PaperLedger,
    RescaleRecord,
    Snapshot,
)
from growalgo.storage.trading_db import TradingDB
from growalgo.strategies.market import MarketData
from strategy_fixtures import build
from test_engine import BUY_AT, EXIT_AT, flat, run_stub

ROOT = Path(__file__).resolve().parent.parent
AT = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
S = IntentStatus


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture
def ledger(tmp_path: Path) -> PaperLedger:
    return PaperLedger(TradingDB(tmp_path / "trading.db", TradingMode.PAPER))


def intent(symbol: str = "AAA", side: Side = Side.BUY, qty: int = 100) -> IntentRecord:
    buy = side is Side.BUY
    i = OrderIntent(
        strategy_id="tf1",
        strategy_version="1.0.0",
        strategy_config_hash="abc",
        symbol=symbol,
        side=side,
        quantity=qty,
        reference_price=100.0,
        signal_date=date(2026, 12, 22),
        session=date(2026, 12, 23),
        stop_pct=0.05 if buy else None,
        exit_rule="rule" if buy else None,
    )
    return IntentRecord(i, 10.0, () if buy else ("TIME_STOP",))


# --- lifecycle -----------------------------------------------------------------------


def test_lifecycle_moves() -> None:
    check_transition("x", None, S.PROPOSED)
    check_transition("x", S.PROPOSED, S.RISK_APPROVED)
    check_transition("x", S.SUBMITTING, S.UNKNOWN_PENDING_RECON)
    check_transition("x", S.UNKNOWN_PENDING_RECON, S.SUBMITTED)
    for bad in [
        (None, S.SUBMITTED),
        (S.PROPOSED, S.SUBMITTING),  # no submission without an approval
        (S.RISK_REJECTED, S.RISK_APPROVED),
        (S.UNKNOWN_PENDING_RECON, S.SUBMITTING),  # never resent
        (S.FILLED, S.FILLED),
    ]:
        with pytest.raises(IllegalTransitionError):
            check_transition("x", *bad)
    assert {S.FILLED, S.MISSED, S.EXPIRED, S.RISK_REJECTED, S.NOT_SENT} <= TERMINAL
    assert S.UNKNOWN_PENDING_RECON not in TERMINAL


# --- ledger --------------------------------------------------------------------------


def test_ledger_is_paper_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="PAPER"):
        PaperLedger(TradingDB(tmp_path / "live.db", TradingMode.LIVE))


def test_account_is_written_once(ledger: PaperLedger) -> None:
    assert ledger.account() is None
    ledger.open_account(capital_inr=1_500_000.0, start=date(2027, 1, 4), at=AT)
    ledger.open_account(capital_inr=1_500_000.0, start=date(2027, 1, 4), at=AT)  # same: fine
    assert ledger.account() == (1_500_000.0, date(2027, 1, 4))
    with pytest.raises(AccountMismatchError, match="new file"):
        ledger.open_account(capital_inr=2_000_000.0, start=date(2027, 1, 4), at=AT)


def test_intents_are_idempotent_and_their_moves_checked(ledger: PaperLedger) -> None:
    rec = intent()
    assert ledger.propose([rec], at=AT) == [rec.intent.intent_id]
    assert ledger.propose([rec], at=AT) == []  # a re-run adds nothing
    iid = rec.intent.intent_id
    assert ledger.status(iid) is S.PROPOSED
    with pytest.raises(IllegalTransitionError):
        ledger.set_status(iid, S.SUBMITTED, at=AT)
    assert ledger.history(iid) == [(S.PROPOSED, "sized at the close")]  # nothing written
    ledger.set_status(iid, S.RISK_APPROVED, at=AT)
    ledger.set_status(iid, S.SUBMITTING, at=AT)
    ledger.set_status(iid, S.SUBMITTED, at=AT, detail="ack")
    assert [r.intent for r in ledger.intents_in(S.SUBMITTED)] == [rec.intent]
    [back] = ledger.intents()
    assert back == rec


def test_fills_round_trip_and_are_labelled_simulated(ledger: PaperLedger) -> None:
    rec = intent()
    iid = rec.intent.intent_id
    ledger.propose([rec], at=AT)
    for st in (S.RISK_APPROVED, S.SUBMITTING, S.SUBMITTED):
        ledger.set_status(iid, st, at=AT)
    f = FillRecord(iid, date(2026, 12, 23), "FILLED", 100, 100.1, 100.0, 10.0, 21.5, 1.0)
    ledger.record_fill(f, S.FILLED, at=AT)
    assert ledger.fills() == [(f, rec)]
    assert ledger.status(iid) is S.FILLED
    insert = (
        "INSERT INTO paper_fills (intent_id, session, status, quantity, price, raw_open,"
        " slippage_bps, costs, factor, simulated, recorded_at)"
        " VALUES (?, ?, 'FILLED', 1, 1, 1, 0, 0, 1, ?, 'x')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):  # one row per session
        ledger.db.read(insert, (iid, "2026-12-23", 1))
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):  # never unlabelled
        ledger.db.read(insert, (iid, "2026-12-24", 0))


def test_new_tables_are_append_only(ledger: PaperLedger) -> None:
    ledger.propose([intent()], at=AT)
    ledger.mark_step(date(2026, 12, 23), "evening", at=AT)
    for table in ("order_intents", "intent_status", "cycle_steps"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.db.read(f"DELETE FROM {table}")  # noqa: S608 - fixed table names


def test_snapshots_and_steps(ledger: PaperLedger) -> None:
    s = Snapshot(date(2026, 12, 23), 1e6, 9e5, 1e5, 120.0, {"tf1": (-120.0, 120.0)}, {"AAA": 100})
    ledger.record_snapshot(s, at=AT)
    assert ledger.snapshots() == [s]
    ledger.mark_step(s.session, "evening.fills", at=AT)
    ledger.mark_step(s.session, "evening.fills", at=AT)  # idempotent
    assert ledger.steps_done(s.session) == {"evening.fills"}
    assert ledger.last_session_with("evening.fills") == s.session
    assert ledger.last_session_with("morning.submit") is None


# --- the fold reproduces the engine --------------------------------------------------


def records_from(
    r: BacktestResult, md: MarketData, rescale_rows: range, schedule: CostSchedule
) -> tuple[list[tuple[FillRecord, IntentRecord]], list[RescaleRecord]]:
    fills: list[tuple[FillRecord, IntentRecord]] = []
    rescales: list[RescaleRecord] = []
    for f in r.fills:
        o = f.order
        i = OrderIntent(
            strategy_id=o.identity.strategy_id,
            strategy_version=o.identity.version,
            strategy_config_hash=o.identity.config_hash,
            symbol=o.symbol,
            side=o.side,
            quantity=o.quantity,
            reference_price=100.0,
            signal_date=o.signal_date.astype("datetime64[D]").item(),
            session=f.session.astype("datetime64[D]").item(),
        )
        rec = IntentRecord(i, o.slippage_bps, tuple(x.value for x in o.exit_reasons))
        costs = SimPortfolio(1.0, schedule).costs_for(f) if f.quantity else 0.0
        fills.append(
            (
                FillRecord(
                    i.intent_id, i.session, f.status.value, f.quantity, f.price,
                    f.raw_open, f.slippage_bps, costs, 1.0,
                ),
                rec,
            )
        )  # fmt: skip
    for t in rescale_rows:
        ratio = split_ratio(md, "AAA", t)
        if ratio is not None:
            day = md.dates[t].astype("datetime64[D]").item()
            rescales.append(RescaleRecord("AAA", day, 0.0, ratio))
    return fills, rescales


@pytest.mark.parametrize("split", [False, True])
def test_fold_reproduces_the_engine(schedule: CostSchedule, split: bool) -> None:
    f = np.ones((12, 2))
    if split:
        f[:5, 0] = 0.2  # 1:5 split at row 5, while AAA is held (bought at row 4)
    md = flat(factor=f)
    r = run_stub(md, schedule, last_row=EXIT_AT)  # still holding at the end
    fills, rescales = records_from(r, md, range(BUY_AT + 2, EXIT_AT + 1), schedule)
    assert (len(rescales) == 1) is split
    pf = fold(1_000_000.0, schedule, fills, rescales)
    assert pf.cash == pytest.approx(r.cash[-1], abs=1e-6)
    assert {s: p.shares for s, p in pf.positions.items()} == pytest.approx(r.open_positions)
    assert pf.costs_paid == pytest.approx(r.costs_paid, abs=1e-9)

    full = run_stub(md, schedule)  # round trip completes
    fills, rescales = records_from(full, md, range(BUY_AT + 2, EXIT_AT + 2), schedule)
    pf = fold(1_000_000.0, schedule, fills, rescales)
    assert pf.positions == {} and len(pf.trades) == len(full.trades) == 1
    assert pf.trades[0].net_pnl == pytest.approx(full.trades[0].net_pnl, abs=1e-6)
    assert pf.cash == pytest.approx(full.cash[-1], abs=1e-6)


def test_split_ratio_is_measured_on_one_panel() -> None:
    """A panel reloaded after a split is back-adjusted: the ratio comes from it alone."""
    before = build(np.full((6, 1), 100.0), ["AAA"])  # adj/raw 1 everywhere
    f = np.ones((6, 1))
    f[:5] = 0.2
    after = build(np.full((6, 1), 100.0), ["AAA"], factor=f)  # 1:5 at row 5
    assert split_ratio(before, "AAA", 5) is None
    assert split_ratio(after, "AAA", 5) == pytest.approx(5.0)
    assert split_ratio(after, "AAA", 4) is None
    assert split_ratio(after, "AAA", 0) is None  # no earlier bar
