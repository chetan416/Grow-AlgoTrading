"""Trading modes (CLAUDE.md §9). RESEARCH is the default; LIVE is never a default."""

from __future__ import annotations

from enum import StrEnum


class TradingMode(StrEnum):
    """Strictly separated operating modes."""

    RESEARCH = "RESEARCH"
    PAPER = "PAPER"
    LIVE = "LIVE"


DEFAULT_MODE = TradingMode.RESEARCH
