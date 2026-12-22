"""Parser for NSE's daily regulatory indicator file (``REG1_IND<ddmmyy>.csv``).

The owner downloads it by hand with the daily reports (NSE's terms forbid
automated collection) and drops it into ``data/inbox/``. P1 recognises it by
its header. The file has no date column: the date comes from the file name
(``REG1_IND101226.csv`` = 10 Dec 2026), and a file whose name has no date is
quarantined. ``REG_IND`` files carry the same header with extra empty trailing
fields and are accepted too; the same flags for the same date are de-duplicated.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from growalgo.domain.surveillance import NOT_APPLICABLE, SurveillanceRow

MAX_BYTES = 16 * 1024 * 1024
_NAME = re.compile(r"REG1?_IND(\d{6})", re.IGNORECASE)


class SurveillanceFormatError(ValueError):
    """The file as a whole cannot be trusted: quarantine it."""


@dataclass(frozen=True, slots=True)
class ParsedSurveillance:
    as_of: date
    rows: list[SurveillanceRow]
    total_rows: int
    unreadable: list[str] = field(default_factory=list)


def _norm(name: str) -> str:
    return " ".join(name.replace("﻿", "").replace("_", " ").strip().strip('"').upper().split())


_EXACT = {"SYMBOL": "symbol", "SERIES": "series", "STATUS": "status", "GSM": "gsm", "ESM": "esm"}
# Long names are matched on distinctive words, which survives small wording changes.
_CONTAINS = (("LONG TERM ASM", "lt_asm"), ("SHORT TERM ASM", "st_asm"), ("(IRP)", "irp"))


def _field_for(header: str) -> str | None:
    if header in _EXACT:
        return _EXACT[header]
    return next((f for words, f in _CONTAINS if words in header), None)


REQUIRED = ("symbol", "series", "gsm", "lt_asm", "st_asm", "esm", "irp")


def _columns(first_line: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for i, raw in enumerate(next(csv.reader([first_line]), [])):
        f = _field_for(_norm(raw))
        if f is not None and f not in found:
            found[f] = i
    return found


def looks_like_surveillance(data: bytes) -> bool:
    first = data[:4096].decode("utf-8-sig", errors="replace").splitlines()[:1]
    return bool(first) and all(f in _columns(first[0]) for f in REQUIRED)


def date_from_name(name: str) -> date | None:
    m = _NAME.search(name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%d%m%y").date()  # noqa: DTZ007 - calendar date
    except ValueError:
        return None


def _stage(text: str) -> int | None:
    t = text.strip().strip('"')
    value = int(t)  # ValueError -> row unreadable
    if value < 0:
        raise ValueError(f"negative indicator {value}")
    return None if value == NOT_APPLICABLE else value


def parse_surveillance(name: str, data: bytes) -> ParsedSurveillance:
    as_of = date_from_name(name)
    if as_of is None:
        raise SurveillanceFormatError(
            "file name carries no date (expected REG1_IND<ddmmyy>.csv); keep NSE's name"
        )
    if len(data) > MAX_BYTES:
        raise SurveillanceFormatError("file is implausibly large")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SurveillanceFormatError("csv is not UTF-8 text") from exc
    lines = text.splitlines()
    if not lines:
        raise SurveillanceFormatError("file is empty")
    cols = _columns(lines[0])
    missing = [f for f in REQUIRED if f not in cols]
    if missing:
        raise SurveillanceFormatError(f"missing columns: {', '.join(missing)}")

    rows: list[SurveillanceRow] = []
    unreadable: list[str] = []
    total = 0
    for line_no, rec in enumerate(csv.reader(io.StringIO("\n".join(lines[1:]))), start=2):
        if not any(c.strip() for c in rec):
            continue
        total += 1

        def cell(f: str, rec: list[str] = rec) -> str:
            i = cols.get(f)
            return rec[i].strip().strip('"') if i is not None and i < len(rec) else ""

        symbol = cell("symbol").upper()
        try:
            if not symbol:
                raise ValueError("symbol empty")
            stages = {f: _stage(cell(f)) for f in ("gsm", "lt_asm", "st_asm", "esm", "irp")}
        except ValueError as exc:
            unreadable.append(f"line {line_no} {symbol or '?'}: {exc}"[:200])
            continue
        rows.append(
            SurveillanceRow(
                as_of=as_of,
                symbol=symbol,
                series=cell("series").upper() or "-",
                status=cell("status").upper(),
                **stages,
            )
        )
    return ParsedSurveillance(as_of, rows, total, unreadable)
