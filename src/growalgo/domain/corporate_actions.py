"""Corporate actions: NSE purpose text -> classified actions -> price factors (ADR-0011).

Pure functions, no I/O. The rules are deliberately conservative: anything that
would change the share count but cannot be read exactly is ``REVIEW`` and is
never guessed. The owner resolves it with an override (``reason`` required).

Price factor convention: multiply prices **before** the ex-date by the factor
(< 1 for splits and bonuses), and divide volumes by it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

# Bump when classification rules change: the history export includes this in its
# fingerprint, so already-stored actions are re-resolved with the new rules.
RULES_VERSION = 2  # 2: buy-backs are INFO (no per-share price effect)


class CAKind(StrEnum):
    BONUS = "BONUS"
    SPLIT = "SPLIT"
    CONSOLIDATION = "CONSOLIDATION"
    DIVIDEND = "DIVIDEND"
    REVIEW = "REVIEW"
    INFO = "INFO"
    OVERRIDE = "OVERRIDE"  # owner-entered factor (config/corporate_action_overrides.json)


ADJUSTING = frozenset({CAKind.BONUS, CAKind.SPLIT, CAKind.CONSOLIDATION})


@dataclass(frozen=True, slots=True)
class CorporateActionRow:
    """One row as NSE published it."""

    symbol: str
    series: str
    company: str
    purpose: str
    face_value: float | None
    ex_date: date
    record_date: date | None


@dataclass(frozen=True, slots=True)
class ParsedPurpose:
    kind: CAKind
    segment: str
    price_factor: float | None = None
    dividend_inr: float | None = None
    note: str = ""


# "/" separates combined actions, but not the "/" in "Rs 10/-".
_SEGMENTS = re.compile(r"/(?!-)")
_NUM = r"(\d+(?:\.\d+)?)"
_RS = r"r[se]\.?\s*-?\s*"
_BONUS = re.compile(r"\bbonus\b[^0-9]*" + _NUM + r"\s*:\s*" + _NUM)
_FROM_TO = re.compile(r"\bfrom\s+" + _RS + _NUM + r".*?\bto\s+" + _RS + _NUM)
_DIVIDEND = re.compile(r"\bdividend\b.*?" + _RS + _NUM)
_REVIEW_WORDS = re.compile(
    r"\b(rights?|demerger|de-merger|merger|amalgamation|arrangement|capital reduction"
    r"|reduction of (?:share )?capital|spin[- ]?off)\b"
)
_ADJUST_WORDS = re.compile(r"\b(bonus|split|sub-?division|consolidat\w*)\b")


def _classify_segment(segment: str) -> ParsedPurpose:  # noqa: PLR0911, PLR0912 - one branch per kind
    text = " ".join(segment.lower().split())
    if not text:
        return ParsedPurpose(CAKind.INFO, segment)
    if re.search(r"\bbuy[- ]?back\b", text):
        # Tendered shares are cancelled at the offer price; the remaining shares'
        # price series is unaffected, so there is nothing to adjust.
        return ParsedPurpose(CAKind.INFO, segment, note="buy-back: no price adjustment")
    if _REVIEW_WORDS.search(text):
        return ParsedPurpose(CAKind.REVIEW, segment, note="needs owner review (not adjusted)")
    if re.search(r"\bbonus\b", text):
        m = _BONUS.search(text)
        if m:
            new, held = float(m.group(1)), float(m.group(2))
            if new > 0 and held > 0:
                return ParsedPurpose(CAKind.BONUS, segment, price_factor=held / (new + held))
        return ParsedPurpose(CAKind.REVIEW, segment, note="bonus ratio not readable")
    if re.search(r"\b(split|sub-?division)\b", text):
        m = _FROM_TO.search(text)
        if m:
            old, new = float(m.group(1)), float(m.group(2))
            if 0 < new < old:
                return ParsedPurpose(CAKind.SPLIT, segment, price_factor=new / old)
        return ParsedPurpose(CAKind.REVIEW, segment, note="split face values not readable")
    if re.search(r"\bconsolidat", text):
        m = _FROM_TO.search(text)
        if m:
            old, new = float(m.group(1)), float(m.group(2))
            if 0 < old < new <= old * 100:
                return ParsedPurpose(CAKind.CONSOLIDATION, segment, price_factor=new / old)
        return ParsedPurpose(CAKind.REVIEW, segment, note="consolidation values not readable")
    if re.search(r"\bdividend\b", text):
        m = _DIVIDEND.search(text)
        amount = float(m.group(1)) if m else None
        return ParsedPurpose(CAKind.DIVIDEND, segment, dividend_inr=amount)
    return ParsedPurpose(CAKind.INFO, segment)


def classify_purpose(purpose: str) -> list[ParsedPurpose]:
    """Every action described in one NSE purpose text."""
    segments = [s.strip() for s in _SEGMENTS.split(purpose) if s.strip()]
    return [_classify_segment(s) for s in segments] or [ParsedPurpose(CAKind.INFO, purpose)]


# --- owner overrides ---------------------------------------------------------------


class Override(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str = Field(min_length=1, max_length=32)
    ex_date: date
    price_factor: float = Field(gt=0, le=100, description="1.0 means: no price adjustment")
    reason: str = Field(min_length=10, max_length=500)


class OverrideFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    overrides: list[Override] = Field(default_factory=list)


# --- resolution --------------------------------------------------------------------


class Resolution(StrEnum):
    APPLIED = "APPLIED"  # price factor used for adjustment
    REVIEW = "REVIEW"  # held for the owner; bars spanning it are marked ca_review
    INFO = "INFO"  # no price effect (dividends kept with their amount)


@dataclass(frozen=True, slots=True)
class ResolvedAction:
    symbol: str
    ex_date: date
    kind: CAKind
    status: Resolution
    price_factor: float | None
    dividend_inr: float | None
    purpose: str
    source: str  # NSE | OVERRIDE
    note: str


def resolve(
    rows: Iterable[CorporateActionRow], overrides: Iterable[Override] = ()
) -> list[ResolvedAction]:
    """One list of actions per (symbol, ex_date), with owner overrides applied.

    Rows that NSE lists once per series (EQ and BE) are de-duplicated: adjustment
    is by symbol.
    """
    by_key: dict[tuple[str, date], dict[str, None]] = defaultdict(dict)
    for r in rows:
        by_key[(r.symbol.upper(), r.ex_date)][r.purpose.strip()] = None  # ordered set
    ovr = {(o.symbol.upper(), o.ex_date): o for o in overrides}
    out: list[ResolvedAction] = []
    for (symbol, ex), purposes in sorted(by_key.items()):
        override = ovr.pop((symbol, ex), None)
        for purpose in purposes:
            for p in classify_purpose(purpose):
                if override is not None and (p.kind in ADJUSTING or p.kind is CAKind.REVIEW):
                    continue  # replaced by the override below
                status = (
                    Resolution.APPLIED
                    if p.kind in ADJUSTING
                    else Resolution.REVIEW
                    if p.kind is CAKind.REVIEW
                    else Resolution.INFO
                )
                out.append(
                    ResolvedAction(
                        symbol,
                        ex,
                        p.kind,
                        status,
                        p.price_factor,
                        p.dividend_inr,
                        p.segment,
                        "NSE",
                        p.note,
                    )
                )
        if override is not None:
            out.append(_override_action(override, ", ".join(purposes)))
    # Overrides for actions NSE's files do not (yet) contain still apply.
    out.extend(_override_action(o, "") for o in ovr.values())
    return sorted(out, key=lambda a: (a.symbol, a.ex_date, a.source, a.purpose))


def _override_action(o: Override, purpose: str) -> ResolvedAction:
    return ResolvedAction(
        o.symbol.upper(),
        o.ex_date,
        CAKind.OVERRIDE,
        Resolution.APPLIED,
        o.price_factor,
        None,
        purpose or "(owner override)",
        "OVERRIDE",
        o.reason,
    )
