"""M6 part 1: corporate actions — classification, parsing, ingestion, adjustment (ADR-0011).

Purpose strings follow NSE's published wording. All files are synthetic.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from bhav_fixtures import TRADE_DAY, row
from growalgo.domain.corporate_actions import (
    CAKind,
    CorporateActionRow,
    Override,
    Resolution,
    classify_purpose,
    resolve,
)
from growalgo.marketdata.corporate_actions import (
    CorporateActionsFormatError,
    looks_like_corporate_actions,
    parse_corporate_actions,
)
from growalgo.storage.history import HistoryExporter
from growalgo.storage.market_db import MarketReader
from growalgo.storage.panels import PANEL_COLUMNS, load_market_data
from growalgo.strategies.market import market_data_from_columns
from storage_env import Env

EX_DAY = date(2026, 12, 10)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


CA_HEADER = (
    '"SYMBOL","COMPANY NAME","SERIES","PURPOSE","FACE VALUE","EX-DATE","RECORD DATE",'
    '"BOOK CLOSURE START DATE","BOOK CLOSURE END DATE"'
)


def ca_line(sym: str, purpose: str, ex: str = "10-Dec-2026", series: str = "EQ") -> str:
    return f'"{sym}","{sym} LIMITED","{series}","{purpose}","10","{ex}","{ex}","-","-"'


def ca_csv(lines: list[str], bom: bool = True) -> bytes:
    return (("﻿" if bom else "") + "\n".join([CA_HEADER, *lines]) + "\n").encode()


# --- classification --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("purpose", "kind", "factor"),
    [
        ("Bonus 1:1", CAKind.BONUS, 0.5),
        ("Bonus 4:1", CAKind.BONUS, 0.2),
        ("Bonus 1:10", CAKind.BONUS, 10 / 11),
        (
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share",
            CAKind.SPLIT,
            0.2,
        ),
        (
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share",
            CAKind.SPLIT,
            0.1,
        ),
        (
            "Consolidation Of Shares From Rs 1/- Per Share To Rs 10/- Per Share",
            CAKind.CONSOLIDATION,
            10.0,
        ),
        # Verbatim from the owner's NSE file (2026-12-11): note the space in "5 /-".
        (
            "Face Value Split (Sub-Division) - From Rs 5 /- Per Share To Re 1/- Per Share",
            CAKind.SPLIT,
            0.2,
        ),
    ],
)
def test_adjusting_actions_and_factors(purpose: str, kind: CAKind, factor: float) -> None:
    [p] = classify_purpose(purpose)
    assert p.kind is kind
    assert p.price_factor == pytest.approx(factor)


@pytest.mark.parametrize(
    ("purpose", "amount"),
    [
        ("Interim Dividend - Rs 5 Per Share", 5.0),
        ("Final Dividend - Rs - 8.0000 Per Share", 8.0),
        ("Dividend - Re 0.50 Per Share", 0.5),
        ("Dividend - 50%", None),
    ],
)
def test_dividends_carry_amounts_but_no_factor(purpose: str, amount: float | None) -> None:
    [p] = classify_purpose(purpose)
    assert p.kind is CAKind.DIVIDEND and p.price_factor is None and p.dividend_inr == amount


@pytest.mark.parametrize(
    "purpose",
    [
        "Rights 1:5 @ Premium Rs 90/-",
        "Demerger",
        "Scheme Of Arrangement",
        "Capital Reduction",
        "Bonus",  # ratio missing
        "Face Value Split (Sub-Division)",  # values missing
        "Face Value Split - From Rs 2/- To Rs 10/-",  # direction wrong for a split
    ],
)
def test_unreadable_or_complex_actions_are_held_for_review(purpose: str) -> None:
    assert [p.kind for p in classify_purpose(purpose)] == [CAKind.REVIEW]


def test_combined_purposes_split_on_slash_but_not_on_rs_dash() -> None:
    parts = classify_purpose(
        "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 5/- Per Share"
        "/Interim Dividend - Rs 3 Per Share"
    )
    assert [p.kind for p in parts] == [CAKind.SPLIT, CAKind.DIVIDEND]
    assert parts[0].price_factor == pytest.approx(0.5)
    assert [p.kind for p in classify_purpose("Annual General Meeting")] == [CAKind.INFO]
    for text in ("Buy Back", "Buyback", "Interest Payment"):  # NSE wording seen in real files
        assert [p.kind for p in classify_purpose(text)] == [CAKind.INFO]


def _row(sym: str, purpose: str, series: str = "EQ", ex: date = EX_DAY) -> CorporateActionRow:
    return CorporateActionRow(sym, series, f"{sym} LTD", purpose, 10.0, ex, ex)


def test_resolve_dedupes_series_and_applies_overrides() -> None:
    rows = [
        _row("AAA", "Bonus 1:1"),
        _row("AAA", "Bonus 1:1", series="BE"),
        _row("BBB", "Rights 1:5 @ Premium Rs 90/-"),
        _row("CCC", "Dividend - Rs 2 Per Share"),
    ]
    actions = resolve(rows)
    assert [(a.symbol, a.status) for a in actions] == [
        ("AAA", Resolution.APPLIED),
        ("BBB", Resolution.REVIEW),
        ("CCC", Resolution.INFO),
    ]
    fixed = resolve(
        rows,
        [
            Override(
                symbol="bbb", ex_date=EX_DAY, price_factor=0.95, reason="TERP from NSE circular"
            ),
            Override(symbol="DDD", ex_date=EX_DAY, price_factor=0.5, reason="not in NSE file yet"),
        ],
    )
    bbb = [a for a in fixed if a.symbol == "BBB"]
    assert len(bbb) == 1 and bbb[0].status is Resolution.APPLIED and bbb[0].source == "OVERRIDE"
    assert bbb[0].price_factor == 0.95 and bbb[0].note == "TERP from NSE circular"
    assert any(a.symbol == "DDD" and a.source == "OVERRIDE" for a in fixed)


def test_override_requires_reason_and_positive_factor() -> None:
    with pytest.raises(ValidationError):
        Override(symbol="X", ex_date=EX_DAY, price_factor=0.5, reason="")
    with pytest.raises(ValidationError):
        Override(symbol="X", ex_date=EX_DAY, price_factor=0, reason="a long enough reason")


# --- parser ----------------------------------------------------------------------------


def test_parser_reads_nse_layout() -> None:
    data = ca_csv(
        [
            ca_line("kap", "Bonus 4:1"),
            ca_line("NOEX", "Bonus 1:1", ex="-"),
            ca_line("BAD", "Bonus 1:1", ex="31-Foo-2026"),
            ca_line("DIV", "Dividend - Rs 2 Per Share", ex="09-Dec-2026"),
        ]
    )
    assert looks_like_corporate_actions(data)
    parsed = parse_corporate_actions(data)
    assert parsed.total_rows == 4 and parsed.no_ex_date == 1
    assert [r.symbol for r in parsed.rows] == ["KAP", "DIV"]
    assert parsed.rows[0].ex_date == EX_DAY and parsed.rows[0].face_value == 10.0
    assert len(parsed.unreadable) == 1 and "BAD" in parsed.unreadable[0]


def test_parser_refuses_wrong_columns_and_bhavcopy_is_not_sniffed() -> None:
    with pytest.raises(CorporateActionsFormatError, match="EX-DATE"):
        parse_corporate_actions(b"SYMBOL,SERIES,PURPOSE\nA,EQ,Bonus 1:1\n")
    assert not looks_like_corporate_actions(b"TradDt,BizDt,Sgmt\n2026-12-09,2026-12-09,CM\n")


# --- ingestion -------------------------------------------------------------------------


def _drop(env: Env, name: str, data: bytes) -> None:
    p = env.paths.inbox / name
    p.write_bytes(data)
    os.utime(p, (1_000_000_000, 1_000_000_000))


def test_inbox_ingests_corporate_actions_and_dedupes_overlaps(env: Env) -> None:
    _drop(env, "CF-CA-equities-01-12-2026-to-10-12-2026.csv", ca_csv([ca_line("KAP", "Bonus 4:1")]))
    [r] = env.proc.process_all()
    assert r.status == "ACCEPTED" and r.trade_date is None
    assert (env.paths.archive / "corporate-actions").is_dir()
    _drop(
        env,
        "CF-CA-equities-05-12-2026-to-11-12-2026.csv",
        ca_csv([ca_line("KAP", "Bonus 4:1"), ca_line("RGT", "Rights 1:5 @ Premium Rs 90/-")]),
    )
    [r2] = env.proc.process_all()
    assert "1 new, 1 already known, 1 need review" in r2.detail
    [ev] = [e for e in env.events() if e.payload.get("known_rows") == 1]
    assert ev.payload["kinds"] == {"BONUS": 1, "REVIEW": 1}
    assert MarketReader(env.market).accepted_dates() == []  # CA files carry no trade date


def test_inbox_rejects_mostly_unreadable_corporate_actions(env: Env) -> None:
    lines = [ca_line(f"S{i}", "Bonus 1:1", ex="99-Xyz-2026") for i in range(10)]
    _drop(env, "CF-CA-bad.csv", ca_csv([*lines, ca_line("OK", "Bonus 1:1")]))
    [r] = env.proc.process_all()
    assert r.status == "REJECTED" and "unreadable" in r.detail


# --- adjustment ------------------------------------------------------------------------

DAY1 = row("KAP", 670.8, 700.0, 660.0, 691.9, 670.8, 1000, d=TRADE_DAY)
DAY2 = row("KAP", 138.05, 152.2, 138.05, 152.15, 691.9, 5000, d=EX_DAY)


def _two_days(env: Env, ca: list[str] | None) -> None:
    env.ingest(TRADE_DAY, [DAY1])
    env.now = env.now.replace(day=10)
    env.ingest(EX_DAY, [DAY2])
    if ca is not None:
        _drop(env, "CF-CA.csv", ca_csv(ca))
        [r] = env.proc.process_all()
        assert r.status == "ACCEPTED"


def test_bonus_is_back_adjusted_and_returns_are_preserved(env: Env) -> None:
    _two_days(env, [ca_line("KAP", "Bonus 4:1")])
    assert env.exporter.sync().corporate_actions == 1
    assert env.exporter.verify() == []
    reader = env.reader()
    try:
        d1, d2 = reader.adjusted_bars(TRADE_DAY, EX_DAY, symbols=["KAP"]).to_pylist()
        assert d1["close"] == 691.9  # raw is never changed
        assert d1["adj_close"] == pytest.approx(691.9 * 0.2)
        assert d1["adj_volume"] == pytest.approx(1000 / 0.2)
        assert d2["adj_factor"] == 1.0 and d2["adj_close"] == 152.15
        assert d2["adj_close"] / d1["adj_close"] - 1 == pytest.approx(152.15 / 138.38 - 1)
        assert not d1["ca_review"]
        # Point in time: before the ex-date was known, nothing is adjusted.
        [early] = reader.adjusted_bars(TRADE_DAY, TRADE_DAY, symbols=["KAP"]).to_pylist()
        assert early["adj_factor"] == 1.0
        assert reader.adjusted_bars(TRADE_DAY, TRADE_DAY, as_of=EX_DAY, symbols=["KAP"]).column(
            "adj_factor"
        ).to_pylist() == [pytest.approx(0.2)]
        checks = reader.corporate_action_checks()
        assert checks.clean and checks.unexplained == []
    finally:
        reader.close()


def test_strategy_panel_loads_raw_and_adjusted_eq_bars(env: Env) -> None:
    _two_days(env, [ca_line("KAP", "Bonus 4:1")])
    env.exporter.sync()
    reader = env.reader()
    try:
        md = load_market_data(reader, TRADE_DAY, EX_DAY)
    finally:
        reader.close()
    j = md.symbol_index("KAP")
    assert list(md.dates) == [np.datetime64(TRADE_DAY), np.datetime64(EX_DAY)]
    assert md.close[0, j] == 691.9 and md.adj_close[0, j] == pytest.approx(691.9 * 0.2)
    assert md.turnover[0, j] > 0 and not md.ca_review[:, j].any()


def test_lean_panel_load_equals_the_full_query(env: Env) -> None:
    """The panel asks for its columns only, unsorted, with symbols as codes (M10
    memory budget); the result is identical to building it from the full query."""
    _two_days(env, [ca_line("KAP", "Bonus 4:1")])
    env.exporter.sync()
    reader = env.reader()
    try:
        lean = load_market_data(reader, TRADE_DAY, EX_DAY, surveillance=False)
        full = reader.adjusted_bars(TRADE_DAY, EX_DAY, series=("EQ",))
        cols = reader.adjusted_bars(TRADE_DAY, EX_DAY, series=("EQ",), columns=PANEL_COLUMNS)
        loose = reader.adjusted_bars(
            TRADE_DAY, EX_DAY, series=("EQ",), columns=("symbol", "close"), ordered=False
        )
        with pytest.raises(ValueError, match="unknown"):
            reader.adjusted_bars(TRADE_DAY, EX_DAY, columns=("nope",))
    finally:
        reader.close()
    assert cols.column_names == list(PANEL_COLUMNS)
    assert cols.to_pylist() == full.select(list(PANEL_COLUMNS)).to_pylist()
    assert sorted(loose.to_pylist(), key=lambda r: (r["symbol"], r["close"])) == sorted(
        full.select(["symbol", "close"]).to_pylist(), key=lambda r: (r["symbol"], r["close"])
    )
    old = market_data_from_columns(
        {n: full.column(n).to_numpy(zero_copy_only=False) for n in full.column_names}
    )
    assert lean.dates.tolist() == old.dates.tolist()
    assert lean.symbols.tolist() == old.symbols.tolist()
    for name in old.__dataclass_fields__:
        if name not in ("dates", "symbols", "surveillance"):
            np.testing.assert_array_equal(getattr(lean, name), getattr(old, name), err_msg=name)


def test_missing_corporate_action_shows_as_unexplained_jump(env: Env) -> None:
    _two_days(env, None)
    env.exporter.sync()
    reader = env.reader()
    try:
        [u] = reader.corporate_action_checks().unexplained
        assert u["symbol"] == "KAP" and u["move"] == pytest.approx(152.15 / 691.9 - 1)
    finally:
        reader.close()


def test_wrong_factor_is_reported_as_mismatch(env: Env) -> None:
    _two_days(env, [ca_line("KAP", "Bonus 1:1")])  # would explain -50 %, not -80 %
    env.exporter.sync()
    reader = env.reader()
    try:
        checks = reader.corporate_action_checks()
        [m] = checks.mismatches
        assert m["symbol"] == "KAP" and m["gap"] == pytest.approx(138.05 / (691.9 * 0.5) - 1)
        assert not checks.clean
    finally:
        reader.close()


def test_review_marks_bars_and_override_resolves_it(env: Env, tmp_path: Path) -> None:
    _two_days(env, [ca_line("KAP", "Rights 4:1 @ Premium Rs 10/-")])
    overrides = tmp_path / "overrides.json"
    exporter = HistoryExporter(env.market, env.history, overrides)
    exporter.sync()
    reader = env.reader()
    try:
        bars = reader.adjusted_bars(TRADE_DAY, EX_DAY, symbols=["KAP"]).to_pylist()
        assert [b["ca_review"] for b in bars] == [True, True]
        assert [b["adj_factor"] for b in bars] == [1.0, 1.0]  # never guessed
        assert len(reader.corporate_action_checks().review) == 1
    finally:
        reader.close()

    overrides.write_text(
        json.dumps(
            {
                "overrides": [
                    {
                        "symbol": "KAP",
                        "ex_date": "2026-12-10",
                        "price_factor": 0.2,
                        "reason": "owner checked NSE circular: treated as 4:1 bonus",
                    }
                ]
            }
        )
    )
    assert "corporate actions: stale (new rows or overrides changed)" in exporter.verify()
    assert exporter.sync().corporate_actions == 1
    reader = env.reader()
    try:
        d1, _ = reader.adjusted_bars(TRADE_DAY, EX_DAY, symbols=["KAP"]).to_pylist()
        assert d1["adj_factor"] == pytest.approx(0.2) and not d1["ca_review"]
        assert reader.corporate_action_checks().clean
    finally:
        reader.close()


def test_rules_version_is_part_of_the_export_fingerprint(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _two_days(env, [ca_line("KAP", "Bonus 4:1")])
    env.exporter.sync()
    assert env.exporter.verify() == []
    monkeypatch.setattr("growalgo.storage.history.RULES_VERSION", 999)
    assert any("stale" in p for p in env.exporter.verify())
    assert env.exporter.sync().corporate_actions == 1


def test_invalid_overrides_keep_previous_export(env: Env, tmp_path: Path) -> None:
    _two_days(env, [ca_line("KAP", "Bonus 4:1")])
    overrides = tmp_path / "overrides.json"
    exporter = HistoryExporter(env.market, env.history, overrides)
    exporter.sync()
    before = (env.history / "corporate_actions.parquet").read_bytes()
    overrides.write_text('{"overrides": [{"symbol": "KAP"}]}')
    result = exporter.sync()
    assert result.ca_error is not None and "invalid" in result.ca_error
    assert (env.history / "corporate_actions.parquet").read_bytes() == before
    assert any("stale" in p for p in exporter.verify())


def test_reader_tolerates_database_from_before_m6(tmp_path: Path) -> None:
    """The owner's market.db predates the corporate_actions table until P1 reopens it."""
    db = tmp_path / "market.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE daily_bars (trade_date TEXT, file_sha256 TEXT);"
        "CREATE TABLE bar_findings (file_sha256 TEXT);"
    )
    conn.close()
    exporter = HistoryExporter(db, tmp_path / "history")
    assert exporter.sync().corporate_actions == 0
    assert exporter.verify() == []
