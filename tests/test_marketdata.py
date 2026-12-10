"""M4: bhavcopy parsing, bar validation, calendar, inbox ingestion, P1 service.

Files here are synthetic, deterministic UDiFF-shaped fixtures (no real market
data, no randomness).
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import zipfile
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from growalgo.domain.calendar import IST, HolidayYear, NseCalendar
from growalgo.domain.modes import TradingMode
from growalgo.marketdata.bhavcopy import (
    BhavcopyFormatError,
    date_from_filename,
    parse_bhavcopy,
)
from growalgo.marketdata.inbox import InboxPaths, InboxProcessor
from growalgo.marketdata.service import P1Service
from growalgo.observability.events import EventType, Outcome
from growalgo.storage.control_db import ControlDB
from growalgo.storage.market_db import MarketDB, MarketReader
from growalgo.validation.bars import validate

HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,"
    "FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,"
    "LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,"
    "TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
)
TRADE_DAY = date(2026, 12, 9)  # a Wednesday
AFTER_CLOSE = datetime(2026, 12, 9, 20, 0, tzinfo=IST)
CAL = NseCalendar({2026: HolidayYear(2026, True, "test", {date(2026, 12, 25): "Christmas"})})


def row(  # noqa: PLR0913, PLR0917 - fixture builder
    sym: str,
    o: float,
    h: float,
    lo: float,
    c: float,
    prev: float,
    vol: int = 1000,
    *,
    d: date = TRADE_DAY,
    series: str = "EQ",
    isin: str | None = None,
) -> str:
    isin = isin or f"INE{zlib.crc32(sym.encode()) % 10**6:06d}01{len(sym) % 10}"
    return (
        f"{d.isoformat()},{d.isoformat()},CM,NSE,STK,1,{isin},{sym},{series},,,,,{sym} LTD,"
        f"{o},{h},{lo},{c},{c},{prev},,,,,{vol},{vol * c},{vol // 10},F1,1,,,,,"
    )


def good_rows(n: int = 120, d: date = TRADE_DAY) -> list[str]:
    return [row(f"SYM{i:04d}", 100 + i, 105 + i, 95 + i, 101 + i, 100 + i, d=d) for i in range(n)]


def bhav(rows: list[str]) -> bytes:
    return ("\n".join([HEADER, *rows]) + "\n").encode()


def name_for(d: date, zipped: bool = False) -> str:
    return f"BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv" + (".zip" if zipped else "")


def zipped(csv_name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(csv_name, data)
    return buf.getvalue()


# --- parser -------------------------------------------------------------------------


def test_parse_csv_and_zip_identically() -> None:
    data = bhav([*good_rows(3), row("GOLDBEES", 1, 1, 1, 1, 1, series="ETF")])
    a = parse_bhavcopy(name_for(TRADE_DAY), data)
    b = parse_bhavcopy(name_for(TRADE_DAY, True), zipped(name_for(TRADE_DAY), data))
    assert a.trade_date == b.trade_date == TRADE_DAY
    assert (
        [x.symbol for x in a.bars]
        == [x.symbol for x in b.bars]
        == [
            "SYM0000",
            "SYM0001",
            "SYM0002",
        ]
    )
    assert a.skipped_series == {"ETF": 1}
    assert a.total_rows == 4
    assert date_from_filename(name_for(TRADE_DAY, True)) == TRADE_DAY


def test_parse_rejects_wrong_columns_and_mixed_dates() -> None:
    with pytest.raises(BhavcopyFormatError, match="missing columns"):
        parse_bhavcopy("x.csv", b"SYMBOL,OPEN\nA,1\n")
    mixed = bhav([*good_rows(2), *good_rows(1, d=date(2026, 12, 8))])
    with pytest.raises(BhavcopyFormatError, match="more than one trade date"):
        parse_bhavcopy("x.csv", mixed)
    with pytest.raises(BhavcopyFormatError, match="no data rows"):
        parse_bhavcopy("x.csv", bhav([]))


def test_parse_zip_must_hold_one_csv() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.csv", bhav(good_rows(1)))
        zf.writestr("b.csv", bhav(good_rows(1)))
    with pytest.raises(BhavcopyFormatError, match="exactly one"):
        parse_bhavcopy("x.zip", buf.getvalue())
    with pytest.raises(BhavcopyFormatError, match="zip"):
        parse_bhavcopy("x.zip", b"not a zip")


def test_unparseable_row_becomes_issue_not_crash() -> None:
    bad = row("BAD", 1, 2, 1, 1, 1).replace("BAD LTD,1,", "BAD LTD,abc,")
    parsed = parse_bhavcopy("x.csv", bhav([*good_rows(2), bad]))
    assert len(parsed.bars) == 2
    assert [i.symbol for i in parsed.issues] == ["BAD"]


# --- validation ---------------------------------------------------------------------


def test_validation_rejects_impossible_and_flags_suspicious() -> None:
    rows = [
        *good_rows(110),
        row("HIGHLOW", 100, 90, 95, 92, 100),  # high < low
        row("NEGATIVE", 0, 1, 0, 1, 1),
        row("DUP", 10, 11, 9, 10, 10),
        row("DUP", 10, 11, 9, 10, 10),
        row("JUMP", 100, 130, 100, 130, 100),  # +30 %
        row("QUIET", 50, 50, 50, 50, 50, vol=0),
    ]
    report = validate(
        parse_bhavcopy(name_for(TRADE_DAY), bhav(rows)),
        name_date=TRADE_DAY,
        today=TRADE_DAY,
        calendar=CAL,
    )
    assert report.file_ok
    rejected = {(f.symbol, f.rule_id) for f in report.rejected}
    assert rejected == {
        ("HIGHLOW", "bar.ohlc_consistent"),
        ("NEGATIVE", "bar.prices_positive"),
        ("DUP", "bar.unique"),
    }
    flagged = {(f.symbol, f.rule_id) for f in report.flagged}
    assert ("JUMP", "bar.price_jump") in flagged
    assert ("QUIET", "bar.zero_volume") in flagged
    assert {b.symbol for b in report.accepted} >= {"JUMP", "QUIET"}
    assert not {"HIGHLOW", "NEGATIVE", "DUP"} & {b.symbol for b in report.accepted}


@pytest.mark.parametrize(
    ("d", "today", "name_date", "rule"),
    [
        (date(2026, 12, 12), date(2026, 12, 14), date(2026, 12, 12), "file.trading_day"),  # Sat
        (date(2026, 12, 25), date(2026, 12, 28), date(2026, 12, 25), "file.trading_day"),
        (TRADE_DAY, date(2026, 12, 8), TRADE_DAY, "file.not_future"),
        (TRADE_DAY, TRADE_DAY, date(2026, 12, 8), "file.date_matches_name"),
    ],
)
def test_file_level_rules(d: date, today: date, name_date: date, rule: str) -> None:
    report = validate(
        parse_bhavcopy("x.csv", bhav(good_rows(120, d=d))),
        name_date=name_date,
        today=today,
        calendar=CAL,
    )
    assert not report.file_ok
    assert rule in {c.rule_id for c in report.file_checks if not c.passed}
    assert report.accepted == []


def test_truncated_file_rejected() -> None:
    report = validate(
        parse_bhavcopy("x.csv", bhav(good_rows(10))),
        name_date=None,
        today=TRADE_DAY,
        calendar=CAL,
    )
    assert "file.min_equity_rows" in {c.rule_id for c in report.file_checks if not c.passed}


# --- calendar -----------------------------------------------------------------------


def test_expected_latest_trading_day() -> None:
    assert CAL.expected_latest(datetime(2026, 12, 9, 18, 0, tzinfo=IST)) == date(2026, 12, 8)
    assert CAL.expected_latest(datetime(2026, 12, 9, 19, 30, tzinfo=IST)) == TRADE_DAY
    assert CAL.expected_latest(datetime(2026, 12, 13, 12, 0, tzinfo=IST)) == date(2026, 12, 11)
    # Christmas Friday: Monday morning expects Thursday's file
    assert CAL.expected_latest(datetime(2026, 12, 28, 9, 0, tzinfo=IST)) == date(2026, 12, 24)


def test_bundled_calendar_is_honest_about_completeness() -> None:
    cal = NseCalendar.bundled()
    assert cal.holiday_name(date(2026, 1, 26)) == "Republic Day"
    assert cal.is_verified(2026) is False  # until the owner completes it from NSE's circular


# --- inbox --------------------------------------------------------------------------


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.paths = InboxPaths.under(tmp)
        self.paths.ensure()
        self.db = MarketDB(tmp / "market.db", TradingMode.RESEARCH)
        self.now = AFTER_CLOSE
        self.proc = InboxProcessor(
            self.db, self.paths, CAL, clock=lambda: self.now, wall=lambda: 4_000_000_000.0
        )
        self.reader = MarketReader(tmp / "market.db")

    def drop(self, name: str, data: bytes) -> Path:
        p = self.paths.inbox / name
        p.write_bytes(data)
        os.utime(p, (1_000_000_000, 1_000_000_000))  # settled long ago
        return p

    def events(self) -> list:  # type: ignore[type-arg]
        return [e for _, e in self.reader.events_after(0)]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_accepts_file_stores_bars_and_traces_it(env: Env) -> None:
    rows = [*good_rows(120), row("HIGHLOW", 100, 90, 95, 92, 100)]
    env.drop(name_for(TRADE_DAY, True), zipped(name_for(TRADE_DAY), bhav(rows)))
    [r] = env.proc.process_all()
    assert r.status == "ACCEPTED"
    assert r.trade_date == TRADE_DAY
    assert env.reader.bar_count() == 120
    assert env.reader.accepted_dates() == [TRADE_DAY]
    assert list(env.paths.inbox.iterdir()) == []
    assert (env.paths.archive / "2026" / name_for(TRADE_DAY, True)).exists()
    evs = env.events()
    assert [e.type for e in evs] == [
        EventType.DATA_FETCHED,
        EventType.BAR_CLOSED,
        EventType.DATA_REJECTED,
    ]
    assert len({e.trace_id for e in evs}) == 1
    assert evs[1].parent_event_id == evs[0].event_id
    assert evs[1].payload["accepted"] == 120
    assert evs[2].payload["reject_counts"] == {"bar.ohlc_consistent": 1}
    [f] = env.reader.files()
    assert [x.rule_id for x in env.reader.findings(f.sha256)] == ["bar.ohlc_consistent"]


def test_same_file_twice_is_ingested_once(env: Env) -> None:
    data = bhav(good_rows())
    env.drop(name_for(TRADE_DAY), data)
    env.proc.process_all()
    env.drop(name_for(TRADE_DAY), data)
    [r] = env.proc.process_all()
    assert r.status == "ALREADY_INGESTED"
    assert env.reader.bar_count() == 120
    assert len(env.events()) == 2


def test_crash_between_commit_and_move_is_safe(env: Env) -> None:
    p = env.drop(name_for(TRADE_DAY), bhav(good_rows()))
    keep = p.read_bytes()
    env.proc.process_all()
    env.drop(name_for(TRADE_DAY), keep)  # as if the move never happened
    assert env.proc.process_all()[0].status == "ALREADY_INGESTED"
    assert env.reader.bar_count() == 120


def test_revised_file_for_same_date_needs_review(env: Env) -> None:
    env.drop(name_for(TRADE_DAY), bhav(good_rows()))
    env.proc.process_all()
    env.drop(name_for(TRADE_DAY), bhav(good_rows(121)))
    [r] = env.proc.process_all()
    assert r.status == "REJECTED"
    assert "already accepted" in r.detail
    assert env.reader.bar_count() == 120
    assert any(env.paths.quarantine.iterdir())


def test_malformed_and_unsupported_files_are_quarantined(env: Env) -> None:
    env.drop("notes.txt", b"hello")
    env.drop(name_for(TRADE_DAY), b"SYMBOL,OPEN\nA,1\n")
    results = env.proc.process_all()
    assert {r.status for r in results} == {"REJECTED"}
    rejects = [e for e in env.events() if e.type is EventType.DATA_REJECTED]
    rules = {ev["rule_id"] for e in rejects for ev in e.payload["rule_evaluations"]}
    assert {"file.type", "file.format"} <= rules
    assert all(e.outcome is Outcome.REJECTED for e in rejects)
    assert env.reader.bar_count() == 0


def test_partial_and_fresh_downloads_are_left_alone(env: Env) -> None:
    (env.paths.inbox / "x.csv.crdownload").write_bytes(b"partial")
    fresh = env.paths.inbox / name_for(TRADE_DAY)
    fresh.write_bytes(bhav(good_rows()))
    proc = InboxProcessor(
        env.db, env.paths, CAL, clock=lambda: env.now, wall=lambda: fresh.stat().st_mtime + 1
    )
    assert proc.process_all() == []
    assert len(list(env.paths.inbox.iterdir())) == 2


def test_market_tables_are_append_only(env: Env) -> None:
    env.drop(name_for(TRADE_DAY), bhav(good_rows()))
    env.proc.process_all()
    conn = sqlite3.connect(env.tmp / "market.db")
    for sql in (
        "UPDATE daily_bars SET close = 1",
        "DELETE FROM daily_bars",
        "UPDATE ingested_files SET status = 'REJECTED'",
        "DELETE FROM events",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql)
    conn.close()


def test_reader_is_read_only_and_tolerates_missing_db(tmp_path: Path) -> None:
    missing = MarketReader(tmp_path / "nope.db")
    assert missing.events_after(0) == []
    assert missing.heartbeats() == {}
    Env(tmp_path)
    reader = MarketReader(tmp_path / "market.db")
    assert reader.bar_count() == 0
    assert reader._conn is not None
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        reader._conn.execute("DELETE FROM heartbeats")


# --- P1 service ---------------------------------------------------------------------


def make_service(env: Env, control: Path) -> P1Service:
    return P1Service(
        db=env.db,
        processor=env.proc,
        calendar=CAL,
        control_db=control,
        clock=lambda: env.now,
        pid=4242,
    )


def test_service_heartbeats_and_lifecycle(env: Env) -> None:
    svc = make_service(env, env.tmp / "control.db")
    svc.start()
    hb = env.reader.heartbeats()
    assert set(hb) == {"market-scanner", "data-validator"}
    assert hb["market-scanner"].status == "RUNNING"
    assert hb["market-scanner"].pid == 4242
    svc.stop()
    assert env.reader.heartbeats()["market-scanner"].status == "STOPPED"
    types = [e.type for e in env.events()]
    assert types[0] is EventType.SERVICE_STARTED
    assert types[-1] is EventType.SERVICE_STOPPED


def test_pause_command_from_control_center_is_applied(env: Env) -> None:
    control = ControlDB(env.tmp / "control.db")
    pause = control.record_command(
        source="control-center",
        mode=TradingMode.RESEARCH,
        command="PAUSE_SERVICE",
        target="market-scanner",
        reason="test pause",
        summary="pause",
        trace_id="01JF0000000000000000000099",
    )
    control.record_command(
        source="control-center",
        mode=TradingMode.RESEARCH,
        command="PAUSE_SERVICE",
        target="data-validator",
        reason="should be refused",
        summary="pause",
        trace_id="01JF0000000000000000000098",
    )
    svc = make_service(env, env.tmp / "control.db")
    env.drop(name_for(TRADE_DAY), bhav(good_rows()))
    assert svc.tick() == []  # paused before scanning
    assert svc.paused
    assert env.reader.heartbeats()["market-scanner"].status == "PAUSED"
    assert env.reader.bar_count() == 0
    outcomes = [e for e in env.events() if e.type is EventType.OPERATOR_COMMAND]
    assert [(e.source, e.outcome) for e in outcomes] == [
        ("market-scanner", Outcome.OK),
        ("data-validator", Outcome.REJECTED),
    ]
    assert outcomes[0].parent_event_id == pause.event.event_id
    assert outcomes[0].trace_id == pause.event.trace_id
    svc.tick()  # commands are applied once
    assert len([e for e in env.events() if e.type is EventType.OPERATOR_COMMAND]) == 2

    control.record_command(
        source="control-center",
        mode=TradingMode.RESEARCH,
        command="RESUME_SERVICE",
        target="market-scanner",
        reason="test resume",
        summary="resume",
        trace_id="01JF0000000000000000000097",
    )
    [r] = svc.tick()
    assert r.status == "ACCEPTED"
    assert not svc.paused
    control.close()


def test_freshness_stale_once_then_recovered(env: Env) -> None:
    svc = make_service(env, env.tmp / "control.db")
    svc.tick()
    svc.tick()
    stale = [e for e in env.events() if e.type is EventType.FEED_STALE]
    assert len(stale) == 1
    assert stale[0].payload["expected"] == TRADE_DAY.isoformat()
    env.drop(name_for(TRADE_DAY), bhav(good_rows()))
    svc.tick()
    assert [e.type for e in env.events()][-1] is EventType.FEED_RECOVERED
    env.now = AFTER_CLOSE + timedelta(days=1)  # Thursday evening: Thursday's file now due
    svc.tick()
    assert len([e for e in env.events() if e.type is EventType.FEED_STALE]) == 2


def test_control_center_imports_p1_events_once(env: Env) -> None:
    control = ControlDB(env.tmp / "control.db")
    env.drop(name_for(TRADE_DAY), bhav(good_rows()))
    env.proc.process_all()
    batch = env.reader.events_after(0)
    events = [e for _, e in batch]
    assert control.import_events(events, cursor_key="import.market", cursor=batch[-1][0]) == 2
    assert control.import_events(events, cursor_key="import.market", cursor=batch[-1][0]) == 0
    assert control.meta_int("import.market") == batch[-1][0]
    assert [s.event.type for s in control.events()] == [
        EventType.DATA_FETCHED,
        EventType.BAR_CLOSED,
    ]
    control.close()


def test_bundled_holidays_file_is_valid_json() -> None:
    raw = json.loads(
        (
            Path(__file__).resolve().parent.parent / "src/growalgo/domain/nse_holidays.json"
        ).read_text()
    )
    for year in raw["years"].values():
        for d in year["holidays"]:
            assert date.fromisoformat(d).weekday() < 5
