"""Trial registry and protocol runs (M8 step 5). Synthetic data only."""

from __future__ import annotations

import dataclasses
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from growalgo.analytics.validation import chronological_split, pbo_cscv
from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.engine import BacktestConfig
from growalgo.backtest.protocol import (
    Recorder,
    Trial,
    returns_matrix,
    run_grid,
    run_holdout,
    walk_forward,
)
from growalgo.backtest.trials import (
    HoldoutAlreadyUsedError,
    RunContext,
    evaluation_set,
    panel_fingerprint,
)
from growalgo.portfolio.allocation import AllocationPolicy, StrategyBudget
from growalgo.storage.experiments import TrialRegistry, code_version
from growalgo.strategies.base import Strategy, StrategyIdentity
from growalgo.strategies.market import MarketData
from growalgo.strategies.tf1 import K_STOP_GRID, N_GRID, TF1, TF1Config, TF1Params
from test_engine import ROOT, RULES, random_market

CTX = RunContext("fp-test", "costs-test", "code-test")
TF = StrategyIdentity("tf1", "1.0.0", "abc")


@pytest.fixture(scope="module")
def schedule() -> CostSchedule:
    s, _ = CostSchedule.load(ROOT / "config" / "costs" / "nse_cash_delivery.json")
    early = s.periods[0].model_copy(update={"effective_from": date(2000, 1, 1)})
    return s.model_copy(update={"periods": [early]})


@pytest.fixture
def registry(tmp_path: Path) -> TrialRegistry:
    return TrialRegistry(tmp_path / "experiments.db")


def record(reg: TrialRegistry, ids: list[StrategyIdentity], segment: str = "discovery") -> int:
    return reg.record(
        identities=ids,
        params={"n": 20},
        segment=segment,
        dates=("2020-01-01", "2020-12-31"),
        context=CTX,
        metrics={"sharpe": 1.0},
    )


# --- registry ------------------------------------------------------------------------


def test_trials_are_append_only(registry: TrialRegistry) -> None:
    tid = record(registry, [TF])
    conn = sqlite3.connect(registry.path)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE trials SET metrics = '{}' WHERE trial_id = ?", (tid,))
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM trials")
    with pytest.raises(sqlite3.IntegrityError):  # simulated rows only
        conn.execute(
            "INSERT INTO trials (recorded_at, evaluation_set, identities, params, segment,"
            " first_date, last_date, dataset_fingerprint, cost_version, code_version, metrics,"
            " run_kind, simulated) VALUES ('t','s','[]','{}','discovery','a','b','f','c','v',"
            "'{}','LIVE',0)"
        )
    [row] = registry.trials()
    assert row["run_kind"] == "BACKTEST" and row["simulated"] == 1
    assert row["evaluation_set"] == "tf1@1.0.0" and row["dataset_fingerprint"] == "fp-test"


def test_trial_count_spans_versions_and_ignores_holdout(registry: TrialRegistry) -> None:
    v2 = dataclasses.replace(TF, version="1.1.0")
    vb = StrategyIdentity("vb1", "1.0.0", "x")
    record(registry, [TF])
    record(registry, [TF])
    record(registry, [v2])  # a new version does not reset the count
    record(registry, [TF, vb])  # a combined run counts for both
    record(registry, [TF], "holdout")
    assert registry.trial_count("tf1") == 4
    assert registry.trial_count("vb1") == 1
    assert registry.trial_count("tf1", ("discovery", "walk_forward", "holdout")) == 5
    with pytest.raises(ValueError, match="segment"):
        record(registry, [TF], "live")


def test_holdout_is_claimed_once_per_version_and_survives_reopening(tmp_path: Path) -> None:
    path = tmp_path / "experiments.db"
    reg = TrialRegistry(path)
    assert not reg.holdout_claimed([TF])
    assert reg.claim_holdout([TF], CTX) == "tf1@1.0.0"
    with pytest.raises(HoldoutAlreadyUsedError, match="new strategy version"):
        reg.claim_holdout([TF], CTX)
    reg.close()
    again = TrialRegistry(path)
    with pytest.raises(HoldoutAlreadyUsedError):
        again.claim_holdout([TF], CTX)
    again.claim_holdout([dataclasses.replace(TF, version="1.1.0")], CTX)  # new version: allowed
    with pytest.raises(sqlite3.DatabaseError, match="permanent"):
        sqlite3.connect(path).execute("DELETE FROM holdout_claims")


