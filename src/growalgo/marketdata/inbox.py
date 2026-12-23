"""Inbox ingestion: owner-downloaded NSE files -> validated bars in market.db.

Flow for each file in ``data/inbox/`` (services: market-scanner receives,
data-validator judges):

1. Skip files still being written (browser partial downloads, very recent mtime).
2. SHA-256 the bytes. A file already ingested is moved away without re-processing.
3. Parse (``bhavcopy``) and validate (``validation.bars``).
4. One transaction: file record + accepted bars + findings + events.
5. Only then move the file to ``raw/nse/cm/<year>/`` (accepted) or
   ``quarantine/`` (rejected). If P1 dies between 4 and 5, step 2 finishes the
   move next time: ingestion is idempotent.

NSE's corporate-actions CSV (ADR-0011) arrives the same way. It is recognised
by its header and archived under ``raw/nse/cm/corporate-actions/``. So does
NSE's daily regulatory indicator file (surveillance stages, ADR-0013), archived
under ``raw/nse/cm/surveillance/``.
"""

from __future__ import annotations

import hashlib
import shutil
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from growalgo.domain.calendar import IST, NseCalendar
from growalgo.domain.corporate_actions import CAKind, classify_purpose
from growalgo.marketdata.bhavcopy import BhavcopyFormatError, date_from_filename, parse_bhavcopy
from growalgo.marketdata.corporate_actions import (
    CorporateActionsFormatError,
    looks_like_corporate_actions,
    parse_corporate_actions,
)
from growalgo.marketdata.surveillance import (
    SurveillanceFormatError,
    looks_like_surveillance,
    parse_surveillance,
)
from growalgo.observability.events import EventType, Outcome, RuleEvaluation
from growalgo.observability.ids import new_id
from growalgo.storage.market_db import FileRecord, Finding, MarketDB, Tx
from growalgo.validation.bars import ValidationReport, validate

SCANNER = "market-scanner"
VALIDATOR = "data-validator"
SUPPORTED = (".csv", ".zip")
PARTIAL = (".crdownload", ".part", ".download", ".tmp")
SETTLE_SECONDS = 3.0
MAX_FILE_BYTES = 128 * 1024 * 1024
FINDING_SAMPLE = 20
CA_MAX_UNREADABLE = 0.05
SURV_MIN_ROWS = 500  # a full NSE file lists about 3,600 securities
SURV_MAX_UNREADABLE = 0.01


@dataclass(frozen=True, slots=True)
class InboxPaths:
    inbox: Path
    archive: Path
    quarantine: Path

    @classmethod
    def under(cls, data_dir: Path) -> InboxPaths:
        return cls(data_dir / "inbox", data_dir / "raw" / "nse" / "cm", data_dir / "quarantine")

    def ensure(self) -> None:
        for p in (self.inbox, self.archive, self.quarantine):
            p.mkdir(parents=True, exist_ok=True, mode=0o700)


@dataclass(frozen=True, slots=True)
class _Incoming:
    path: Path
    sha: str
    now: datetime
    trace: str


@dataclass(frozen=True, slots=True)
class IngestResult:
    file_name: str
    status: str  # ACCEPTED | REJECTED | ALREADY_INGESTED
    trade_date: date | None
    detail: str


def _move(src: Path, dest_dir: Path, sha256: str) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest = dest_dir / src.name
    if dest.exists():
        dest = dest_dir / f"{sha256[:12]}_{src.name}"
    shutil.move(str(src), dest)
    return dest


def _rule_counts(findings: list[Finding]) -> dict[str, int]:
    return dict(Counter(f.rule_id for f in findings))


