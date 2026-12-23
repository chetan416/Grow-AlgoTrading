"""``quantpilot-paper status``: a read-only summary of the paper books.

Opens ``trading.db`` read-only (it is never created here) and folds the lockout
log with the PAPER limits, as the morning would.
"""

from __future__ import annotations

from datetime import datetime

from growalgo.paper.config import PaperSetup
from growalgo.paper.evening import DONE as EVENING_DONE
from growalgo.paper.morning import BLOCKED, DONE
from growalgo.risk.lockout import fold, view
from growalgo.storage.trading_reader import TradingReader


def status_lines(reader: TradingReader, setup: PaperSetup, *, now: datetime) -> list[str]:
    capital = setup.file.capital_inr
    out = [
        "SIMULATED paper trading (no real orders)",
        "config capital: "
        + ("not set (config/paper.json)" if capital is None else f"Rs {capital:,.0f}"),
    ]
    if reader.stored_mode() is None:
        return [*out, "not started: run `quantpilot-paper start --session YYYY-MM-DD`"]
    if not reader.available:
        return [*out, f"refused: the file holds {reader.stored_mode()} records, not PAPER"]
    account = reader.account()
    if account is None:
        return [*out, "not started: run `quantpilot-paper start --session YYYY-MM-DD`"]
    out.append(f"account: Rs {account[0]:,.0f} from the evening of {account[1]}")
    for label, step in (("last evening", EVENING_DONE), ("last morning", DONE)):
        last = reader.last_session_with(step)
        when = "none yet" if last is None else f"{last[0]} (at {last[1]:%Y-%m-%d %H:%M} UTC)"
        out.append(f"{label}: {when}")
    blocked = reader.last_session_with(BLOCKED)
    if blocked is not None:
        out.append(f"last blocked morning: {blocked[0]}")
    snaps = reader.snapshots(1)
    equity = float(snaps[-1]["equity"]) if snaps else account[0]
    if snaps:
        s = snaps[-1]
        out.append(
            f"equity {equity:,.2f}, cash {float(s['cash']):,.2f} at the close of {s['session']}"
        )
    lv = view(fold(reader.risk_events()), setup.limits, equity)
    causes = ", ".join(lv.causes) or "none"
    exits = "allowed" if lv.exits_allowed else "BLOCKED"
    out.append(f"lockout: {lv.state.value} (exits {exits}); causes: {causes}")
    counts = reader.status_counts()
    if counts:
        out.append("intents: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    out.append(f"as of {now:%Y-%m-%d %H:%M} UTC")
    return out
