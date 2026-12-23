"""Paper configuration (M10 step 1, D3)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from growalgo.paper.config import (
    PaperNotConfiguredError,
    allocator_looser_than_risk,
    load_paper_setup,
)

ROOT = Path(__file__).resolve().parent.parent


def copy_config(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "config", tmp_path / "config")
    return tmp_path


def edit(path: Path, **changes: object) -> None:
    data = json.loads(path.read_text())
    data.update(changes)
    path.write_text(json.dumps(data))


def test_shipped_file_loads_and_has_no_capital() -> None:
    s = load_paper_setup(ROOT)
    assert [c.strategy_id for c in s.strategies] == ["tf1", "vb1"]
    assert allocator_looser_than_risk(s.policy, s.limits) == []
    assert s.file.capital_inr is None  # the owner's number; never assumed
    with pytest.raises(PaperNotConfiguredError, match="capital_inr"):
        s.require_capital()
    assert s.file.schedule_ist.submit_deadline.isoformat() == "09:15:00"


def test_capital_when_set(tmp_path: Path) -> None:
    root = copy_config(tmp_path)
    edit(root / "config" / "paper.json", capital_inr=1_234_567.0)
    assert load_paper_setup(root).require_capital() == 1_234_567.0
    edit(root / "config" / "paper.json", capital_inr=0)
    with pytest.raises(ValueError, match="capital_inr"):
        load_paper_setup(root)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"max_weight": 0.12}, "max_weight"),
        ({"risk_per_trade": 0.01}, "risk_per_trade"),
        ({"min_cash_fraction": 0.1}, "min_cash_fraction"),
        ({"budgets": {"tf1": {"max_positions": 6, "max_exposure": 0.5},
                      "vb1": {"max_positions": 5, "max_exposure": 0.5}}}, "tf1: max_positions"),
    ],
)  # fmt: skip
def test_allocator_looser_than_risk_is_refused(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    root = copy_config(tmp_path)
    edit(root / "config" / "portfolio_allocation.json", **change)
    with pytest.raises(ValueError, match=message):
        load_paper_setup(root)


def test_strategy_disabled_in_paper_limits_is_refused(tmp_path: Path) -> None:
    root = copy_config(tmp_path)
    p = root / "config" / "risk_limits.json"
    data = json.loads(p.read_text())
    data["modes"]["PAPER"]["strategies"]["vb1"]["enabled"] = False
    data["modes"]["LIVE"]["strategies"]["vb1"]["enabled"] = False
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="vb1: not enabled"):
        load_paper_setup(root)


@pytest.mark.parametrize(
    "schedule",
    [
        {"evening": ["20:00"], "morning": "09:16", "submit_by": "09:20"},
        {"evening": ["20:00"], "morning": "09:10", "submit_by": "09:05"},
        {"evening": ["8pm"], "morning": "09:02", "submit_by": "09:15"},
        {"evening": [], "morning": "09:02", "submit_by": "09:15"},
    ],
)
def test_bad_schedules_are_refused(tmp_path: Path, schedule: dict[str, object]) -> None:
    root = copy_config(tmp_path)
    edit(root / "config" / "paper.json", schedule_ist=schedule)
    with pytest.raises(ValueError):
        load_paper_setup(root)


def test_allocation_must_list_exactly_the_strategies(tmp_path: Path) -> None:
    root = copy_config(tmp_path)
    edit(root / "config" / "paper.json", strategies=["config/strategies/tf1.json"])
    with pytest.raises(ValueError, match="must list exactly"):
        load_paper_setup(root)
