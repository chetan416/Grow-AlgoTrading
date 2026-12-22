"""The validation protocol's runs (M8_PLAN §3.4): grid, walk-forward, holdout.

Each function runs backtests on a segment of rows and, when given a registry,
records every run **as it finishes and before anything is chosen from it**.
Strategies compute causal features over the whole panel once; a segment only
limits the rows the engine trades, so a training run never sees its test rows.

Selection inside a training window uses the net Sharpe ratio of the run (a
stated choice; ``None`` counts as worst). The gate report (step 6) combines
these results with the DSR, PBO and cost-stress checks.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

from growalgo.analytics.metrics import returns
from growalgo.analytics.validation import (
    Segment,
    annualised_mean,
    walk_forward_efficiency,
    walk_forward_folds,
)
from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.engine import BacktestConfig, BacktestResult, run_backtest
from growalgo.backtest.summary import RunSummary, summarize
from growalgo.backtest.trials import RunContext, TrialSink
from growalgo.strategies.base import Strategy
from growalgo.strategies.market import MarketData

WF = "walk_forward"


@dataclass(frozen=True)
class Trial:
    """One parameter set: a label, its parameters, and how to build its strategies."""

    label: str
    params: Mapping[str, object]
    build: Callable[[MarketData], list[Strategy]]


@dataclass(frozen=True)
class TrialRun:
    trial: Trial
    segment: Segment
    result: BacktestResult
    summary: RunSummary
    trial_id: int | None  # registry row, when recorded

    @property
    def daily_returns(self) -> np.ndarray:
        return returns(self.result.equity)


@dataclass(frozen=True)
class Recorder:
    registry: TrialSink
    context: RunContext


def _run(  # noqa: PLR0913 - one registered run
    md: MarketData,
    strategies: Sequence[Strategy],
    trial: Trial,
    segment: Segment,
    *,
    schedule: CostSchedule,
    config: BacktestConfig,
    recorder: Recorder | None,
    kind: str,
) -> TrialRun:
    cfg = replace(config, first_row=segment.first_row, last_row=segment.last_row)
    result = run_backtest(md, strategies, schedule, cfg)
    summary = summarize(result, ruin_paths=0)
    trial_id = None
    if recorder is not None:
        trial_id = recorder.registry.record(
            identities=result.strategies,
            params=trial.params,
            segment=kind,
            dates=(summary.first_date, summary.last_date),
            context=recorder.context,
            metrics=summary,
            note=f"{trial.label} on {segment.name}",
        )
    return TrialRun(trial, segment, result, summary, trial_id)


def run_grid(  # noqa: PLR0913
    md: MarketData,
    trials: Sequence[Trial],
    segment: Segment,
    *,
    schedule: CostSchedule,
    config: BacktestConfig,
    recorder: Recorder | None = None,
    kind: str = "discovery",
) -> list[TrialRun]:
    """Every trial on one segment (discovery: the whole approved grid)."""
    return [
        _run(
            md,
            t.build(md),
            t,
            segment,
            schedule=schedule,
            config=config,
            recorder=recorder,
            kind=kind,
        )
        for t in trials
    ]


def returns_matrix(runs: Sequence[TrialRun]) -> np.ndarray:
    """Periods x trials, for PBO. All runs must cover the same rows."""
    if len({(r.segment.first_row, r.segment.last_row) for r in runs}) != 1:
        raise ValueError("runs cover different rows")
    return np.column_stack([r.daily_returns for r in runs])


def _score(run: TrialRun) -> float:
    s = run.summary.net.sharpe
    return -np.inf if s is None else s


@dataclass(frozen=True)
class Fold:
    train: Segment
    test: Segment
    chosen: str  # label of the trial selected on the training window
    in_sample: float  # annualised mean daily net return, training window
    out_of_sample: float  # same, test window
    test_run: TrialRun


@dataclass(frozen=True)
class WalkForward:
    folds: list[Fold]
    wfe: float | None

    @property
    def oos_returns(self) -> np.ndarray:
        """Test-window daily returns, folds stitched in order (each starts flat)."""
        return np.concatenate([f.test_run.daily_returns for f in self.folds])


def walk_forward(  # noqa: PLR0913
    md: MarketData,
    trials: Sequence[Trial],
    segment: Segment,
    *,
    train_start: int,
    schedule: CostSchedule,
    config: BacktestConfig,
    recorder: Recorder | None = None,
    n_folds: int = 3,
) -> WalkForward:
    """Anchored walk-forward: on each fold choose the best trial on the training
    window, then run that trial alone on the next test window."""
    built = [(t, t.build(md)) for t in trials]
    folds = []
    for train, test in walk_forward_folds(train_start, segment, n_folds):
        runs = [
            _run(md, s, t, train, schedule=schedule, config=config, recorder=recorder, kind=WF)
            for t, s in built
        ]
        best = max(runs, key=_score)
        strategies = next(s for t, s in built if t is best.trial)
        oos = _run(
            md,
            strategies,
            best.trial,
            test,
            schedule=schedule,
            config=config,
            recorder=recorder,
            kind=WF,
        )
        folds.append(
            Fold(
                train,
                test,
                best.trial.label,
                annualised_mean(best.daily_returns),
                annualised_mean(oos.daily_returns),
                oos,
            )
        )
    wfe = walk_forward_efficiency([f.in_sample for f in folds], [f.out_of_sample for f in folds])
    return WalkForward(folds, wfe)


def run_holdout(  # noqa: PLR0913
    md: MarketData,
    trial: Trial,
    segment: Segment,
    *,
    schedule: CostSchedule,
    config: BacktestConfig,
    recorder: Recorder,
) -> TrialRun:
    """The single permitted look at the holdout. The claim is written first, so a
    crash or a disappointing result does not earn a second look."""
    if segment.name != "holdout":
        raise ValueError("run_holdout is only for the holdout segment")
    strategies = trial.build(md)
    recorder.registry.claim_holdout([s.identity for s in strategies], recorder.context)
    return _run(
        md,
        strategies,
        trial,
        segment,
        schedule=schedule,
        config=config,
        recorder=recorder,
        kind="holdout",
    )
