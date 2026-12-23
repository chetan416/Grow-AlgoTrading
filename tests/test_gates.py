"""Gate report (M8 step 6, T-37). Synthetic data: tests the machinery, not a strategy."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pytest

from growalgo.analytics.validation import Segment
from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.engine import run_backtest
from growalgo.backtest.fills import FillRules
from growalgo.backtest.gates import (
    GateCheck,
    GateReport,
    GateThresholds,
    Verdict,
    evaluate,
    render_markdown,
)
from growalgo.backtest.protocol import Recorder
from growalgo.backtest.trials import HoldoutAlreadyUsedError, RunContext, panel_fingerprint
from growalgo.storage.experiments import TrialRegistry
from growalgo.strategies.market import MarketData
from strategy_fixtures import build, trend
from test_engine import N_SYM, ROOT, RULES
from test_trials import CONFIG, GRID

FIRST_ROW = 150
LENIENT = GateThresholds(dsr_min=0.0, pbo_max=1.0, wfe_min=-1e9, random_seeds=3)


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


def rising_market() -> MarketData:
    cols = [trend(420, 100.0, 0.003, 0.012, seed=40 + i) for i in range(N_SYM)]
    return build(np.column_stack(cols), [f"S{i:02d}" for i in range(N_SYM)], seed=5)


def recorder(tmp_path: Path, md: MarketData) -> Recorder:
    reg = TrialRegistry(tmp_path / "experiments.db")
    return Recorder(reg, RunContext(panel_fingerprint(md), "costs-test", "code-test"))


def run(md: MarketData, rec: Recorder, schedule: CostSchedule, **kw: object) -> GateReport:
    return evaluate(
        md,
        "tf1@1.0.0",
        GRID,
        schedule=schedule,
        config=CONFIG,
        rules=RULES,
        recorder=rec,
        first_row=FIRST_ROW,
        data_label="SYNTHETIC",
        **kw,  # type: ignore[arg-type]
    )


def test_failed_gate_never_spends_the_holdout(tmp_path: Path, schedule: CostSchedule) -> None:
    md = rising_market()
    rec = recorder(tmp_path, md)
    strict = GateThresholds(dsr_min=1.01, random_seeds=2)  # impossible: a probability > 1
    r = run(md, rec, schedule, thresholds=strict, spend_holdout=True)
    assert r.verdict is Verdict.FAIL
    dsr, *_, hold = r.checks
    assert dsr.passed is False
    assert hold.passed is None and "earlier gates failed" in hold.detail
    assert r.holdout is None
    assert isinstance(rec.registry, TrialRegistry)
    assert not rec.registry.holdout_claimed([s.identity for s in GRID[0].build(md)])
    assert r.simulated


def test_full_protocol_with_lenient_thresholds(tmp_path: Path, schedule: CostSchedule) -> None:
    """Lenient thresholds force the holdout path; they are not the approved gates."""
    md = rising_market()
    rec = recorder(tmp_path, md)
    r = run(md, rec, schedule, thresholds=LENIENT, spend_holdout=True)
    names = [c.name for c in r.checks]
    assert names == ["DSR", "PBO", "WFE", "1.5x costs", "Holdout net expectancy"]
    assert r.holdout is not None and r.holdout.segment.name == "holdout"
    assert r.holdout.result.dates[0] == md.dates[r.segments[2].first_row]
    reg = rec.registry
    assert isinstance(reg, TrialRegistry)
    segments = [t["segment"] for t in reg.trials()]
    assert segments.count("discovery") == len(GRID)
    assert segments.count("stress") == LENIENT.wf_folds
    assert segments.count("holdout") == 1
    assert segments.count("benchmark") == LENIENT.random_seeds
    assert r.dsr.n_trials == len(GRID)
    assert r.benchmarks is not None and r.benchmarks.segment == "holdout"
    # one look only: a second evaluation of the same version is refused
    with pytest.raises(HoldoutAlreadyUsedError):
        run(md, rec, schedule, thresholds=LENIENT, spend_holdout=True)
    # ...and the refused attempt still added its discovery trials to N
    assert reg.trial_count("tf1") == 2 * len(GRID)


def test_holdout_is_not_spent_by_default(tmp_path: Path, schedule: CostSchedule) -> None:
    md = rising_market()
    r = run(md, recorder(tmp_path, md), schedule, thresholds=LENIENT)
    assert r.holdout is None and r.checks[-1].passed is None
    assert r.verdict in (Verdict.INCOMPLETE, Verdict.FAIL)
    assert r.benchmarks is not None and r.benchmarks.segment.startswith("test_")


def test_stress_multiplies_slippage_and_charges(schedule: CostSchedule) -> None:
    md = rising_market()
    [s] = GRID[0].build(md)
    normal = run_backtest(md, [s], schedule, CONFIG)
    stress_cfg = type(CONFIG)(CONFIG.initial_cash, CONFIG.policy, FillRules(cost_stress=1.5))
    stressed = run_backtest(md, [s], schedule, stress_cfg)
    assert normal.trades and stressed.trades
    a, b = normal.trades[0], stressed.trades[0]
    assert (a.symbol, a.entry_date) == (b.symbol, b.entry_date)
    assert b.entry_value / a.entry_value > 1.0  # entry price slipped 1.5x further
    per_rupee_a = a.costs / (a.entry_value + a.exit_value)
    per_rupee_b = b.costs / (b.entry_value + b.exit_value)
    assert per_rupee_b == pytest.approx(1.5 * per_rupee_a, rel=0.02)


def test_verdict_logic() -> None:
    def rep(*passed: bool | None) -> Verdict:
        r = object.__new__(GateReport)
        r.checks = [GateCheck(str(i), 0.0, "", p) for i, p in enumerate(passed)]
        return r.verdict

    assert rep(True, True) is Verdict.PASS
    assert rep(True, None) is Verdict.INCOMPLETE
    assert rep(True, False, None) is Verdict.FAIL


def test_report_says_what_it_is(tmp_path: Path, schedule: CostSchedule) -> None:
    md = rising_market()
    r = run(md, recorder(tmp_path, md), schedule, thresholds=LENIENT, spend_holdout=True)
    text = render_markdown(r)
    assert "SIMULATED BACKTEST on SYNTHETIC data" in text
    assert f"**Verdict: {r.verdict.value}**" in text
    assert "Not a forecast and not an authorisation to trade" in text
    assert "## Known biases" in text and "dividends are not credited" in text
    assert "## Unverified cost legs" in text and "brokerage" in text
    assert "(chosen)" in text and "Holdout (the one permitted look)" in text
    assert "Random entries, same exits and costs" in text
    assert isinstance(r.segments[0], Segment)
