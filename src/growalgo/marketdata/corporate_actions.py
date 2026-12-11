"""Parser for NSE's corporate-actions CSV (equities), downloaded by the owner.

The owner downloads it in a browser from NSE's corporate-actions page (NSE's
terms forbid automated collection, C-18) and drops it into ``data/inbox/``.
P1 recognises it by its header, not by its file name.

Expected columns (names compared case-insensitively, quotes and spaces
stripped): ``SYMBOL, COMPANY NAME, SERIES, PURPOSE, FACE VALUE, EX-DATE,
RECORD DATE, ...``. Only ``SYMBOL, SERIES, PURPOSE, EX-DATE`` are required.
If they are missing the file is quarantined whole, never half-read.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime

from growalgo.domain.corporate_actions import CorporateActionRow

REQUIRED = ("SYMBOL", "SERIES", "PURPOSE", "EX-DATE")
MAX_BYTES = 32 * 1024 * 1024
_EMPTY = {"", "-", "NA", "N.A.", "NIL"}


class CorporateActionsFormatError(ValueError):
    """The file as a whole cannot be trusted: quarantine it."""


@dataclass(frozen=True, slots=True)
class ParsedCorporateActions:
    rows: list[CorporateActionRow]
    total_rows: int
    no_ex_date: int  # announced without an ex-date yet: skipped, will appear in a later file
    unreadable: list[str] = field(default_factory=list)  # row descriptions


def _norm(name: str) -> str:
    return " ".join(name.replace("﻿", "").strip().strip('"').upper().split())


def looks_like_corporate_actions(data: bytes) -> bool:
    """True if the first line is a corporate-actions header (cheap sniff)."""
    first = data[:4096].decode("utf-8-sig", errors="replace").splitlines()[:1]
    if not first:
        return False
    cols = {_norm(c) for c in next(csv.reader(first))}
    return {"PURPOSE", "EX-DATE"} <= cols


def _date(text: str) -> date | None:
    t = text.strip().strip('"')
    if t.upper() in _EMPTY:
        return None
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y"):
        try:
            return datetime.strptime(t, fmt).date()  # noqa: DTZ007 - a calendar date
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {t!r}")


def _float(text: str) -> float | None:
    t = text.strip().strip('"')
    if t.upper() in _EMPTY:
        return None
    return float(t.replace(",", ""))


def parse_corporate_actions(data: bytes) -> ParsedCorporateActions:
    if len(data) > MAX_BYTES:
        raise CorporateActionsFormatError("file is implausibly large")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CorporateActionsFormatError("csv is not UTF-8 text") from exc
    reader = csv.reader(io.StringIO(text))
    try:
        header = [_norm(c) for c in next(reader)]
    except StopIteration as exc:
        raise CorporateActionsFormatError("file is empty") from exc
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise CorporateActionsFormatError(f"missing columns: {', '.join(missing)}")
    idx = {name: header.index(name) for name in header}

    def cell(rec: list[str], name: str) -> str:
        i = idx.get(name)
        return rec[i].strip().strip('"') if i is not None and i < len(rec) else ""

    rows: list[CorporateActionRow] = []
    unreadable: list[str] = []
    total = no_ex = 0
    for line_no, rec in enumerate(reader, start=2):
        if not any(c.strip() for c in rec):
            continue
        total += 1
        symbol, purpose = cell(rec, "SYMBOL").upper(), cell(rec, "PURPOSE")
        try:
            ex = _date(cell(rec, "EX-DATE"))
            record = _date(cell(rec, "RECORD DATE")) if "RECORD DATE" in idx else None
            face = _float(cell(rec, "FACE VALUE")) if "FACE VALUE" in idx else None
        except ValueError as exc:
            unreadable.append(f"line {line_no} {symbol or '?'}: {exc}")
            continue
        if not symbol or not purpose:
            unreadable.append(f"line {line_no}: symbol or purpose empty")
            continue
        if ex is None:
            no_ex += 1
            continue
        rows.append(
            CorporateActionRow(
                symbol=symbol,
                series=cell(rec, "SERIES").upper() or "-",
                company=cell(rec, "COMPANY NAME"),
                purpose=" ".join(purpose.split()),
                face_value=face,
                ex_date=ex,
                record_date=record,
            )
        )
    return ParsedCorporateActions(rows, total, no_ex, unreadable)
