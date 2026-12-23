"""Exchange surveillance flags (ADR-0013, NSE_SURVEILLANCE_LISTS.md policy P1-P6).

The header is copied from NSE's real ``REG1_IND101226.csv`` (owner download,
2026-12-11). Rows are synthetic.
"""

from __future__ import annotations

import dataclasses
import os
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from bhav_fixtures import TRADE_DAY
from growalgo.domain.surveillance import MAX_STALE_SESSIONS
from growalgo.marketdata.surveillance import (
    SurveillanceFormatError,
    date_from_name,
    looks_like_surveillance,
    parse_surveillance,
)
from growalgo.storage.cli import _surveillance_line
from growalgo.storage.eventlog import open_reader
from growalgo.storage.market_db import MarketReader, load_surveillance
from growalgo.storage.panels import load_market_data
from growalgo.strategies.base import ExitReason, OpenPosition
from growalgo.strategies.common import SharedRules, SurveillanceUnavailableError, universe
from growalgo.strategies.market import surveillance_panel
from growalgo.strategies.tf1 import TF1, TF1Config, TF1Params
from storage_env import Env
from strategy_fixtures import build, trend

HEADER = (
    "ScripCode,Symbol,Nse Exclusive,Status,Series,GSM,"
    "Long_Term_Additional_Surveillance_Measure (Long Term ASM),Unsolicited_SMS,"
    "Insolvency_Resolution_Process(IRP),"
    "Short_Term_Additional_Surveillance_Measure (Short Term ASM),Default,ICA,Filler4,Filler5,"
    "Pledge,Add-on_PB,Total Pledge,Social Media Platforms,ESM,Loss making,"
    "The Overall encumbered share in the scrip is more than 50 Percent.,Under BZ/SZ Series"
)
NA = "100"


def line(  # noqa: PLR0913 - fixture builder with keyword options
    sym: str,
    *,
    gsm: str = NA,
    lt: str = NA,
    st: str = NA,
    esm: str = NA,
    irp: str = NA,
    series: str = "EQ",
    trailing: int = 0,
) -> str:
    cells = ["NA", sym, "N", "A", series, gsm, lt, NA, irp, st, NA, NA, "", "", NA, NA, NA]
    cells += [NA, esm, NA, NA, NA]
    return ",".join(cells + [""] * trailing)


def surv_csv(lines: list[str], n_clean: int = 600, trailing: int = 0) -> bytes:
    clean = [line(f"SYM{i:04d}", trailing=trailing) for i in range(n_clean)]
    return ("\n".join([HEADER, *lines, *clean]) + "\n").encode()


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def _drop(env: Env, name: str, data: bytes) -> None:
    p = env.paths.inbox / name
    p.write_bytes(data)
    os.utime(p, (1_000_000_000, 1_000_000_000))


# --- parser --------------------------------------------------------------------------


def test_parser_reads_stages_and_treats_100_as_not_applicable() -> None:
    data = surv_csv(
        [line("ASMLT", lt="2"), line("GSMZERO", gsm="0"), line("IRPCO", irp="1")], n_clean=2
    )
    parsed = parse_surveillance("REG1_IND091226.csv", data)
    assert parsed.as_of == date(2026, 12, 9) and parsed.total_rows == 5
    rows = {r.symbol: r for r in parsed.rows}
    assert rows["ASMLT"].stages() == {"lt_asm": 2} and rows["ASMLT"].flagged
    assert rows["GSMZERO"].stages() == {"gsm": 0}  # stage 0 is still a stage
    assert rows["IRPCO"].stages() == {"irp": 1}
    assert not rows["SYM0000"].flagged and rows["SYM0000"].gsm is None


def test_sniff_recognises_the_nse_header_only() -> None:
    assert looks_like_surveillance(surv_csv([], n_clean=1))
    assert looks_like_surveillance(b"\xef\xbb\xbf" + surv_csv([], n_clean=1))  # with BOM
    assert not looks_like_surveillance(b"SYMBOL,SERIES,PURPOSE,EX-DATE\n")
    assert not looks_like_surveillance(b"TradDt,BizDt,Sgmt,Src,FinInstrmTp\n")


def test_date_comes_from_the_file_name() -> None:
    assert date_from_name("REG1_IND101226.csv") == date(2026, 12, 10)
    assert date_from_name("REG_IND101226.csv") == date(2026, 12, 10)
    assert date_from_name("reg1_ind101226 (1).csv") == date(2026, 12, 10)
    assert date_from_name("surveillance.csv") is None
    assert date_from_name("REG1_IND321326.csv") is None
    with pytest.raises(SurveillanceFormatError, match="no date"):
        parse_surveillance("flags.csv", surv_csv([]))


