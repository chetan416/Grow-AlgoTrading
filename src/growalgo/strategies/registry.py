"""Strategy registry: config files -> validated configs -> strategy instances.

Each strategy has its own file under ``config/strategies/`` (``tf1.json``,
``vb1.json``). Changing a parameter means bumping ``version``; the
``config_hash`` on every signal tells versions apart even if someone forgets.
"""

from __future__ import annotations

import json
from pathlib import Path

from growalgo.strategies.base import Strategy, StrategyConfig
from growalgo.strategies.common import SPEC_RULES, SharedRules
from growalgo.strategies.market import MarketData
from growalgo.strategies.tf1 import TF1, TF1Config
from growalgo.strategies.vb1 import VB1, VB1Config

REGISTRY: dict[str, tuple[type[StrategyConfig], type[Strategy]]] = {
    "tf1": (TF1Config, TF1),
    "vb1": (VB1Config, VB1),
}


def parse_config(data: dict[str, object]) -> StrategyConfig:
    sid = data.get("strategy_id")
    if not isinstance(sid, str) or sid not in REGISTRY:
        raise ValueError(f"unknown strategy_id {sid!r}; known: {sorted(REGISTRY)}")
    return REGISTRY[sid][0].model_validate(data)


def load_config(path: Path) -> StrategyConfig:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return parse_config(data)


def build(config: StrategyConfig, md: MarketData, rules: SharedRules = SPEC_RULES) -> Strategy:
    cls = REGISTRY[config.strategy_id][1]
    return cls(config, md, rules)
