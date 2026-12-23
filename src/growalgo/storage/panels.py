"""Load the strategy panel (``MarketData``) from Parquet history (M7).

The only bridge between storage and strategies: strategies stay pure and never
touch files or DuckDB (architecture tests enforce this).
"""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from growalgo.domain.surveillance import MAX_STALE_SESSIONS
from growalgo.storage.history import HistoryReader
from growalgo.strategies.market import MarketData, market_data_from_codes, surveillance_panel

# A list published up to this long before ``start`` can still be in force at ``start``.
_SURVEILLANCE_LOOKBACK = timedelta(days=21)
# What ``market_data_from_columns`` reads. Asking for these alone keeps a one-year
# panel's load well inside P2's memory budget (M10 acceptance 9): the other
# columns (file hash, ISIN, flags) cost ~0.5 GB as Python strings and are unused.
PANEL_COLUMNS = (
    "trade_date",
    "symbol",
    "series",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "turnover_inr",
    "adj_open",
    "adj_high",
    "adj_low",
    "adj_close",
    "adj_volume",
    "ca_review",
)


def load_market_data(  # noqa: PLR0913 - keyword-only options
    reader: HistoryReader,
    start: date,
    end: date,
    *,
    symbols: list[str] | None = None,
    as_of: date | None = None,
    surveillance: bool = True,
) -> MarketData:
    """EQ bars from ``start`` to ``end``, back-adjusted as known on ``as_of``.

    ``ca_review`` from the reader marks every bar of a symbol whose queried range
    spans an action held for review. Over a long backtest range that also excludes
    the stock *before* the action was known: conservative, but a mild look-ahead
    that M8 must replace with a point-in-time flag (M7_STATUS known issues).

    ``surveillance=True`` (paper and live) attaches the point-in-time surveillance
    matrix: with no lists stored, every stock is excluded (fail closed).
    ``surveillance=False`` is for historical backtests without such lists; the
    strategies then refuse to run unless their rules opt out explicitly.
    """
    table = reader.adjusted_bars(
        start,
        end,
        symbols=symbols,
        series=("EQ",),
        as_of=as_of,
        columns=PANEL_COLUMNS,
        ordered=False,  # the panel indexes rows by date and symbol itself
    )
    series = table.column("series").combine_chunks()
    if len(series) and not pc.all(pc.equal(series, "EQ")).as_py():
        raise ValueError("the panel query returned a non-EQ row")
    names, codes = _codes(table.column("symbol"))
    columns = {
        name: table.column(name).to_numpy(zero_copy_only=False)
        for name in PANEL_COLUMNS
        if name not in ("symbol", "series")
    }
    del table
    md = market_data_from_codes(names, codes, columns)
    del columns
    if not surveillance:
        return md
    lists = reader.surveillance(start - _SURVEILLANCE_LOOKBACK, end)
    rows = {
        name: lists.column(name).to_numpy(zero_copy_only=False)
        for name in ("as_of", "symbol", "flagged")
    }
    panel = surveillance_panel(md.dates, md.symbols, rows, MAX_STALE_SESSIONS)
    return dataclasses.replace(md, surveillance=panel)


def _codes(column: pa.ChunkedArray) -> tuple[np.ndarray, np.ndarray]:
    """Distinct symbols (sorted) and each row's index into them, through Arrow's
    dictionary: no Python string per row (774k rows would cost ~100 MB)."""
    encoded = column.combine_chunks().dictionary_encode()
    names = np.asarray(encoded.dictionary.to_pylist(), dtype=np.str_)
    order = np.argsort(names, kind="stable")
    rank = np.empty(len(order), dtype=np.int64)
    rank[order] = np.arange(len(order))
    codes = rank[encoded.indices.to_numpy(zero_copy_only=False)]
    return names[order], codes