def test_evaluation_set_is_order_independent() -> None:
    vb = StrategyIdentity("vb1", "1.0.0", "x")
    assert evaluation_set([vb, TF]) == evaluation_set([TF, vb]) == "tf1@1.0.0+vb1@1.0.0"


def test_fingerprint_changes_with_any_value() -> None:
    md = random_market()
    fields = {k: getattr(md, k).copy() for k in md.__dataclass_fields__}
    fields["close"][100, 3] += 0.01
    assert panel_fingerprint(md) == panel_fingerprint(random_market())
    assert panel_fingerprint(md) != panel_fingerprint(MarketData(**fields))


def test_code_version_reports_the_commit() -> None:
    v = code_version(ROOT)
    assert v != "unknown" and len(v.split("-")[0]) == 12
    assert code_version(Path("/")) == "unknown"


# --- protocol on a synthetic market --------------------------------------------------


def tf1_trial(n: int, k: float) -> Trial:
    def build(md: MarketData) -> list[Strategy]:
        cfg = TF1Config(version="1.0.0", params=TF1Params(n_breakout=n, k_stop=k))
        return [TF1(cfg, md, RULES)]

    return Trial(f"tf1 n={n} k={k}", {"n_breakout": n, "k_stop": k}, build)


GRID = [tf1_trial(n, k) for n in N_GRID[:2] for k in K_STOP_GRID]  # 6 points, fast
CONFIG = BacktestConfig(
    2_000_000.0,
    AllocationPolicy(priority=("tf1",), budgets={"tf1": StrategyBudget(5, 0.5)}),
)


def test_grid_walk_forward_and_holdout(schedule: CostSchedule, registry: TrialRegistry) -> None:
    md = random_market()
    rec = Recorder(registry, RunContext(panel_fingerprint(md), "costs-v", "code-v"))
    disc, wf, hold = chronological_split(150, len(md.dates) - 1)

    runs = run_grid(md, GRID, disc, schedule=schedule, config=CONFIG, recorder=rec)
    assert len(runs) == 6 and all(r.trial_id is not None for r in runs)
    assert registry.trial_count("tf1") == 6
    m = returns_matrix(runs)
    assert m.shape == (disc.rows - 1, 6)
    assert 0.0 <= pbo_cscv(m, blocks=4).pbo <= 1.0

    w = walk_forward(
        md,
        GRID,
        wf,
        train_start=disc.first_row,
        schedule=schedule,
        config=CONFIG,
        recorder=rec,
        n_folds=2,
    )
    assert len(w.folds) == 2
    for f in w.folds:
        assert f.chosen in {t.label for t in GRID}
        assert f.train.last_row < f.test.first_row
        assert f.test_run.result.dates[0] == md.dates[f.test.first_row]
    assert len(w.oos_returns) == sum(f.test.rows - 1 for f in w.folds)
    # every training run of every fold, plus one test run per fold, is registered
    assert registry.trial_count("tf1", ("walk_forward",)) == 2 * 6 + 2

    best = GRID[0]
    h = run_holdout(md, best, hold, schedule=schedule, config=CONFIG, recorder=rec)
    assert h.result.dates[0] == md.dates[hold.first_row]
    with pytest.raises(HoldoutAlreadyUsedError):
        run_holdout(md, best, hold, schedule=schedule, config=CONFIG, recorder=rec)
    with pytest.raises(ValueError, match="holdout segment"):
        run_holdout(md, GRID[1], wf, schedule=schedule, config=CONFIG, recorder=rec)
    assert [r["segment"] for r in registry.trials()].count("holdout") == 1


def test_identical_inputs_give_identical_trade_logs(schedule: CostSchedule) -> None:
    """Acceptance criterion 8: same inputs and seed -> byte-identical trade logs."""
    md = random_market()
    seg = chronological_split(150, len(md.dates) - 1)[0]
    a = run_grid(md, GRID[:1], seg, schedule=schedule, config=CONFIG)[0]
    b = run_grid(random_market(), GRID[:1], seg, schedule=schedule, config=CONFIG)[0]
    log_a = repr([dataclasses.astuple(t) for t in a.result.trades]).encode()
    log_b = repr([dataclasses.astuple(t) for t in b.result.trades]).encode()
    assert log_a == log_b and np.array_equal(a.result.equity, b.result.equity)
