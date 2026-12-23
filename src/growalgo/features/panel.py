"""Long rows (date, symbol, value) -> a dates x symbols matrix for the kernels.

Missing (date, symbol) cells are NaN: a stock that did not trade has no price
that day, and the kernels treat that as a gap rather than reusing yesterday's
value. Duplicate (date, symbol) rows (e.g. EQ and BE on the same day) are an
error: the caller must choose a series first.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray


@dataclass(frozen=True, slots=True)
class Panel:
    dates: NDArray[np.datetime64]  # sorted, unique, datetime64[D]
    symbols: NDArray[np.str_]  # sorted, unique
    values: NDArray[np.float64]  # shape (len(dates), len(symbols))

    def column(self, symbol: str) -> NDArray[np.float64]:
        i = int(np.searchsorted(self.symbols, symbol))
        if i >= len(self.symbols) or self.symbols[i] != symbol:
            raise KeyError(symbol)
        return self.values[:, i]


def to_panel(dates: ArrayLike, symbols: ArrayLike, values: ArrayLike) -> Panel:
    d = np.asarray(dates, dtype="datetime64[D]")
    s = np.asarray(symbols, dtype=np.str_)
    v = np.asarray(values, dtype=np.float64)
    if not (d.shape == s.shape == v.shape) or d.ndim != 1:
        raise ValueError("dates, symbols and values must be 1-D and the same length")
    ud, di = np.unique(d, return_inverse=True)
    us, si = np.unique(s, return_inverse=True)
    flat = di * len(us) + si
    if len(np.unique(flat)) != len(flat):
        raise ValueError("duplicate (date, symbol) rows: select one series first")
    out = np.full((len(ud), len(us)), np.nan)
    out[di, si] = v
    return Panel(ud, us, out)
