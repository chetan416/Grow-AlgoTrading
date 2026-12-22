"""Risk limits file and intent identity (M9 step 1)."""

from __future__ import annotations

import json
from datetime import date, time
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from growalgo.domain.modes import TradingMode
from growalgo.domain.trading import Side
from growalgo.risk.limits import RiskConfig, load_risk_config, looser_than
from growalgo.risk.model import OrderIntent

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "config" / "risk_limits.json"


def raw() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FILE.read_text())
    return data


def test_shipped_file_loads_with_the_approved_values() -> None:
    cfg, digest = load_risk_config(FILE)
    paper = cfg.for_mode(TradingMode.PAPER)
    assert paper.daily_loss_limit == 0.02 and paper.daily_loss_clears_next_session
    assert (paper.drawdown_soft, paper.drawdown_soft_size_factor, paper.drawdown_hard) == (
        0.08,
        0.5,
        0.15,
    )
    assert paper.max_position_weight == 0.10 and paper.min_cash_fraction == 0.20
    assert paper.approval_ttl_seconds == 60
    assert paper.order_window_ist == (time(9, 0), time(15, 25))
    assert cfg.for_mode(TradingMode.RESEARCH) is paper  # backtests use PAPER limits
    assert len(digest) == 16


def test_live_strategies_ship_disabled() -> None:
    cfg, _ = load_risk_config(FILE)
    assert not any(s.enabled for s in cfg.for_mode(TradingMode.LIVE).strategies.values())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_position_weight", 0.2),
        ("daily_loss_limit", 0.03),
        ("drawdown_hard", 0.2),
        ("min_cash_fraction", 0.1),
        ("approval_ttl_seconds", 120),
        ("max_entries_per_day", 30),
    ],
)
def test_live_looser_than_paper_is_refused(field: str, value: float) -> None:
    data = raw()
    data["modes"]["LIVE"][field] = value
    if field == "max_entries_per_day":
        data["modes"]["LIVE"]["max_entries_per_strategy_per_day"] = 10
    with pytest.raises(ValidationError, match=f"looser than PAPER.*{field}"):
        RiskConfig.model_validate(data)


def test_live_may_be_stricter_but_not_enable_what_paper_disables() -> None:
    data = raw()
    data["modes"]["LIVE"]["daily_loss_limit"] = 0.015
    data["modes"]["LIVE"]["order_window_ist"] = ["09:15", "15:00"]
    RiskConfig.model_validate(data)  # stricter is fine
    data["modes"]["PAPER"]["strategies"]["tf1"]["enabled"] = False
    data["modes"]["LIVE"]["strategies"]["tf1"]["enabled"] = True
    with pytest.raises(ValidationError, match="enabled where the reference disables"):
        RiskConfig.model_validate(data)
    data = raw()
    data["modes"]["LIVE"]["order_window_ist"] = ["08:00", "15:25"]
    with pytest.raises(ValidationError, match="order_window_ist"):
        RiskConfig.model_validate(data)


@pytest.mark.parametrize(
    "change",
    [
        {"drawdown_soft": 0.2},  # above hard
        {"order_window_ist": ["15:00", "09:00"]},
        {"max_position_weight": 0.0},
        {"max_risk_per_trade": 0.2},
        {"max_entries_per_strategy_per_day": 25},  # above the total
        {"unknown_limit": 1},
    ],
)
def test_bad_values_stop_the_load(change: dict[str, Any]) -> None:
    data = raw()
    for mode in ("PAPER", "LIVE"):
        data["modes"][mode].update(change)
    with pytest.raises(ValidationError):
        RiskConfig.model_validate(data)


def test_every_limit_has_a_source_and_both_modes_exist() -> None:
    data = raw()
    del data["sources"]["daily_loss_limit"]
    with pytest.raises(ValidationError, match="without a recorded source"):
        RiskConfig.model_validate(data)
    data = raw()
    del data["modes"]["LIVE"]
    with pytest.raises(ValidationError, match="PAPER and a LIVE"):
        RiskConfig.model_validate(data)


def test_limits_are_immutable() -> None:
    cfg, _ = load_risk_config(FILE)
    with pytest.raises(ValidationError):
        cfg.for_mode(TradingMode.PAPER).daily_loss_limit = 0.5


def test_looser_than_is_empty_for_identical_limits() -> None:
    cfg, _ = load_risk_config(FILE)
    paper = cfg.for_mode(TradingMode.PAPER)
    assert looser_than(paper, paper) == []


# --- intent identity -----------------------------------------------------------------


def intent(**kw: Any) -> OrderIntent:
    base: dict[str, Any] = {
        "strategy_id": "tf1",
        "strategy_version": "1.0.0",
        "strategy_config_hash": "abc",
        "symbol": "AAA",
        "side": Side.BUY,
        "quantity": 100,
        "reference_price": 500.0,
        "signal_date": date(2026, 12, 22),
        "session": date(2026, 12, 23),
        "stop_pct": 0.05,
        "exit_rule": "TF-1 chandelier",
    }
    base.update(kw)
    return OrderIntent(**base)


def test_intent_id_is_stable_and_a_valid_order_reference() -> None:
    a = intent()
    assert a.intent_id == intent(quantity=50, limit_price=510.0).intent_id  # same signal
    assert a.intent_id != intent(side=Side.SELL).intent_id
    assert a.intent_id != intent(signal_date=date(2026, 12, 21)).intent_id
    assert a.intent_id.isalnum() and 8 <= len(a.intent_id) <= 20


def test_content_hash_binds_every_field_and_the_mode() -> None:
    a = intent()
    h = a.content_hash(TradingMode.PAPER)
    assert h == intent().content_hash(TradingMode.PAPER)
    assert h != a.content_hash(TradingMode.LIVE)
    assert h != intent(quantity=101).content_hash(TradingMode.PAPER)
    assert h != intent(limit_price=500.0).content_hash(TradingMode.PAPER)
    assert h != intent(reference_price=500.0000001).content_hash(TradingMode.PAPER)


def test_notional_uses_the_limit_when_present() -> None:
    assert intent().notional == 50_000.0
    assert intent(limit_price=510.0).notional == 51_000.0