def test_parser_refuses_missing_columns_and_counts_unreadable_rows() -> None:
    with pytest.raises(SurveillanceFormatError, match="missing columns"):
        parse_surveillance("REG1_IND091226.csv", b"Symbol,Series,GSM\nX,EQ,100\n")
    parsed = parse_surveillance("REG1_IND091226.csv", surv_csv([line("BAD", esm="x")], 3))
    assert len(parsed.rows) == 3 and parsed.unreadable[0].startswith("line 2 BAD")


def test_reg_ind_variant_with_extra_trailing_fields_parses_the_same() -> None:
    a = parse_surveillance("REG1_IND091226.csv", surv_csv([line("F", gsm="2")], 5))
    b = parse_surveillance(
        "REG_IND091226.csv", surv_csv([line("F", gsm="2", trailing=30)], 5, trailing=30)
    )
    assert a.rows == b.rows


# --- inbox ---------------------------------------------------------------------------


def test_inbox_ingests_flags_without_claiming_the_bhavcopy_date(env: Env) -> None:
    _drop(env, "REG1_IND091226.csv", surv_csv([line("FLAG1", lt="1"), line("FLAG2", esm="2")]))
    [r] = env.proc.process_all()
    assert r.status == "ACCEPTED" and r.trade_date is None, r.detail
    assert "2 flagged of 602" in r.detail
    assert (env.paths.archive / "surveillance").is_dir()
    [ev] = [e for e in env.events() if e.payload.get("dataset") == "surveillance"]
    assert ev.payload["by_measure"] == {"lt_asm": 1, "esm": 1}
    env.ingest(TRADE_DAY)  # the bhavcopy for the same date is still accepted
    assert MarketReader(env.market).accepted_dates() == [TRADE_DAY]


def test_same_flags_from_reg_ind_are_deduplicated_and_conflicts_refused(env: Env) -> None:
    _drop(env, "REG1_IND091226.csv", surv_csv([line("FLAG1", lt="1")]))
    env.proc.process_all()
    _drop(env, "REG_IND091226.csv", surv_csv([line("FLAG1", lt="1")], trailing=30))
    [same] = env.proc.process_all()
    assert same.status == "ACCEPTED" and "0 new row(s)" in same.detail
    _drop(env, "REG1_IND091226 (1).csv", surv_csv([line("FLAG1", lt="3")]))
    [conflict] = env.proc.process_all()
    assert conflict.status == "REJECTED" and "differs for FLAG1 EQ" in conflict.detail
    conn = open_reader(env.market)
    try:
        [stored] = [r for r in load_surveillance(conn) if r.symbol == "FLAG1"]
    finally:
        conn.close()
    assert stored.lt_asm == 1  # the first file stands; the conflict waits for review


@pytest.mark.parametrize(
    ("name", "data", "rule"),
    [
        ("REG1_IND121226.csv", surv_csv([]), "trading day"),  # Saturday
        ("REG1_IND091226.csv", surv_csv([], n_clean=50), "securities listed"),
        ("REG1_IND091226.csv", surv_csv([line(f"B{i}", gsm="?") for i in range(20)]), "unreadable"),
        ("REG1_IND.csv", surv_csv([]), "no date"),
    ],
)
def test_inbox_quarantines_untrustworthy_files(env: Env, name: str, data: bytes, rule: str) -> None:
    _drop(env, name, data)
    [r] = env.proc.process_all()
    assert r.status == "REJECTED" and rule in r.detail


# --- export, reader and panel -----------------------------------------------------------


def test_flags_reach_the_strategy_panel_point_in_time(env: Env) -> None:
    env.ingest(TRADE_DAY)  # 120 stocks SYM0000..SYM0119
    _drop(
        env,
        "REG1_IND091226.csv",
        surv_csv([line("SYM0001", gsm="1")], n_clean=0)
        + "\n".join(line(f"SYM{i:04d}") for i in range(2, 600)).encode(),
    )
    env.proc.process_all()
    result = env.exporter.sync()
    assert result.surveillance == 599
    assert env.exporter.verify() == []
    reader = env.reader()
    try:
        assert reader.surveillance(TRADE_DAY, TRADE_DAY).num_rows == 599
        md = load_market_data(reader, TRADE_DAY, TRADE_DAY)
        bare = load_market_data(reader, TRADE_DAY, TRADE_DAY, surveillance=False)
    finally:
        reader.close()
    assert md.surveillance is not None and bare.surveillance is None
    flags = dict(zip(md.symbols.tolist(), md.surveillance[0].tolist(), strict=True))
    assert flags["SYM0001"] is True  # GSM stage 1
    assert flags["SYM0000"] is True  # not in the list: unknown, excluded
    assert flags["SYM0002"] is False


def test_verify_reports_surveillance_not_exported(env: Env) -> None:
    env.ingest(TRADE_DAY)
    env.exporter.sync()
    _drop(env, "REG1_IND091226.csv", surv_csv([]))
    env.proc.process_all()
    assert "surveillance: stale (new files ingested)" in env.exporter.verify()


