"""Trial records: what identifies a backtest run (M8_PLAN §3.5, D2).

Pure definitions shared by the protocol (``backtest.protocol``) and the SQLite
registry (``storage.experiments``). Domain code depends only on the ``TrialSink``
interface, never on storage (dependency rules, ``tests/test_architecture.py``).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from growalgo.strategies.base import StrategyIdentity
from growalgo.strategies.market import MarketData

SEGMENTS = ("discovery", "walk_forward", "holdout", "stress", "benchmark")


class HoldoutAlreadyUsedError(RuntimeError):
    """The holdout of this evaluation set was already run."""


@dataclass(frozen=True, slots=True)
class RunContext:
    """What a run was made from. Recorded with every trial."""

    dataset_fingerprint: str
    cost_version: str
    code_version: str


def evaluation_set(identities: Sequence[StrategyIdentity]) -> str:
    return "+".join(sorted(f"{i.strategy_id}@{i.version}" for i in identities))


def panel_fingerprint(md: MarketData) -> str:
    """SHA-256 over every array of the panel: the dataset version of a run."""
    h = hashlib.sha256()
    for name in md.__dataclass_fields__:
        a = getattr(md, name)
        if a is None:
            h.update(f"{name}:none".encode())
            continue
        arr = np.ascontiguousarray(a)
        h.update(f"{name}:{arr.dtype}:{arr.shape}".encode())
        if arr.dtype.kind in "OU":
            h.update(arr.astype(str).tobytes())
        elif arr.dtype.kind in "Mm":
            h.update(arr.view(np.int64).data)  # dates as integers; no copy
        else:
            h.update(arr.data)  # a view of the buffer: no copy of a large panel
    return h.hexdigest()[:16]


class TrialSink(Protocol):
    """Where runs are recorded. ``storage.experiments.TrialRegistry`` implements it."""

    def record(  # noqa: PLR0913 - one row of the registry
        self,
        *,
        identities: Sequence[StrategyIdentity],
        params: Mapping[str, object],
        segment: str,
        dates: tuple[str, str],
        context: RunContext,
        metrics: object,
        seed: int | None = None,
        note: str = "",
    ) -> int: ...

    def claim_holdout(self, identities: Sequence[StrategyIdentity], context: RunContext) -> str: ...

    def trial_count(self, strategy_id: str, segments: Sequence[str] = ("discovery",)) -> int: ...
