"""Tiny synthetic markets for strategy tests (M7). Seeded; no real data."""

from __future__ import annotations

import numpy as np

from growalgo.strategies.market import MarketData

DAY0 = np.datetime64("2020-01-01", "D")


def build(  # noqa: PLR0913 - test fixture with keyword options
    adj_close: np.ndarray,
    symbols: list[str],
    *,
    factor: np.ndarray | None = None,
    volume: np.ndarray | float = 1e6,
    spread: float = 0.01,
    seed: int = 7,
) -> MarketData:
    """Bars from adjusted closes. ``factor`` (default 1) maps raw -> adjusted:
    ``adj = raw x factor``, so ``factor = 0.5`` before an ex-date models a 1:2 split.
    Volume gets 10 % noise so z-scores are defined."""
    adj_close = np.asarray(adj_close, dtype=np.float64)
    t, s = adj_close.shape
    f = np.ones_like(adj_close) if factor is None else factor
    rng = np.random.default_rng(seed)
    vol = np.broadcast_to(np.asarray(volume, dtype=np.float64), (t, s)).copy()
    vol *= 1.0 + 0.1 * rng.standard_normal((t, s))
    adj_open = np.vstack([adj_close[:1], adj_close[:-1]])
    adj_high = np.maximum(adj_open, adj_close) * (1 + spread)
    adj_low = np.minimum(adj_open, adj_close) * (1 - spread)
    raw = {n: a / f for n, a in (("o", adj_open), ("h", adj_high), ("l", adj_low))}
    close = adj_close / f
    volume_raw = vol * f  # adj_volume = raw / factor
    nan = np.isnan(adj_close)
    for a in (raw["o"], raw["h"], raw["l"], volume_raw, adj_open, adj_high, adj_low, vol):
        a[nan] = np.nan
    return MarketData(
        dates=DAY0 + np.arange(t),
        symbols=np.array(symbols),
        open=raw["o"],
        high=raw["h"],
        low=raw["l"],
        close=close,
        volume=volume_raw,
        turnover=close * volume_raw,
        adj_open=adj_open,
        adj_high=adj_high,
        adj_low=adj_low,
        adj_close=adj_close,
        adj_volume=vol,
        ca_review=np.zeros((t, s), dtype=np.bool_),
        surveillance=np.zeros((t, s), dtype=np.bool_),  # clean lists, published daily
    )


def with_cells(md: MarketData, **changes: tuple[tuple[int, int], float | bool]) -> MarketData:
    """Copy of ``md`` with single cells replaced: ``close=((row, col), value)``."""
    fields = {name: getattr(md, name).copy() for name in md.__dataclass_fields__}
    for name, ((r, c), v) in changes.items():
        fields[name][r, c] = v
    return MarketData(**fields)


def trend(n: int, start: float, daily: float, noise: float = 0.0, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    r = daily + noise * rng.standard_normal(n)
    r[0] = 0.0
    return start * np.cumprod(1 + r)


def drop_bar(md: MarketData, row: int, col: int) -> MarketData:
    """The stock has no bar that day: every price and volume field is missing."""
    fields = {name: getattr(md, name).copy() for name in md.__dataclass_fields__}
    for name, a in fields.items():
        if name not in ("dates", "symbols", "ca_review", "surveillance"):
            a[row, col] = np.nan
    return MarketData(**fields)
