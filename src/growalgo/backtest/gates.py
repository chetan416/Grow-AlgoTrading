"""Gate report: the validation protocol end to end for one strategy (M8_PLAN §3.4, T-37).

Order, each step recorded in the trial registry before the next one looks at it:

1. **Split** the tradable rows 50/30/20 in time order (D5).
2. **Discovery**: every point of the approved grid on the first 50 %.
   - PBO by CSCV over the grid's daily returns.
   - DSR of the best trial (net Sharpe), with N = every registered discovery
     trial of the strategy, all versions.
3. **Walk-forward** on the next 30 %: WFE.
4. **Cost stress**: the walk-forward test windows again, with slippage *and*
   every explicit charge multiplied by 1.5. Must stay net positive.
5. **Holdout** (last 20 %): only if steps 2-4 passed **and** the caller explicitly
   spends it. Parameters re-selected on discovery plus walk-forward, then the
   one permitted look; net expectancy per trade must be positive.

Verdict: FAIL if any gate fails; PASS only if every gate, including the holdout,
passed; otherwise INCOMPLETE. A PASS is evidence that the result is unlikely to
be luck or overfitting *on this data*. It is not a forecast, and it does not
authorise paper or live trading (CLAUDE.md §7.9: paper validation, independent
risk checks and human approval follow).

Benchmarks (equal-weight buy-and-hold; random entries with the same exits and
costs) are reported on the last segment that was run. They are context, not gates.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

import numpy as np

from growalgo.analytics.validation import (
    DeflatedSharpe,
    PBOResult,
    Segment,
    chronological_split,
    deflated_sharpe,
    moments,
    pbo_cscv,
)
from growalgo.backtest.benchmarks import buy_and_hold, random_runs, share_beaten
from growalgo.backtest.costs import CostSchedule
from growalgo.backtest.engine import BacktestConfig
from growalgo.backtest.protocol import (
    Recorder,
    Trial,
    TrialRun,
    WalkForward,
    returns_matrix,
    run_grid,
    run_holdout,
    walk_forward,
)
from growalgo.strategies.common import SharedRules
from growalgo.strategies.market import MarketData


@dataclass(frozen=True, slots=True)
class GateThresholds:
    """Approved in the strategy specs and M8 plan (D5). Changing one is an owner decision."""

    dsr_min: float = 0.95
    pbo_max: float = 0.25
    wfe_min: float = 0.5
    cost_stress: float = 1.5
    pbo_blocks: int = 16
    wf_folds: int = 3
    random_seeds: int = 20


class Verdict(StrEnum):
    PASS = "PASS"  # noqa: S105 - a verdict, not a password
    FAIL = "FAIL"
    INCOMPLETE = "INCOMPLETE"


@dataclass(frozen=True, slots=True)
class GateCheck:
    name: str
    value: float | None
    rule: str
    passed: bool | None  # None: not run
    detail: str = ""


@dataclass(frozen=True)
class Benchmarks:
    segment: str
    strategy_net_return: float
    buy_and_hold_net_return: float
    random_net_returns: list[float]
    share_of_random_beaten: float


@dataclass
class GateReport:
    evaluation: str
    data_label: str  # e.g. "SYNTHETIC" or the data source; shown at the top
    dataset_fingerprint: str
    cost_version: str
    code_version: str
    segments: tuple[Segment, Segment, Segment]
    dates: dict[str, tuple[str, str]]
    discovery: list[TrialRun]
    chosen: str
    dsr: DeflatedSharpe
    pbo: PBOResult | None
    walk: WalkForward
    stressed: list[TrialRun]
    holdout: TrialRun | None
    checks: list[GateCheck]
    benchmarks: Benchmarks | None
    known_biases: list[str] = field(default_factory=list)
    unverified_costs: dict[str, str] = field(default_factory=dict)
    risk_applied: bool = False  # the M9 gateway decided every order (BacktestConfig.risk)
    simulated: bool = True

    @property
    def verdict(self) -> Verdict:
        if any(c.passed is False for c in self.checks):
            return Verdict.FAIL
        if all(c.passed for c in self.checks):
            return Verdict.PASS
        return Verdict.INCOMPLETE


def _net_return(run: TrialRun) -> float:
    return float(run.result.equity[-1] / run.result.initial_cash - 1.0)


def evaluate(  # noqa: PLR0913 - the protocol is one sequence by design
    md: MarketData,
    name: str,
    trials: Sequence[Trial],
    *,
    schedule: CostSchedule,
    config: BacktestConfig,
    rules: SharedRules,
    recorder: Recorder,
    first_row: int,
    data_label: str,
    thresholds: GateThresholds = GateThresholds(),
    spend_holdout: bool = False,
) -> GateReport:
    if not trials:
        raise ValueError("no trials to evaluate")
    th = thresholds
    disc, wf, hold = chronological_split(first_row, len(md.dates) - 1)
    segs = (disc, wf, hold)

    # 2. discovery
    runs = run_grid(md, trials, disc, schedule=schedule, config=config, recorder=recorder)
    sharpes = [moments(r.daily_returns).sharpe for r in runs]
    best = runs[int(np.argmax(sharpes))]
    ids = {i.strategy_id for r in runs for i in r.result.strategies}
    n_trials = max(len(runs), *(recorder.registry.trial_count(sid) for sid in ids))
    var = float(np.var(sharpes, ddof=1)) if len(sharpes) > 1 else 0.0
    dsr = deflated_sharpe(best.daily_returns, n_trials, var)
    pbo = pbo_cscv(returns_matrix(runs), th.pbo_blocks) if len(runs) > 1 else None

    # 3. walk-forward
    walk = walk_forward(
        md,
        trials,
        wf,
        train_start=disc.first_row,
        schedule=schedule,
        config=config,
        recorder=recorder,
        n_folds=th.wf_folds,
    )

    # 4. cost stress on the walk-forward test windows
    stressed_cfg = replace(
        config, fill_rules=replace(config.fill_rules, cost_stress=th.cost_stress)
    )
    by_label = {t.label: t for t in trials}
    stressed = [
        run_grid(
            md,
            [by_label[f.chosen]],
            f.test,
            schedule=schedule,
            config=stressed_cfg,
            recorder=recorder,
            kind="stress",
        )[0]
        for f in walk.folds
    ]
    stress_pnl = sum(float(r.result.equity[-1] - r.result.initial_cash) for r in stressed)

    checks = [
        GateCheck(
            "DSR",
            dsr.dsr,
            f">= {th.dsr_min}",
            dsr.dsr >= th.dsr_min,
            f"best of {len(runs)} on discovery; N = {n_trials} registered trials",
        ),
        GateCheck(
            "PBO",
            None if pbo is None else pbo.pbo,
            f"<= {th.pbo_max}",
            None if pbo is None else pbo.pbo <= th.pbo_max,
            "one trial: no selection to test" if pbo is None else f"{pbo.splits} CSCV splits",
        ),
        GateCheck(
            "WFE",
            walk.wfe,
            f">= {th.wfe_min}",
            walk.wfe is not None and walk.wfe >= th.wfe_min,
            "undefined: in-sample return not positive" if walk.wfe is None else "",
        ),
        GateCheck(
            f"{th.cost_stress}x costs",
            stress_pnl,
            "> 0 net P&L",
            stress_pnl > 0,
            "walk-forward test windows, slippage and charges stressed",
        ),
    ]
    pre_ok = all(c.passed is not False for c in checks)

    # 5. holdout
    holdout = None
    if spend_holdout and pre_ok:
        selection = Segment("selection", disc.first_row, wf.last_row)
        sel = run_grid(
            md,
            trials,
            selection,
            schedule=schedule,
            config=config,
            recorder=recorder,
            kind="walk_forward",
        )
        pick = max(sel, key=lambda r: moments(r.daily_returns).sharpe)
        holdout = run_holdout(
            md, pick.trial, hold, schedule=schedule, config=config, recorder=recorder
        )
        exp = holdout.summary.trades_net.expectancy
        checks.append(
            GateCheck(
                "Holdout net expectancy",
                exp,
                "> 0 per trade",
                exp is not None and exp > 0,
                f"{pick.trial.label}; {holdout.summary.trades_net.count} closed trades",
            )
        )
    else:
        why = "earlier gates failed" if not pre_ok else "not spent (spend_holdout=False)"
        checks.append(GateCheck("Holdout net expectancy", None, "> 0 per trade", None, why))

    # benchmarks on the last segment that was run
    last = holdout if holdout is not None else walk.folds[-1].test_run
    bench = _benchmarks(
        md,
        last,
        schedule=schedule,
        config=config,
        rules=rules,
        recorder=recorder,
        seeds=th.random_seeds,
    )

    return GateReport(
        evaluation=name,
        data_label=data_label,
        dataset_fingerprint=recorder.context.dataset_fingerprint,
        cost_version=recorder.context.cost_version,
        code_version=recorder.context.code_version,
        segments=segs,
        dates={s.name: (str(md.dates[s.first_row]), str(md.dates[s.last_row])) for s in segs},
        discovery=runs,
        chosen=best.trial.label,
        dsr=dsr,
        pbo=pbo,
        walk=walk,
        stressed=stressed,
        holdout=holdout,
        checks=checks,
        benchmarks=bench,
        known_biases=list(best.result.known_biases),
        unverified_costs=dict(best.result.unverified_costs),
        risk_applied=config.risk is not None,
    )


def _benchmarks(  # noqa: PLR0913
    md: MarketData,
    run: TrialRun,
    *,
    schedule: CostSchedule,
    config: BacktestConfig,
    rules: SharedRules,
    recorder: Recorder,
    seeds: int,
) -> Benchmarks:
    seg = run.segment
    bh = buy_and_hold(
        md, schedule, config.initial_cash, rules, first_row=seg.first_row, last_row=seg.last_row
    )
    cfg = replace(config, first_row=seg.first_row, last_row=seg.last_row)
    randoms = random_runs(md, run.trial.build(md), schedule, cfg, seeds=list(range(seeds)))
    values = []
    for seed, r in enumerate(randoms):
        values.append(float(r.equity[-1] / r.initial_cash - 1.0))
        recorder.registry.record(
            identities=r.strategies,
            params={**run.trial.params, "random_seed": seed},
            segment="benchmark",
            dates=(str(r.dates[0]), str(r.dates[-1])),
            context=recorder.context,
            metrics={"net_return": values[-1], "trades": len(r.trades)},
            seed=seed,
            note=f"random entries for {run.trial.label} on {seg.name}",
        )
    mine = _net_return(run)
    return Benchmarks(
        seg.name,
        mine,
        float(bh.equity[-1] / bh.equity[0] - 1.0),
        values,
        share_beaten(mine, values),
    )


# --- rendering -------------------------------------------------------------------------


def _f(x: float | None, pct: bool = False, digits: int = 3) -> str:
    if x is None:
        return "undefined"
    return f"{x:.1%}" if pct else f"{x:.{digits}f}"


def _risk_section(r: GateReport) -> list[str]:
    out = ["", "## Risk gateway (M9)", ""]
    if not r.risk_applied:
        return [*out, "- Not applied: orders were limited by the allocator only (M8 behaviour)."]
    runs = [run for run in r.discovery if run.trial.label == r.chosen]
    runs += [f.test_run for f in r.walk.folds]
    runs += [r.holdout] if r.holdout is not None else []
    out += [
        "Every order passed the same gateway paper and live orders will use. Counts are"
        " information about how often each limit bound, not a target to tune.",
        "",
        "| Run | Approved | Rejected | Rejections by rule | Lockouts entered"
        " | Sessions at reduced size |",
        "|---|---|---|---|---|---|",
    ]
    for run in runs:
        led = run.result.risk
        if led is None:
            continue
        rules = ", ".join(f"{k} {v}" for k, v in led.rejections_by_rule.most_common()) or "none"
        locks = ", ".join(f"{k} {v}" for k, v in sorted(led.lockouts_entered().items())) or "none"
        out.append(
            f"| {run.trial.label} on {run.segment.name} | {led.approved} | {led.rejected_total}"
            f" | {rules} | {locks} | {len(led.size_factors)} of {len(run.result.dates)} |"
        )
    return out


def render_markdown(r: GateReport) -> str:
    out = [
        f"# Gate report: {r.evaluation}",
        "",
        f"> **SIMULATED BACKTEST on {r.data_label} data.** Not a forecast and not an"
        " authorisation to trade. Every figure is net of modelled costs unless marked gross.",
        "",
        f"**Verdict: {r.verdict.value}**",
        "",
        f"- Dataset fingerprint `{r.dataset_fingerprint}`, cost table `{r.cost_version}`,"
        f" code `{r.code_version}`",
    ]
    out += [f"- {name}: {a} to {b}" for name, (a, b) in r.dates.items()]
    out += ["", "## Gates", "", "| Gate | Value | Rule | Result | Note |", "|---|---|---|---|---|"]
    for c in r.checks:
        res = "not run" if c.passed is None else ("pass" if c.passed else "**fail**")
        out.append(f"| {c.name} | {_f(c.value)} | {c.rule} | {res} | {c.detail} |")
    out += [
        "",
        "## Discovery grid",
        "",
        f"DSR inputs: per-period Sharpe {_f(r.dsr.sharpe, digits=4)}, expected best of"
        f" {r.dsr.n_trials} by luck {_f(r.dsr.benchmark, digits=4)},"
        f" skew {_f(r.dsr.skew, digits=2)},"
        f" raw kurtosis {_f(r.dsr.kurtosis, digits=2)}, {r.dsr.observations} days.",
        "",
        "| Trial | Net return | Gross return | Net Sharpe | Max DD | Trades | Win rate"
        " | Payoff | Expectancy (₹) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for run in r.discovery:
        s = run.summary
        mark = " (chosen)" if run.trial.label == r.chosen else ""
        out.append(
            f"| {run.trial.label}{mark} | {_f(s.net.total_return, True)}"
            f" | {_f(s.gross.total_return, True)} | {_f(s.net.sharpe, digits=2)}"
            f" | {_f(s.net.max_drawdown, True)} | {s.trades_net.count}"
            f" | {_f(s.trades_net.win_rate, True)} | {_f(s.trades_net.payoff_ratio, digits=2)}"
            f" | {_f(s.trades_net.expectancy, digits=0)} |"
        )
    out += [
        "",
        "## Walk-forward",
        "",
        "| Train | Test | Chosen | In-sample (ann.) | Out-of-sample (ann.) |",
        "|---|---|---|---|---|",
    ]
    for f in r.walk.folds:
        out.append(
            f"| rows {f.train.first_row} to {f.train.last_row} | rows {f.test.first_row} to "
            f"{f.test.last_row} | {f.chosen} | {_f(f.in_sample, True)}"
            f" | {_f(f.out_of_sample, True)} |"
        )
    if r.holdout is not None:
        s = r.holdout.summary
        out += [
            "",
            "## Holdout (the one permitted look)",
            "",
            f"- {r.holdout.trial.label}: net {_f(s.net.total_return, True)},"
            f" gross {_f(s.gross.total_return, True)}, max drawdown"
            f" {_f(s.net.max_drawdown, True)}, {s.trades_net.count} closed trades,"
            f" {s.open_positions} open at the end, costs ₹{s.costs_paid:,.0f}",
        ]
    if r.benchmarks is not None:
        b = r.benchmarks
        out += [
            "",
            f"## Benchmarks ({b.segment})",
            "",
            f"- Strategy net return {_f(b.strategy_net_return, True)}",
            f"- Equal-weight buy-and-hold {_f(b.buy_and_hold_net_return, True)}",
            f"- Random entries, same exits and costs: median"
            f" {_f(float(np.median(b.random_net_returns)), True)} over"
            f" {len(b.random_net_returns)} seeds; the strategy beat"
            f" {_f(b.share_of_random_beaten, True)} of them",
        ]
    out += _risk_section(r)
    out += ["", "## Known biases", ""]
    out += [f"- {x}" for x in r.known_biases] or ["- none recorded"]
    out += ["", "## Unverified cost legs", ""]
    out += [f"- `{k}`: {v}" for k, v in sorted(r.unverified_costs.items())] or ["- none"]
    out += [
        "",
        "## What this report does not show",
        "",
        "- Future performance. Market regimes change; a pass is evidence about the past only.",
        "- Paper-trading or live fills. Simulated fills are not broker fills.",
        "- Approval to trade. Promotion needs paper validation, the independent risk"
        " engine and the owner's authorisation (CLAUDE.md §7.9).",
        "",
    ]
    return "\n".join(out)
