"""The market panel every strategy reads: dates x symbols matrices, raw and adjusted.

Built once per run from ``HistoryReader.adjusted_bars`` rows (EQ series only,
STRATEGY_SPECIFICATIONS §1.1). Strategies never see rows, only these matrices,
so the same code runs in backtest (M8) and paper trading (M10).

Rule of use (STRATEGY_SPECIFICATIONS §1.5, ADR-0011 §3):

- ``adj_*`` for features, signals, returns and stops expressed as percentages.
- raw ``open/high/low/close``, ``volume`` and ``turnover`` for price filters,
  fill prices, rupee sizing and liquidity.

A missing (date, symbol) cell is NaN: the stock had no EQ bar that day.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

F64 = NDArray[np.float64]
BOOL = NDArray[np.bool_]


@dataclass(frozen=True, slots=True)
class MarketData:
    dates: NDArray[np.datetime64]  # sorted, unique, datetime64[D]
    symbols: NDArray[np.str_]  # sorted, unique
    open: F64
    high: F64
    low: F64
    close: F64
    volume: F64
    turnover: F64  # raw rupees
    adj_open: F64
    adj_high: F64
    adj_low: F64
    adj_close: F64
    adj_volume: F64
    ca_review: BOOL  # bar affected by a corporate action held for owner review
    # True = on an exchange surveillance list, or status unknown (ADR-0013).
    # None = no point-in-time lists loaded (backtests over history; a known bias).
    surveillance: BOOL | None = None

    def __post_init__(self) -> None:
        shape = (len(self.dates), len(self.symbols))
        for name in _FIELDS:
            if getattr(self, name).shape != shape:
                raise ValueError(f"{name}: expected shape {shape}")
        if self.surveillance is not None and self.surveillance.shape != shape:
            raise ValueError(f"surveillance: expected shape {shape}")
        if len(self.dates) > 1 and not bool(np.all(self.dates[1:] > self.dates[:-1])):
            raise ValueError("dates must be sorted and unique")
        if len(self.symbols) > 1 and not bool(np.all(self.symbols[1:] > self.symbols[:-1])):
            raise ValueError("symbols must be sorted and unique")

    @property
    def present(self) -> BOOL:
        """True where the stock has an EQ bar that day."""
        out: BOOL = ~np.isnan(self.close)
        return out

    def symbol_index(self, symbol: str) -> int:
        i = int(np.searchsorted(self.symbols, symbol))
        if i >= len(self.symbols) or self.symbols[i] != symbol:
            raise KeyError(symbol)
        return i

    def date_index(self, day: np.datetime64 | str) -> int:
        d = np.datetime64(day, "D")
        i = int(np.searchsorted(self.dates, d))
        if i >= len(self.dates) or self.dates[i] != d:
            raise KeyError(str(d))
        return i

    def truncate(self, last_row: int) -> MarketData:
        """Rows ``0 .. last_row`` only: what was known at the close of that day."""
        s = slice(0, last_row + 1)
        return MarketData(
            dates=self.dates[s],
            symbols=self.symbols,
            open=self.open[s],
            high=self.high[s],
            low=self.low[s],
            close=self.close[s],
            volume=self.volume[s],
            turnover=self.turnover[s],
            adj_open=self.adj_open[s],
            adj_high=self.adj_high[s],
            adj_low=self.adj_low[s],
            adj_close=self.adj_close[s],
            adj_volume=self.adj_volume[s],
            ca_review=self.ca_review[s],
            surveillance=None if self.surveillance is None else self.surveillance[s],
        )


_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "turnover",
    "adj_open",
    "adj_high",
    "adj_low",
    "adj_close",
    "adj_volume",
    "ca_review",
)


def market_data_from_columns(columns: Mapping[str, ArrayLike]) -> MarketData:
    """Long rows (one per date, symbol, series) -> a MarketData of EQ bars.

    ``columns`` holds equal-length arrays named as in ``ADJUSTED_SCHEMA``:
    ``trade_date, symbol, series``, the raw and ``adj_`` prices, ``volume``,
    ``turnover_inr``, ``adj_volume`` and ``ca_review``. Non-EQ rows are dropped.
    """
    series = np.asarray(columns["series"], dtype=np.str_)
    keep = series == "EQ"
    s = np.asarray(columns["symbol"], dtype=np.str_)[keep]
    symbols, si = np.unique(s, return_inverse=True)
    kept = {k: np.asarray(v)[keep] for k, v in columns.items() if k not in ("symbol", "series")}
    return market_data_from_codes(symbols, si, kept)


def market_data_from_codes(
    symbols: NDArray[np.str_], codes: ArrayLike, columns: Mapping[str, ArrayLike]
) -> MarketData:
    """EQ rows -> a MarketData, with each row's symbol given as an index into the
    sorted, unique ``symbols`` (the panel loader gets them from Arrow without
    making a Python string per row). ``columns`` as for ``market_data_from_columns``,
    without ``symbol`` and ``series``."""
    si = np.asarray(codes, dtype=np.int64)
    if len(symbols) > 1 and not bool(np.all(symbols[1:] > symbols[:-1])):
        raise ValueError("symbols must be sorted and unique")
    d = np.asarray(columns["trade_date"], dtype="datetime64[D]")
    dates, di = np.unique(d, return_inverse=True)
    flat = di * len(symbols) + si
    if len(np.unique(flat)) != len(flat):
        raise ValueError("duplicate EQ rows for one (date, symbol)")

    def panel(name: str) -> F64:
        out = np.full((len(dates), len(symbols)), np.nan)
        out[di, si] = np.asarray(columns[name], dtype=np.float64)
        return out

    review = np.zeros((len(dates), len(symbols)), dtype=np.bool_)
    review[di, si] = np.asarray(columns["ca_review"], dtype=np.bool_)
    return MarketData(
        dates=dates,
        symbols=symbols,
        open=panel("open"),
        high=panel("high"),
        low=panel("low"),
        close=panel("close"),
        volume=panel("volume"),
        turnover=panel("turnover_inr"),
        adj_open=panel("adj_open"),
        adj_high=panel("adj_high"),
        adj_low=panel("adj_low"),
        adj_close=panel("adj_close"),
        adj_volume=panel("adj_volume"),
        ca_review=review,
    )


def surveillance_panel(
    dates: NDArray[np.datetime64],
    symbols: NDArray[np.str_],
    rows: Mapping[str, ArrayLike],
    max_stale_sessions: int,
) -> BOOL:
    """Point-in-time surveillance matrix (dates x symbols); True excludes the stock.

    ``rows`` holds equal-length ``as_of``, ``symbol`` and ``flagged`` arrays (all
    series). For each panel date the latest list with ``as_of <= date`` applies:

    - no list yet, or a list more than ``max_stale_sessions`` panel sessions old:
      every stock is True (status unknown: fail closed, policy P5);
    - a stock missing from the list: True (policy P1);
    - a stock listed with any series flagged: True; otherwise False.
    """
    out = np.ones((len(dates), len(symbols)), dtype=np.bool_)
    as_of = np.asarray(rows["as_of"], dtype="datetime64[D]")
    if len(as_of) == 0 or len(dates) == 0:
        return out
    sym = np.asarray(rows["symbol"], dtype=np.str_)
    flagged = np.asarray(rows["flagged"], dtype=np.bool_)
    files = np.unique(as_of)
    status: dict[np.datetime64, BOOL] = {}
    for f in files:
        here = as_of == f
        known = np.isin(symbols, sym[here])
        bad = np.isin(symbols, sym[here & flagged])
        status[f] = bad | ~known
    latest = np.searchsorted(files, dates, side="right") - 1  # index of list in force
    for t, k in enumerate(latest):
        if k < 0:
            continue
        f = files[k]
        sessions_since = t - int(np.searchsorted(dates, f, side="right")) + 1
        if sessions_since <= max_stale_sessions:
            out[t] = status[f]
    return out