class InboxProcessor:
    def __init__(
        self,
        db: MarketDB,
        paths: InboxPaths,
        calendar: NseCalendar,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._db = db
        self._paths = paths
        self._cal = calendar
        self._clock = clock
        self._wall = wall

    def pending(self) -> list[Path]:
        if not self._paths.inbox.is_dir():
            return []
        out = []
        for p in sorted(self._paths.inbox.iterdir()):
            if not p.is_file() or p.name.startswith("."):
                continue
            if p.suffix.lower() in PARTIAL:
                continue
            if self._wall() - p.stat().st_mtime < SETTLE_SECONDS:
                continue  # still being written
            out.append(p)
        return out

    def ignored_folders(self) -> list[str]:
        """Folders in the inbox. P1 reads only files placed directly in it."""
        if not self._paths.inbox.is_dir():
            return []
        return sorted(
            p.name for p in self._paths.inbox.iterdir() if p.is_dir() and not p.name.startswith(".")
        )

    def process_all(self) -> list[IngestResult]:
        return [self.process(p) for p in self.pending()]

    def process(self, path: Path) -> IngestResult:
        now = self._clock()
        if path.suffix.lower() not in SUPPORTED:
            return self._reject_unreadable(
                path, now, "file.type", "only .csv or .zip bhavcopy files are accepted"
            )
        if path.stat().st_size > MAX_FILE_BYTES:
            return self._reject_unreadable(path, now, "file.size", "file is implausibly large")
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if self._db.file_known(sha):
            _move(path, self._paths.archive / "already-ingested", sha)
            return IngestResult(
                path.name, "ALREADY_INGESTED", None, "identical file was ingested before"
            )

        inc = _Incoming(path, sha, now, new_id())
        if path.suffix.lower() == ".csv" and looks_like_corporate_actions(data):
            return self._corporate_actions(inc, data)
        if path.suffix.lower() == ".csv" and looks_like_surveillance(data):
            return self._surveillance(inc, data)
        return self._bhavcopy(inc, data)

    def _bhavcopy(self, inc: _Incoming, data: bytes) -> IngestResult:
        path, sha, now, trace = inc.path, inc.sha, inc.now, inc.trace
        name_date = date_from_filename(path.name)
        try:
            parsed = parse_bhavcopy(path.name, data)
        except BhavcopyFormatError as exc:
            return self._reject_file(
                _Incoming(path, sha, now, trace),
                name_date,
                0,
                [RuleEvaluation(rule_id="file.format", passed=False, message=str(exc)[:300])],
            )

        today = now.astimezone(IST).date()
        report = validate(parsed, name_date=name_date, today=today, calendar=self._cal)
        checks = list(report.file_checks)
        existing = self._db.accepted_file_for(parsed.trade_date)
        checks.append(
            RuleEvaluation(
                rule_id="file.not_revision",
                passed=existing is None,
                message="No other file accepted for this trade date"
                + (
                    ""
                    if existing is None
                    else "; a different file was already accepted, review manually"
                ),
            )
        )
        if not all(c.passed for c in checks):
            return self._reject_file(
                _Incoming(path, sha, now, trace), parsed.trade_date, parsed.total_rows, checks
            )
        return self._accept(
            _Incoming(path, sha, now, trace),
            report,
            parsed.total_rows,
            parsed.skipped_series,
            checks,
        )

    def _corporate_actions(self, inc: _Incoming, data: bytes) -> IngestResult:
        try:
            parsed = parse_corporate_actions(data)
        except CorporateActionsFormatError as exc:
            return self._reject_file(
                inc,
                None,
                0,
                [RuleEvaluation(rule_id="file.format", passed=False, message=str(exc)[:300])],
            )
        share = len(parsed.unreadable) / parsed.total_rows if parsed.total_rows else 1.0
        checks = [
            RuleEvaluation(
                rule_id="ca.has_rows",
                passed=parsed.total_rows > 0,
                actual=parsed.total_rows,
                threshold=1,
                message=f"{parsed.total_rows} corporate-action row(s)",
            ),
            RuleEvaluation(
                rule_id="ca.max_unreadable_share",
                passed=share <= CA_MAX_UNREADABLE,
                actual=round(share, 4),
                threshold=CA_MAX_UNREADABLE,
                message=f"{len(parsed.unreadable)} unreadable row(s)",
            ),
        ]
        if not all(c.passed for c in checks):
            return self._reject_file(inc, None, parsed.total_rows, checks)
        path, sha, now, trace = inc.path, inc.sha, inc.now, inc.trace
        kinds: Counter[str] = Counter()
        review: list[str] = []
        for r in parsed.rows:
            for p in classify_purpose(r.purpose):
                kinds[p.kind.value] += 1
                if p.kind is CAKind.REVIEW and len(review) < FINDING_SAMPLE:
                    review.append(f"{r.symbol} {r.ex_date.isoformat()}: {p.segment}"[:200])
        with self._db.transaction() as tx:
            parent = self._received(tx, path.name, trace, path.stat().st_size)
            summary = (
                f"{len(parsed.rows)} action(s) with ex-date, {kinds.get('REVIEW', 0)} need review,"
                f" {parsed.no_ex_date} without ex-date, {len(parsed.unreadable)} unreadable"
            )
            # The file row must exist first: corporate_actions references it.
            tx.add_file(
                FileRecord(
                    sha,
                    path.name,
                    None,
                    now,
                    "ACCEPTED",
                    parsed.total_rows,
                    len(parsed.rows),
                    len(parsed.unreadable),
                    kinds.get("REVIEW", 0),
                    summary,
                    trace,
                )
            )
            new = tx.add_corporate_actions(parsed.rows, sha)
            detail = (
                f"Corporate actions: {new} new, {len(parsed.rows) - new} already known,"
                f" {kinds.get('REVIEW', 0)} need review, {parsed.no_ex_date} without ex-date"
            )
            tx.emit(
                source=VALIDATOR,
                type=EventType.DATA_FETCHED,
                outcome=Outcome.OK,
                summary=f"{detail} ({path.name})"[:500],
                trace_id=trace,
                parent_event_id=parent,
                payload={
                    "file_name": path.name,
                    "sha256": sha,
                    "dataset": "corporate_actions",
                    "new_rows": new,
                    "known_rows": len(parsed.rows) - new,
                    "no_ex_date": parsed.no_ex_date,
                    "kinds": dict(kinds),
                    "review_sample": review,
                    "unreadable_sample": parsed.unreadable[:FINDING_SAMPLE],
                    "rule_evaluations": [c.model_dump(mode="json") for c in checks],
                },
            )
        _move(path, self._paths.archive / "corporate-actions", sha)
        return IngestResult(path.name, "ACCEPTED", None, detail)

    def _surveillance(self, inc: _Incoming, data: bytes) -> IngestResult:
        path, sha, now, trace = inc.path, inc.sha, inc.now, inc.trace
        try:
            parsed = parse_surveillance(path.name, data)
        except SurveillanceFormatError as exc:
            return self._reject_file(
                inc,
                None,
                0,
                [RuleEvaluation(rule_id="file.format", passed=False, message=str(exc)[:300])],
            )
        today = now.astimezone(IST).date()
        share = len(parsed.unreadable) / parsed.total_rows if parsed.total_rows else 1.0
        stored = {(r.symbol, r.series): r for r in self._db.surveillance_for(parsed.as_of)}
        conflicts = [
            f"{r.symbol} {r.series}"
            for r in parsed.rows
            if (old := stored.get((r.symbol, r.series))) is not None and old != r
        ]
        checks = [
            RuleEvaluation(
                rule_id="surv.trading_day",
                passed=self._cal.is_trading_day(parsed.as_of) and parsed.as_of <= today,
                message=f"file date {parsed.as_of.isoformat()} is a past or current trading day",
            ),
            RuleEvaluation(
                rule_id="surv.min_rows",
                passed=parsed.total_rows >= SURV_MIN_ROWS,
                actual=parsed.total_rows,
                threshold=SURV_MIN_ROWS,
                message=f"{parsed.total_rows} securities listed",
            ),
            RuleEvaluation(
                rule_id="surv.max_unreadable_share",
                passed=share <= SURV_MAX_UNREADABLE,
                actual=round(share, 4),
                threshold=SURV_MAX_UNREADABLE,
                message=f"{len(parsed.unreadable)} unreadable row(s)",
            ),
            RuleEvaluation(
                rule_id="surv.not_revision",
                passed=not conflicts,
                actual=len(conflicts),
                threshold=0,
                message="no conflict with flags already stored for this date"
                + ("" if not conflicts else f"; differs for {', '.join(conflicts[:5])}"),
            ),
        ]
        if not all(c.passed for c in checks):
            return self._reject_file(inc, None, parsed.total_rows, checks)
        flagged = [r for r in parsed.rows if r.flagged]
        by_measure: Counter[str] = Counter(m for r in flagged for m in r.stages())
        with self._db.transaction() as tx:
            parent = self._received(tx, path.name, trace, path.stat().st_size)
            summary = (
                f"surveillance flags as of {parsed.as_of.isoformat()}: {len(parsed.rows)}"
                f" securities, {len(flagged)} flagged, {len(parsed.unreadable)} unreadable"
            )
            # trade_date stays NULL: this file must not count as the bhavcopy for its date.
            tx.add_file(
                FileRecord(
                    sha,
                    path.name,
                    None,
                    now,
                    "ACCEPTED",
                    parsed.total_rows,
                    len(parsed.rows),
                    len(parsed.unreadable),
                    len(flagged),
                    summary,
                    trace,
                )
            )
            new = tx.add_surveillance(parsed.rows, sha)
            detail = (
                f"Surveillance {parsed.as_of.isoformat()}: {len(flagged)} flagged of"
                f" {len(parsed.rows)}, {new} new row(s)"
            )
            tx.emit(
                source=VALIDATOR,
                type=EventType.DATA_FETCHED,
                outcome=Outcome.OK,
                summary=f"{detail} ({path.name})"[:500],
                trace_id=trace,
                parent_event_id=parent,
                payload={
                    "file_name": path.name,
                    "sha256": sha,
                    "dataset": "surveillance",
                    "as_of": parsed.as_of.isoformat(),
                    "new_rows": new,
                    "flagged": len(flagged),
                    "by_measure": dict(by_measure),
                    "unreadable_sample": parsed.unreadable[:FINDING_SAMPLE],
                    "rule_evaluations": [c.model_dump(mode="json") for c in checks],
                },
            )
        _move(path, self._paths.archive / "surveillance", sha)
        return IngestResult(path.name, "ACCEPTED", None, detail)

    # --- outcomes ----------------------------------------------------------------

    def _received(self, tx: Tx, name: str, trace: str, size: int) -> str:
        ev = tx.emit(
            source=SCANNER,
            type=EventType.DATA_FETCHED,
            outcome=Outcome.OK,
            summary=f"Received {name} from the inbox"[:500],
            trace_id=trace,
            payload={"file_name": name, "bytes": size, "origin": "owner download (manual inbox)"},
        )
        return ev.event_id

    def _reject_unreadable(
        self, path: Path, now: datetime, rule: str, message: str
    ) -> IngestResult:
        sha = hashlib.sha256(
            path.read_bytes() if path.stat().st_size <= MAX_FILE_BYTES else path.name.encode()
        ).hexdigest()
        if self._db.file_known(sha):
            _move(path, self._paths.quarantine, sha)
            return IngestResult(
                path.name, "ALREADY_INGESTED", None, "identical file was handled before"
            )
        return self._reject_file(
            _Incoming(path, sha, now, new_id()),
            None,
            0,
            [RuleEvaluation(rule_id=rule, passed=False, message=message)],
        )

    def _reject_file(
        self,
        inc: _Incoming,
        trade_date: date | None,
        total_rows: int,
        checks: list[RuleEvaluation],
    ) -> IngestResult:
        path, sha, now, trace = inc.path, inc.sha, inc.now, inc.trace
        failed = [c for c in checks if not c.passed]
        detail = "; ".join(c.message for c in failed)[:500]
        with self._db.transaction() as tx:
            parent = self._received(tx, path.name, trace, path.stat().st_size)
            tx.add_file(
                FileRecord(
                    sha, path.name, trade_date, now, "REJECTED", total_rows, 0, 0, 0, detail, trace
                )
            )
            tx.emit(
                source=VALIDATOR,
                type=EventType.DATA_REJECTED,
                outcome=Outcome.REJECTED,
                summary=f"Rejected {path.name}: {failed[0].rule_id if failed else 'invalid'}"[:500],
                trace_id=trace,
                parent_event_id=parent,
                payload={
                    "file_name": path.name,
                    "sha256": sha,
                    "trade_date": trade_date.isoformat() if trade_date else None,
                    "rule_evaluations": [c.model_dump(mode="json") for c in checks],
                },
            )
        _move(path, self._paths.quarantine, sha)
        return IngestResult(path.name, "REJECTED", trade_date, detail)

    def _accept(
        self,
        inc: _Incoming,
        report: ValidationReport,
        total_rows: int,
        skipped: dict[str, int],
        checks: list[RuleEvaluation],
    ) -> IngestResult:
        path, sha, now, trace = inc.path, inc.sha, inc.now, inc.trace
        d = report.trade_date
        rejected = [
            Finding(f.symbol, f.series, "REJECTED", f.rule_id, f.message) for f in report.rejected
        ]
        flagged = [
            Finding(f.symbol, f.series, "FLAGGED", f.rule_id, f.message) for f in report.flagged
        ]
        detail = (
            f"{len(report.accepted)} bars accepted, {len(rejected)} rejected,"
            f" {len(flagged)} flagged"
        )
        with self._db.transaction() as tx:
            parent = self._received(tx, path.name, trace, path.stat().st_size)
            tx.add_file(
                FileRecord(
                    sha,
                    path.name,
                    d,
                    now,
                    "ACCEPTED",
                    total_rows,
                    len(report.accepted),
                    len(rejected),
                    len(flagged),
                    detail,
                    trace,
                )
            )
            tx.add_bars(report.accepted, sha)
            tx.add_findings(rejected + flagged, sha)
            closed = tx.emit(
                source=VALIDATOR,
                type=EventType.BAR_CLOSED,
                outcome=Outcome.OK,
                summary=f"Daily bars for {d.isoformat()}: {detail}",
                trace_id=trace,
                parent_event_id=parent,
                payload={
                    "trade_date": d.isoformat(),
                    "file_name": path.name,
                    "sha256": sha,
                    "accepted": len(report.accepted),
                    "rejected": len(rejected),
                    "flagged": len(flagged),
                    "skipped_series": dict(skipped),
                    "flag_counts": _rule_counts(flagged),
                    "rule_evaluations": [c.model_dump(mode="json") for c in checks],
                },
            )
            if rejected:
                tx.emit(
                    source=VALIDATOR,
                    type=EventType.DATA_REJECTED,
                    outcome=Outcome.REJECTED,
                    summary=f"{len(rejected)} bar(s) rejected in {d.isoformat()} file",
                    trace_id=trace,
                    parent_event_id=closed.event_id,
                    payload={
                        "trade_date": d.isoformat(),
                        "reject_counts": _rule_counts(rejected),
                        "sample": [
                            {
                                "symbol": f.symbol,
                                "series": f.series,
                                "rule_id": f.rule_id,
                                "message": f.message,
                            }
                            for f in rejected[:FINDING_SAMPLE]
                        ],
                    },
                )
        _move(path, self._paths.archive / str(d.year), sha)
        return IngestResult(path.name, "ACCEPTED", d, detail)
