"""Load the strategy panel (``MarketData``) from Parquet history (M7).

The only bridge between storage and strategies: strategies stay pure and never
touch files or DuckDB (architecture tests enforce this).
"""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

from growalgo.domain.surveillance import MAX_STALE_SESSIONS
from growalgo.storage.history import HistoryReader
from growalgo.strategies.market import MarketData, market_data_from_columns, surveillance_panel

# A list published up to this long before ``start`` can still be in force at ``start``.
_SURVEILLANCE_LOOKBACK = timedelta(days=21)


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
    table = reader.adjusted_bars(start, end, symbols=symbols, series=("EQ",), as_of=as_of)
    md = market_data_from_columns(
        {name: table.column(name).to_numpy(zero_copy_only=False) for name in table.column_names}
    )
    if not surveillance:
        return md
    lists = reader.surveillance(start - _SURVEILLANCE_LOOKBACK, end)
    rows = {
        name: lists.column(name).to_numpy(zero_copy_only=False)
        for name in ("as_of", "symbol", "flagged")
    }
    panel = surveillance_panel(md.dates, md.symbols, rows, MAX_STALE_SESSIONS)
    return dataclasses.replace(md, surveillance=panel)
