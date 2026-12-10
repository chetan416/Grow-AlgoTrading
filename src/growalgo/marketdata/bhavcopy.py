"""Parser for NSE's capital-market UDiFF bhavcopy (end-of-day file).

The owner downloads the file manually from nseindia.com (NSE's terms forbid
automated collection, CONSOLIDATED_RESEARCH C-18) and drops it into the inbox.
File name: ``BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv`` or the same with
``.zip``.

This module only turns bytes into typed rows. It does not judge data quality
(that is ``growalgo.validation.bars``), so a malformed row becomes a
``ParseIssue``, never an exception that loses the rest of the file. Anything
that makes the *file* untrustworthy (wrong columns, unreadable zip) raises
``BhavcopyFormatError`` and the file is quarantined whole.
"""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from datetime import date, datetime

from growalgo.domain.marketdata import DailyBar, DailyBarBatch, ParseIssue

# UDiFF column names (NSE CM bhavcopy, format in use since July 2024).
REQUIRED_COLUMNS = (
    "TradDt",
    "Sgmt",
    "FinInstrmTp",
    "ISIN",
    "TckrSymb",
    "SctySrs",
    "OpnPric",
    "HghPric",
    "LwPric",
    "ClsPric",
    "PrvsClsgPric",
    "TtlTradgVol",
    "TtlTrfVal",
)
OPTIONAL_COLUMNS = ("TtlNbOfTxsExctd",)
# Ordinary equity (EQ) and trade-for-trade (BE). Other series (bonds, ETFs'
# special series, SME) are counted but not ingested in Release 1.
EQUITY_SERIES = frozenset({"EQ", "BE"})
FILENAME_RE = re.compile(r"^BhavCopy_NSE_CM_0_0_0_(\d{8})_F_0000\.csv(\.zip)?$", re.IGNORECASE)
MAX_CSV_BYTES = 64 * 1024 * 1024  # a CM bhavcopy is a few MB; refuse zip bombs


class BhavcopyFormatError(ValueError):
    """The file as a whole cannot be trusted: quarantine it."""


def date_from_filename(name: str) -> date | None:
    m = FILENAME_RE.match(name)
    return datetime.strptime(m.group(1), "%Y%m%d").date() if m else None  # noqa: DTZ007 - a calendar date, no time


def _read_csv_text(name: str, data: bytes) -> str:
    if name.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                members = [i for i in zf.infolist() if not i.is_dir()]
                if len(members) != 1 or not members[0].filename.lower().endswith(".csv"):
                    raise BhavcopyFormatError("zip must contain exactly one .csv file")
                if members[0].file_size > MAX_CSV_BYTES:
                    raise BhavcopyFormatError("csv inside zip is implausibly large")
                data = zf.read(members[0])
        except zipfile.BadZipFile as exc:
            raise BhavcopyFormatError("not a readable zip file") from exc
    if len(data) > MAX_CSV_BYTES:
        raise BhavcopyFormatError("csv is implausibly large")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BhavcopyFormatError("csv is not UTF-8 text") from exc


def _parse_date(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()  # noqa: DTZ007 - date only
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {text!r}")


def _num(text: str) -> float:
    v = float(text.strip())
    if not math.isfinite(v):
        raise ValueError("not a finite number")
    return v


def _int(text: str) -> int:
    v = _num(text)
    if v != int(v):
        raise ValueError("not a whole number")
    return int(v)


def parse_bhavcopy(name: str, data: bytes) -> DailyBarBatch:
    text = _read_csv_text(name, data)
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        raise BhavcopyFormatError(f"not a UDiFF CM bhavcopy: missing columns {', '.join(missing)}")
    reader.fieldnames = header
    trade_dates: set[date] = set()
    rows = list(reader)
    if not rows:
        raise BhavcopyFormatError("file has no data rows")
    result: DailyBarBatch | None = None
    for i, raw in enumerate(rows, start=2):  # line 1 is the header
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        try:
            d = _parse_date(row["TradDt"])
        except ValueError:
            raise BhavcopyFormatError(f"line {i}: unreadable TradDt") from None
        trade_dates.add(d)
        if len(trade_dates) > 1:
            raise BhavcopyFormatError("file contains more than one trade date")
        if result is None:
            result = DailyBarBatch(trade_date=d)
        result.total_rows += 1
        series = row["SctySrs"]
        if row["Sgmt"] != "CM" or series not in EQUITY_SERIES:
            key = series or "(blank)"
            result.skipped_series[key] = result.skipped_series.get(key, 0) + 1
            continue
        symbol = row["TckrSymb"]
        try:
            trades_text = row.get("TtlNbOfTxsExctd", "")
            result.bars.append(
                DailyBar(
                    trade_date=d,
                    symbol=symbol,
                    series=series,
                    isin=row["ISIN"],
                    open=_num(row["OpnPric"]),
                    high=_num(row["HghPric"]),
                    low=_num(row["LwPric"]),
                    close=_num(row["ClsPric"]),
                    prev_close=_num(row["PrvsClsgPric"]),
                    volume=_int(row["TtlTradgVol"]),
                    turnover_inr=_num(row["TtlTrfVal"]),
                    trades=_int(trades_text) if trades_text else None,
                )
            )
        except (ValueError, KeyError) as exc:
            result.issues.append(ParseIssue(i, symbol or "(blank)", f"unparseable: {exc}"))
    assert result is not None  # noqa: S101 - rows is non-empty
    return result
