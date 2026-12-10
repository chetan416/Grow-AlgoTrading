"""Synthetic, deterministic UDiFF-shaped bhavcopy builders for tests (not market data)."""

from __future__ import annotations

import io
import zipfile
import zlib
from datetime import date, datetime

from growalgo.domain.calendar import IST, HolidayYear, NseCalendar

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
