"""Benchmarks on the same dates as a run (M8_PLAN §3.3).

1. **Equal-weight buy-and-hold** of the universe on the first session: what
   being in the market earned. Bought at the next open on adjusted prices
   (fractional units, so splits need no rescaling), held to the end, explicit
   costs on both legs, no slippage. A stock whose bars stop keeps its last
   value (a delisting is not marked to zero: this flatters the benchmark).
2. **Random entries, same exits and costs**: on every day a strategy proposes
   k stocks, buy k stocks drawn at random from that day's universe instead,
   with the strategy's own stop distances, entry limits (as a ratio of price),
   exits, slippage and the same allocator. The timing and the count of trades
   stay; only the choice of stock changes. If the real strategy cannot beat
   most random runs, its selection adds nothing over its timing and exits.

Benchmarks are simulated and say nothing about future returns either.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from growalgo.backtest.costs import CostSchedule, order_costs
from growalgo.backtest.engine import BacktestConfig, BacktestResult, run_backtest
from growalgo.domain.trading import Side
from growalgo.strategies.base import (
    EntryCandidate,
    ExitCheck,
    OpenPosition,
    Strategy,
    StrategyIdentity,
)
from growalgo.strategies.common import SharedRules, ffill, universe
from growalgo.strategies.market import MarketData


@dataclass(frozen=True, slots=True)
class BuyAndHold:
    dates: np.ndarray
    equity: np.ndarray  # net of both legs' costs (the exit cost is charged on the last day)
    gross_equity: np.ndarray
    members: int
    costs: float
    simulated: bool = True


def buy_and_hold(  # noqa: PLR0913 - mirrors the run's own settings
    md: MarketData,
    schedule: CostSchedule,
    initial_cash: float,
    rules: SharedRules,
    *,
    first_row: int = 0,
    last_row: int | None = None,
) -> BuyAndHold:
    last = len(md.dates) - 1 if last_row is None else last_row
    if not 0 <= first_row < last < len(md.dates):
        raise ValueError("need first_row < last_row inside the panel")
    members = np.flatnonzero(universe(md, rules)[first_row])
    n = last - first_row + 1
    dates = md.dates[first_row : last + 1]
    if len(members) == 0:
        flat = np.full(n, initial_cash)
        return BuyAndHold(dates, flat, flat.copy(), 0, 0.0)
    buy_row = first_row + 1
    price = md.adj_open[buy_row, members]
    ok = np.isfinite(price) & (price > 0)
    members, price = members[ok], price[ok]
    day = md.dates[buy_row].astype("datetime64[D]").item()
    per_stock = initial_cash / max(len(members), 1)
    buy_cost = order_costs(schedule, Side.BUY, per_stock, day).total
    units = (per_stock - buy_cost) / price  # each stock's buy cost comes out of its share
    cash = initial_cash - len(members) * per_stock
    marks = ffill(md.adj_close[:, members])[first_row : last + 1]
    value = np.full(n, initial_cash)
    value[1:] = cash + (marks[1:] * units).sum(axis=1)
    costs_cum = np.zeros(n)
    costs_cum[1:] = buy_cost * len(members)
    last_day = md.dates[last].astype("datetime64[D]").item()
    sell = sum(
        order_costs(schedule, Side.SELL, float(v), last_day).total for v in marks[-1] * units
    )
    net = value.copy()
    net[-1] -= sell
    costs_cum[-1] += sell
    return BuyAndHold(dates, net, net + costs_cum, len(members), float(costs_cum[-1]))


class RandomEntries(Strategy):
    """Wraps a strategy: same days, same count, random stocks. Built by ``randomised``."""

    def __init__(self, base: Strategy, seed: int) -> None:
        super().__init__(base.config, base.md, base.rules)
        self.base, self.seed = base, seed
        self.identity = StrategyIdentity(
            base.identity.strategy_id,
            base.identity.version,
            f"random-{seed}-{base.identity.config_hash}",
        )
        self.universe = universe(base.md, base.rules)

    def entries(self, t: int) -> list[EntryCandidate]:
        real = self.base.entries(t)
        pool = np.flatnonzero(self.universe[t])
        if not real or len(pool) == 0:
            return []
        rng = np.random.default_rng([self.seed, t])  # independent of call order
        picks = rng.choice(pool, size=min(len(real), len(pool)), replace=False)
        out = []
        for c, j in zip(real, picks, strict=False):
            close = float(self.md.close[t, j])
            limit = None
            if c.max_entry_price is not None:
                limit = close * c.max_entry_price / c.ref_price
            out.append(
                EntryCandidate(
                    self.identity,
                    str(self.md.symbols[j]),
                    self.md.dates[t],
                    float(rng.random()),
                    c.stop_pct,
                    close,
                    float(self.md.volume[t, j]),
                    limit,
                )
            )
        return sorted(out, key=lambda c: (-c.score, c.symbol))

    def check_exit(self, position: OpenPosition, t: int) -> ExitCheck:
        # The base strategy's exit rules work on any stock; the engine sells under
        # the position's own (random-labelled) identity.
        return self.base.check_exit(position, t)


def randomised(base: Strategy, seed: int) -> RandomEntries:
    """A ``RandomEntries`` carrying the base strategy's id and slippage."""
    cls = type(
        f"Random{type(base).__name__}",
        (RandomEntries,),
        {
            "strategy_id": base.strategy_id,
            "slippage_bps_per_side": base.slippage_bps_per_side,
        },
    )
    return cls(base, seed)  # type: ignore[no-any-return]


def random_runs(
    md: MarketData,
    strategies: Sequence[Strategy],
    schedule: CostSchedule,
    config: BacktestConfig,
    seeds: Sequence[int],
) -> list[BacktestResult]:
    return [
        run_backtest(md, [randomised(s, seed) for s in strategies], schedule, config)
        for seed in seeds
    ]


def share_beaten(value: float, random_values: Sequence[float]) -> float:
    """Share of random runs the strategy beat (ties count half)."""
    if not random_values:
        raise ValueError("no random runs")
    r = np.asarray(random_values, dtype=np.float64)
    return float((np.sum(r < value) + 0.5 * np.sum(r == value)) / len(r))