DATES = np.datetime64("2026-12-01") + np.arange(10)
SYMS = np.array(["AAA", "BBB", "CCC"])


def rows(*items: tuple[str, str, bool]) -> dict[str, np.ndarray]:
    return {
        "as_of": np.array([d for d, _, _ in items], dtype="datetime64[D]"),
        "symbol": np.array([s for _, s, _ in items], dtype=np.str_),
        "flagged": np.array([f for _, _, f in items], dtype=np.bool_),
    }


def test_panel_uses_the_latest_list_and_fails_closed() -> None:
    p = surveillance_panel(
        DATES,
        SYMS,
        rows(
            ("2026-12-02", "AAA", False), ("2026-12-02", "BBB", True), ("2026-12-04", "AAA", True)
        ),
        MAX_STALE_SESSIONS,
    )
    assert p[0].all()  # before any list: unknown
    assert p[1].tolist() == [False, True, True]  # CCC missing from the list
    assert p[3].tolist() == [True, True, True]  # the 12-04 list: AAA now flagged, BBB missing
    assert p[3 + MAX_STALE_SESSIONS].tolist() == [True, True, True]
    fresh = surveillance_panel(DATES, SYMS, rows(("2026-12-01", "AAA", False)), 5)
    assert not fresh[5, 0] and fresh[6, 0]  # 5 sessions old is allowed, 6 is stale
    assert surveillance_panel(DATES, SYMS, rows(), 5).all()


def test_any_flagged_series_excludes_the_stock() -> None:
    both = rows(("2026-12-01", "AAA", False), ("2026-12-01", "AAA", True))
    assert surveillance_panel(DATES, SYMS, both, 5)[0, 0]


# --- universe and strategies ------------------------------------------------------------

RULES = SharedRules(
    min_history_bars=40,
    turnover_window=5,
    min_median_turnover_inr=1e7,
    ca_review_lookback=40,
    regime_sma=20,
    min_index_members=1,
    atr_window=5,
)


def _market() -> np.ndarray:
    p = np.empty(90)
    p[:60] = 100 + 2 * np.sin(np.arange(60) / 3)
    p[60] = 110.0
    p[61:] = np.linspace(112, 150, 29)
    cols = [p] + [trend(90, 100.0, 0.002, 0.005, seed=i) for i in (2, 3, 4)]
    return np.column_stack(cols)


def test_flagged_stock_is_not_entered() -> None:
    md = build(_market(), ["AAA", "BBB", "CCC", "DDD"])
    assert universe(md, RULES)[60, 0]
    assert md.surveillance is not None
    md.surveillance[55:, 0] = True
    assert not universe(md, RULES)[60, 0]
    tf = TF1(TF1Config(version="1.0.0", params=TF1Params(n_breakout=20)), md, RULES)
    assert "AAA" not in [c.symbol for c in tf.entries(60)]


def test_missing_lists_stop_the_strategy_unless_the_backtest_opts_out() -> None:
    md = dataclasses.replace(build(_market(), ["AAA", "BBB", "CCC", "DDD"]), surveillance=None)
    with pytest.raises(SurveillanceUnavailableError):
        universe(md, RULES)
    with pytest.raises(SurveillanceUnavailableError):
        TF1(TF1Config(version="1.0.0", params=TF1Params(n_breakout=20)), md, RULES)
    lax = dataclasses.replace(RULES, require_surveillance=False)
    assert universe(md, lax)[60, 0]


def test_held_position_that_enters_a_list_exits_through_the_universe_rule() -> None:
    md = build(_market(), ["AAA", "BBB", "CCC", "DDD"])
    assert md.surveillance is not None
    md.surveillance[70:, 0] = True  # flagged on day 70; the price keeps rising
    tf = TF1(TF1Config(version="1.0.0", params=TF1Params(n_breakout=20)), md, RULES)
    pos = OpenPosition("tf1", "AAA", md.dates[60], md.dates[61])
    assert tf.check_exit(pos, 73).exit is None
    out = tf.check_exit(pos, 74).exit
    assert out is not None and out.reasons == (ExitReason.LEFT_UNIVERSE,)


def test_status_line_reports_lists_and_staleness() -> None:
    d = [date(2026, 12, 9), date(2026, 12, 10)]
    assert "none yet" in _surveillance_line([], d)
    rows = [
        {"as_of": d[0], "series": "EQ", "flagged": True},
        {"as_of": d[0], "series": "EQ", "flagged": False},
    ]
    assert "1 of 2 EQ stocks flagged" in _surveillance_line(rows, d)
    assert "WARNING 1 session(s) behind" in _surveillance_line(rows, d)
    assert _surveillance_line(rows, d[:1]).endswith("current")
    many = [date(2026, 12, 9 + i) for i in range(10)]
    assert "STALE" in _surveillance_line(rows, many)
