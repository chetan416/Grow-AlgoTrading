"""Per-leg transaction costs for NSE cash delivery orders (M8 T-34, M8_PLAN §3.1).

Each order is costed leg by leg at the rates in force on its trade date, read
from a dated table (``config/costs/nse_cash_delivery.json``). Three rules:

- **No guessing.** A trade dated before the table's first period is refused:
  prices from 2018 are never costed at 2026 rates by accident.
- **Uncertainty is visible.** Every period carries a status per leg, and
  ``CostSchedule.unverified()`` lists the legs not yet confirmed, so each
  backtest report can say which of its costs are assumptions.
- **No rounding per order.** Contract notes round some legs per note; a
  per-order model can differ by about Rs 1 (the reconciliation tolerance, T-34).

Slippage is not a cost here: it changes the fill price (``backtest.fills``).
"""

from __future__ import annotations

import bisect
import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from growalgo.domain.trading import Side

CRORE = 1e7


class RatePeriod(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    effective_from: date
    brokerage_pct: float = Field(ge=0, le=0.025)  # SEBI caps delivery brokerage at 2.5 %
    brokerage_cap_inr: float = Field(ge=0)
    brokerage_min_inr: float = Field(ge=0)
    stt_buy_pct: float = Field(ge=0, le=0.01)
    stt_sell_pct: float = Field(ge=0, le=0.01)
    exchange_per_crore_inr: float = Field(ge=0, le=10_000)
    sebi_per_crore_inr: float = Field(ge=0, le=1_000)
    stamp_buy_pct: float = Field(ge=0, le=0.01)
    gst_pct: float = Field(ge=0, le=0.5)
    dp_per_sell_inr: float = Field(ge=0, le=1_000)
    status: dict[str, str]

    @model_validator(mode="after")
    def _status_covers_every_leg(self) -> RatePeriod:
        missing = set(LEGS) - set(self.status)
        if missing:
            raise ValueError(f"status missing for leg(s): {sorted(missing)}")
        if self.brokerage_min_inr > self.brokerage_cap_inr:
            raise ValueError("brokerage minimum exceeds the cap")
        return self


LEGS = ("brokerage", "stt", "exchange", "sebi", "stamp", "gst", "dp")


class CostSchedule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schedule: str
    broker: str
    note: str = ""
    periods: list[RatePeriod] = Field(min_length=1)

    @model_validator(mode="after")
    def _sorted_unique(self) -> CostSchedule:
        days = [p.effective_from for p in self.periods]
        if days != sorted(set(days)):
            raise ValueError("periods must be in date order with distinct effective_from")
        return self

    @classmethod
    def load(cls, path: Path) -> tuple[CostSchedule, str]:
        """The schedule and its version (SHA-256 prefix of the file), for run records."""
        raw = path.read_bytes()
        return cls.model_validate_json(raw), hashlib.sha256(raw).hexdigest()[:16]

    def rates_on(self, day: date) -> RatePeriod:
        starts = [p.effective_from for p in self.periods]
        i = bisect.bisect_right(starts, day) - 1
        if i < 0:
            raise ValueError(
                f"no cost rates for {day.isoformat()}: the table starts"
                f" {starts[0].isoformat()}; add the earlier period with its source"
            )
        return self.periods[i]

    def unverified(self, start: date, end: date) -> dict[str, str]:
        """Legs whose rate is not verified in any period touching ``start..end``."""
        out: dict[str, str] = {}
        for p in self.periods:
            nxt = [q.effective_from for q in self.periods if q.effective_from > p.effective_from]
            if p.effective_from > end or (nxt and min(nxt) <= start):
                continue
            for leg, s in p.status.items():
                if not s.startswith("VERIFIED"):
                    out[f"{p.effective_from.isoformat()}:{leg}"] = s
        return out


@dataclass(frozen=True, slots=True)
class CostBreakdown:
    brokerage: float
    stt: float
    exchange: float
    sebi: float
    stamp: float
    dp: float
    gst: float

    @property
    def total(self) -> float:
        return (
            self.brokerage + self.stt + self.exchange + self.sebi + self.stamp + self.dp + self.gst
        )


def order_costs(
    schedule: CostSchedule,
    side: Side,
    notional_inr: float,
    trade_date: date,
    *,
    dp_charge: bool = True,
) -> CostBreakdown:
    """Charges for one executed delivery order of ``notional_inr`` (price x quantity).

    ``dp_charge``: the depository charge is levied once per company per day on
    sells; pass False for a second sell of the same company on the same day.
    """
    if not notional_inr > 0:
        raise ValueError("notional must be positive")
    r = schedule.rates_on(trade_date)
    brokerage = max(min(r.brokerage_pct * notional_inr, r.brokerage_cap_inr), r.brokerage_min_inr)
    buy = side is Side.BUY
    stt = (r.stt_buy_pct if buy else r.stt_sell_pct) * notional_inr
    exchange = r.exchange_per_crore_inr * notional_inr / CRORE
    sebi = r.sebi_per_crore_inr * notional_inr / CRORE
    stamp = r.stamp_buy_pct * notional_inr if buy else 0.0
    dp = r.dp_per_sell_inr if (not buy and dp_charge) else 0.0
    gst = r.gst_pct * (brokerage + exchange + sebi + dp)
    return CostBreakdown(brokerage, stt, exchange, sebi, stamp, dp, gst)


def round_trip_bps(schedule: CostSchedule, notional_inr: float, trade_date: date) -> float:
    """Buy plus sell costs in basis points of the notional (a planning figure)."""
    total = (
        order_costs(schedule, Side.BUY, notional_inr, trade_date).total
        + order_costs(schedule, Side.SELL, notional_inr, trade_date).total
    )
    return total / notional_inr * 1e4
