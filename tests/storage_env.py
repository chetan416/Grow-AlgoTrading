"""Shared test environment: a temp data dir with market.db, inbox and history (M5/M6)."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from bhav_fixtures import AFTER_CLOSE, CAL, bhav, good_rows, name_for
from growalgo.domain.modes import TradingMode
from growalgo.marketdata.inbox import InboxPaths, InboxProcessor
from growalgo.storage.history import HistoryExporter, HistoryReader
from growalgo.storage.market_db import MarketDB, MarketReader


class Env:
    def __init__(self, tmp: Path) -> None:
        self.data = tmp
        self.paths = InboxPaths.under(tmp)
        self.paths.ensure()
        self.market = tmp / "market.db"
        self.db = MarketDB(self.market, TradingMode.RESEARCH)
        self.now = AFTER_CLOSE
        self.proc = InboxProcessor(
            self.db, self.paths, CAL, clock=lambda: self.now, wall=lambda: 4_000_000_000.0
        )
        self.history = tmp / "history"
        self.exporter = HistoryExporter(self.market, self.history)
        self.backups = tmp / "backups"

    def ingest(self, d: date, extra: list[str] | None = None) -> None:
        p = self.paths.inbox / name_for(d)
        p.write_bytes(bhav([*good_rows(120, d), *(extra or [])]))
        os.utime(p, (1_000_000_000, 1_000_000_000))
        [r] = self.proc.process_all()
        assert r.status == "ACCEPTED", r.detail

    def reader(self) -> HistoryReader:
        return HistoryReader(self.history, memory_limit_gb=0.5, temp_dir=self.data / "tmp")

    def events(self) -> list:  # type: ignore[type-arg]
        return [e for _, e in MarketReader(self.market).events_after(0)]
