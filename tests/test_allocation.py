"""Shared allocation across TF-1 and VB-1 (ADR-0012). Synthetic candidates only."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from growalgo.portfolio.allocation import (
    AllocationPolicy,
    Binding,
    Book,
    Decision,
    Holding,
    StrategyBudget,
    allocate,
)
from growalgo.strategies.base import EntryCandidate, StrategyIdentity

ROOT = Path(__file__).resolve().parent.parent
TF = StrategyIdentity("tf1", "1.0.0", "a" * 16)
VB = StrategyIdentity("vb1", "1.0.0", "b" * 16)
DAY = np.datetime64("2026-12-10")
EQUITY = 1_000_000.0  # test value only; no capital amount is assumed anywhere


def policy(**overrides: object) -> AllocationPolicy:
    base: dict[str, object] = {
        "priority": ("tf1", "vb1"),
        "budgets": {"tf1": StrategyBudget(5, 0.5), "vb1": StrategyBudget(5, 0.5)},
    }
    return AllocationPolicy(**{**base, **overrides})  # type: ignore[arg-type]


def cand(  # noqa: PLR0913 - test fixture with keyword options
    sym: str,
    ident: StrategyIdentity = TF,
    *,
    score: float = 1.0,
    price: float = 100.0,
    stop: float = 0.10,
    volume: float = 1e7,
) -> EntryCandidate:
    return EntryCandidate(ident, sym, DAY, score, stop, price, volume)


def decisions(cands: list[EntryCandidate], book: Book | None = None, **kw: object):  # type: ignore[no-untyped-def]
    out = allocate(cands, book or Book(cash=EQUITY), policy(**kw))
    assert len(out) == len(cands)  # every candidate gets exactly one recorded decision
    return {(d.candidate.identity.strategy_id, d.candidate.symbol): d for d in out}


def test_risk_based_size_with_spec_defaults() -> None:
    [d] = allocate([cand("X", stop=0.10)], Book(cash=EQUITY), policy())
    # 0.5 % of 10 lakh = 5,000 at risk / (10 % stop x Rs 100) = 500 shares = Rs 50,000.
    assert (d.decision, d.shares, d.binding) == (Decision.ACCEPTED, 500, Binding.RISK)
    assert d.notional == 50_000 and d.accepted


def test_weight_cap_of_ten_percent_binds_on_tight_stops() -> None:
    [d] = allocate([cand("X", stop=0.01)], Book(cash=EQUITY), policy())
    assert (d.shares, d.binding) == (1_000, Binding.WEIGHT)  # 10 % of equity


def test_limit_orders_are_sized_at_the_limit() -> None:
    """Owner decision F1 (M9_STATUS §5): money caps use the most the order can cost."""
    c = EntryCandidate(VB, "X", DAY, 1.0, 0.01, 100.0, 1e7, 102.0)
    [d] = allocate([c], Book(cash=EQUITY), policy())
    # 10 % of 10 lakh / Rs 102 = 980 shares (980.39), notional at the limit.
    assert (d.shares, d.binding) == (980, Binding.WEIGHT)
    assert d.notional == pytest.approx(980 * 102.0)
    # Risk per trade still uses the stop distance from the close: 0.5 % of 10 lakh
    # / (5 % x Rs 100) = 1,000 shares, so the weight cap binds first.
    wide = EntryCandidate(VB, "Y", DAY, 1.0, 0.05, 100.0, 1e7, 102.0)
    [w] = allocate([wide], Book(cash=EQUITY), policy())
    assert (w.shares, w.binding) == (980, Binding.WEIGHT)
    # A limit below the close never inflates the size.
    low = EntryCandidate(VB, "Z", DAY, 1.0, 0.01, 100.0, 1e7, 98.0)
    [z] = allocate([low], Book(cash=EQUITY), policy())
    assert z.shares == 1_000


def test_overlap_goes_to_the_priority_strategy_and_is_recorded() -> None:
    out = decisions([cand("X", VB, stop=0.05), cand("X", TF, stop=0.05)])
    assert out[("tf1", "X")].accepted
    loser = out[("vb1", "X")]
    assert loser.decision is Decision.OVERLAP_LOWER_PRIORITY and loser.detail == "tf1"


def test_priority_order_is_configurable() -> None:
    out = decisions([cand("X", TF, stop=0.05), cand("X", VB, stop=0.05)], priority=("vb1", "tf1"))
    assert out[("vb1", "X")].accepted
    assert out[("tf1", "X")].decision is Decision.OVERLAP_LOWER_PRIORITY


def test_stock_held_by_one_strategy_is_not_bought_by_the_other() -> None:
    book = Book(cash=900_000, holdings=(Holding("X", "vb1", 1_000, 100.0),))
    out = decisions([cand("X", TF, stop=0.05)], book)
    d = out[("tf1", "X")]
    assert d.decision is Decision.SYMBOL_ALREADY_HELD and d.detail == "vb1"


def test_combined_exposure_to_one_stock_never_exceeds_the_weight_cap() -> None:
    """Both strategies signal X with very tight stops; only one buys, capped at 10 %."""
    out = allocate(
        [cand("X", TF, stop=0.005), cand("X", VB, stop=0.005)], Book(cash=EQUITY), policy()
    )
    bought = sum(d.notional for d in out if d.accepted)
    assert bought <= 0.10 * EQUITY + 1e-9


def test_pending_exit_is_not_re_entered_and_frees_nothing_yet() -> None:
    book = Book(
        cash=800_000,
        holdings=(Holding("X", "tf1", 2_000, 100.0),),
        pending_exits=frozenset({"X"}),
    )
    out = decisions([cand("X", VB, stop=0.05)], book)
    assert out[("vb1", "X")].decision is Decision.PENDING_EXIT
    # Ten holdings, one of them being sold: the slot is not reused at the same open.
    full = Book(
        cash=EQUITY,
        holdings=tuple(Holding(f"H{i}", "tf1" if i < 5 else "vb1", 10, 100.0) for i in range(10)),
        pending_exits=frozenset({"H0"}),
    )
    [d] = allocate([cand("Y", VB, stop=0.05)], full, policy())
    assert d.decision is Decision.MAX_POSITIONS


def test_duplicate_signal_from_one_strategy_is_dropped() -> None:
    out = allocate([cand("X", score=2.0), cand("X", score=1.0)], Book(cash=EQUITY), policy())
    assert [d.decision for d in out] == [Decision.ACCEPTED, Decision.DUPLICATE_SIGNAL]
    assert out[0].candidate.score == 2.0  # the stronger one was kept


def test_global_position_limit_counts_both_strategies() -> None:
    holdings = tuple(Holding(f"H{i}", "tf1" if i < 4 else "vb1", 100, 100.0) for i in range(9))
    book = Book(cash=EQUITY, holdings=holdings)
    out = allocate([cand("X", TF, stop=0.05), cand("Y", VB, stop=0.05)], book, policy())
    assert [d.decision for d in out] == [Decision.ACCEPTED, Decision.MAX_POSITIONS]


def test_strategy_budget_full_lets_the_other_strategy_take_the_stock() -> None:
    holdings = tuple(Holding(f"H{i}", "tf1", 100, 100.0) for i in range(5))
    book = Book(cash=EQUITY, holdings=holdings)
    out = decisions([cand("X", TF, stop=0.05), cand("X", VB, stop=0.05)], book)
    assert out[("tf1", "X")].decision is Decision.STRATEGY_MAX_POSITIONS
    assert out[("vb1", "X")].accepted


def test_strategy_exposure_budget_limits_size() -> None:
    holdings = (Holding("H", "tf1", 4_500, 100.0),)  # Rs 4.5 lakh of a 0.5 x equity budget
    book = Book(cash=EQUITY - 450_000, holdings=holdings)
    [d] = allocate([cand("X", TF, stop=0.01)], book, policy())
    # Budget left: 50 % x 10 lakh - 4.5 lakh = Rs 50,000.
    assert (d.decision, d.binding, d.shares) == (Decision.ACCEPTED, Binding.STRATEGY_BUDGET, 500)


def test_cash_buffer_of_twenty_percent_is_kept() -> None:
    holdings = tuple(Holding(f"H{i}", "tf1" if i < 4 else "vb1", 1_000, 100.0) for i in range(7))
    book = Book(cash=300_000, holdings=holdings)  # equity 10 lakh; 1 lakh spendable
    out = allocate(
        [cand("X", TF, stop=0.01), cand("Y", VB, stop=0.01)],
        book,
        policy(),
    )
    spent = sum(d.notional for d in out if d.accepted)
    assert book.cash - spent >= 0.20 * book.equity - 1e-6
    assert out[1].binding is Binding.CASH


def test_participation_cap_limits_size_to_one_percent_of_volume() -> None:
    [d] = allocate([cand("X", stop=0.05, volume=60_000)], Book(cash=EQUITY), policy())
    assert (d.shares, d.binding) == (600, Binding.PARTICIPATION)


def test_below_minimum_notional_is_skipped_and_recorded() -> None:
    [d] = allocate([cand("X", stop=0.10)], Book(cash=400_000), policy())
    # 0.5 % of 4 lakh = 2,000 / Rs 10 risk per share = 200 shares = Rs 20,000 < 50,000.
    assert d.decision is Decision.BELOW_MIN_NOTIONAL and d.binding is Binding.RISK
    assert d.shares == 200 and d.notional == 20_000


def test_invalid_and_unknown_candidates_are_rejected() -> None:
    bad = cand("X", stop=math.nan)
    alien = cand("Y", StrategyIdentity("mr9", "1.0.0", "c" * 16))
    out = allocate([bad, alien], Book(cash=EQUITY), policy())
    assert {d.decision for d in out} == {Decision.INVALID_CANDIDATE, Decision.UNKNOWN_STRATEGY}


def test_fills_in_priority_then_score_order() -> None:
    cands = [cand("A", VB, score=9.0), cand("B", TF, score=1.0), cand("C", TF, score=5.0)]
    out = allocate(cands, Book(cash=EQUITY), policy())
    assert [d.candidate.symbol for d in out] == ["C", "B", "A"]


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"priority": ()}, "priority"),
        ({"priority": ("tf1", "tf1")}, "priority"),
        ({"priority": ("tf1",)}, "budget"),
        ({"max_weight": 0.0}, "max_weight"),
        ({"risk_per_trade": 1.5}, "risk_per_trade"),
        ({"min_cash_fraction": 1.0}, "min_cash_fraction"),
        ({"min_notional_inr": 0.0}, "min_notional"),
        ({"max_positions": 0}, "max_positions"),
    ],
)
def test_policy_validation(kw: dict[str, object], msg: str) -> None:
    with pytest.raises(ValueError, match=msg):
        policy(**kw)
    with pytest.raises(ValueError, match="max_positions"):
        StrategyBudget(0, 0.5)


def test_repository_policy_matches_the_spec_limits() -> None:
    data = json.loads((ROOT / "config" / "portfolio_allocation.json").read_text())
    p = AllocationPolicy.from_dict(data)
    assert p.priority == ("tf1", "vb1")
    assert (p.max_positions, p.max_weight, p.risk_per_trade) == (10, 0.10, 0.005)
    assert (p.min_cash_fraction, p.min_notional_inr, p.max_participation) == (0.2, 50_000, 0.01)
    assert "capital" not in json.dumps(data).lower()  # no capital amount is assumed
