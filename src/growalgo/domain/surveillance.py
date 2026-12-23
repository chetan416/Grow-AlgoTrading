"""Exchange surveillance flags per stock (NSE_SURVEILLANCE_LISTS.md, ADR-0013).

NSE's daily regulatory indicator file (``REG1_IND<ddmmyy>.csv``) has one row per
security and one column per measure. A cell holds ``100`` when the measure does
not apply and a small integer (the stage, 0-4) when it does. The meaning of
``100`` is inferred from the files (most stocks carry it) and must be confirmed
against NSE's file description; until then, any value other than ``100`` counts
as flagged, which errs on the side of excluding.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

NOT_APPLICABLE = 100

# Measures that exclude a stock from new entries (owner-approved policy P1).
MEASURES = ("gsm", "lt_asm", "st_asm", "esm", "irp")

# Policy P5: lists older than this many trading sessions block new entries.
MAX_STALE_SESSIONS = 5


@dataclass(frozen=True, slots=True)
class SurveillanceRow:
    as_of: date  # the close the file describes (date in the file name)
    symbol: str
    series: str
    status: str
    gsm: int | None  # stage, or None when not applicable
    lt_asm: int | None
    st_asm: int | None
    esm: int | None
    irp: int | None

    @property
    def flagged(self) -> bool:
        return any(getattr(self, m) is not None for m in MEASURES)

    def stages(self) -> dict[str, int]:
        return {m: v for m in MEASURES if (v := getattr(self, m)) is not None}
