"""Feature definitions: what each feature needs, so strategies know their warm-up.

A strategy declares the features it uses; the engine loads
``max(lookback)`` bars of history before the first signal is allowed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from numpy.typing import ArrayLike

from growalgo.features import kernels as k
from growalgo.features.kernels import F64


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    name: str
    inputs: tuple[str, ...]  # adjusted bar columns: close, high, low, volume
    description: str
    lookback: Callable[[Mapping[str, int]], int]  # rows of history needed
    defaults: Mapping[str, int] = field(default_factory=dict)

    def rows_needed(self, **params: int) -> int:
        unknown = set(params) - set(self.defaults)
        if unknown:
            raise ValueError(f"{self.name}: unknown parameter(s) {sorted(unknown)}")
        return self.lookback({**self.defaults, **params})


FEATURES: dict[str, FeatureSpec] = {
    s.name: s
    for s in (
        FeatureSpec("simple_returns", ("close",), "close / previous close - 1", lambda p: 2),
        FeatureSpec("log_returns", ("close",), "log(close / previous close)", lambda p: 2),
        FeatureSpec("sma", ("close",), "simple moving average", lambda p: p["n"], {"n": 20}),
        FeatureSpec(
            "ema",
            ("close",),
            "exponential moving average (SMA-seeded)",
            lambda p: p["n"],
            {"n": 20},
        ),
        FeatureSpec(
            "rolling_max", ("high",), "Donchian upper channel", lambda p: p["n"], {"n": 20}
        ),
        FeatureSpec("rolling_min", ("low",), "Donchian lower channel", lambda p: p["n"], {"n": 20}),
        FeatureSpec(
            "rolling_median",
            ("close",),
            "rolling median (e.g. of turnover)",
            lambda p: p["n"],
            {"n": 20},
        ),
        FeatureSpec(
            "rolling_percentile",
            ("close",),
            "share of the last n values at or below today's",
            lambda p: p["n"],
            {"n": 120},
        ),
        FeatureSpec(
            "atr",
            ("high", "low", "close"),
            "average true range (Wilder)",
            lambda p: p["n"],
            {"n": 14},
        ),
        FeatureSpec(
            "volatility",
            ("close",),
            "annualised std of log returns",
            lambda p: p["n"] + 1,
            {"n": 20},
        ),
        FeatureSpec(
            "volume_zscore",
            ("volume",),
            "today's volume vs previous n days",
            lambda p: p["n"] + 1,
            {"n": 20},
        ),
    )
}

KERNELS: dict[str, Callable[..., F64]] = {
    "simple_returns": k.simple_returns,
    "log_returns": k.log_returns,
    "sma": k.sma,
    "ema": k.ema,
    "rolling_max": k.rolling_max,
    "rolling_min": k.rolling_min,
    "rolling_median": k.rolling_median,
    "rolling_percentile": k.rolling_percentile,
    "atr": k.atr,
    "volatility": k.volatility,
    "volume_zscore": k.volume_zscore,
}


def compute(name: str, columns: Mapping[str, ArrayLike], **params: int) -> F64:
    """The one entry point for strategies, backtests and live (T-30).

    ``columns`` holds adjusted bar columns by name (``close``, ``high``, ...).
    Parameters default to the spec's; unknown parameters are refused.
    """
    spec = FEATURES[name]
    spec.rows_needed(**params)  # validates parameter names
    args = [columns[c] for c in spec.inputs]
    out: F64 = KERNELS[name](*args, **{**spec.defaults, **params})
    return out
