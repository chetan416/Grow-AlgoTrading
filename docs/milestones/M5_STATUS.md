# M5 — Historical storage

> **Status:** Done (owner approval 2026-12-11) · **Branch:** `feature/trading-engine` · **Decision record:** ADR-0010 (Accepted)

## 1. Objective

Make market data **durable and queryable at backtest scale** within our 16 GB machine:

- History that DuckDB can scan under a memory cap, without touching P1's live database.
- Verified backups, and a restore procedure that has actually been run.
- A single-writer rule enforced by a lock, not by convention.

## 2. What was built

| Area | Files | Notes |
|---|---|---|
| Parquet history | `storage/history.py` (`HistoryExporter`) | One zstd file per month. Rewritten only when the month's fingerprint changes. Atomic temp+fsync+rename. Manifest with checksums. Orphaned months reported, not deleted. Owner-only permissions |
| DuckDB reads | `storage/history.py` (`HistoryReader`) | In-memory DuckDB, `memory_limit` from settings (2 GB) and locked, 4 threads, spill to `data/tmp/duckdb`, bound parameters only, returns Arrow |
| Backups | `storage/backup.py` | `VACUUM INTO` over a read-only connection, integrity check, JSON sidecar (SHA-256, row counts, schema version), 0600, pruning, restore test in a scratch folder |
| Restore | `storage/backup.py`, `storage/cli.py` | Offline only: refuses while `p1.lock` is held or `lsof` shows the file open (fails closed if `lsof` cannot run). Moves db + `-wal` + `-shm` aside |
| Writer lock | `storage/locks.py` | `p1.lock` shared by P1 and the CLI; `flock` cannot go stale |
| P1 housekeeping | `marketdata/housekeeping.py`, `service.py`, `__main__.py` | History sync at start and after accepted files; backups after accepted files and daily; failures reported once; runs while the scanner is paused |
| Inbox | `marketdata/inbox.py`, `service.py` | Folders in `data/inbox/` reported once (`inbox.folder_ignored`), and the count is shown in the scanner heartbeat |
| CLI | `quantpilot-data` (`storage/cli.py`) | `status`, `verify [--all-backups]`, `query`, `sync-history`, `backup`, `restore [--yes]` |
| Config | `config/settings.py` | `GROWALGO_BACKUP_DIR`, `GROWALGO_BACKUP_KEEP` (14) |
| Ops | `docs/operations/BACKUP_AND_RESTORE.md`, `make verify-data` | Runbook, including why the WAL file moves with the database |

No new dependencies: `duckdb` and `pyarrow` were already chosen in ADR-0006. A mypy override covers pyarrow's missing type information.

## 3. Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | Single writer enforced | `test_readers_cannot_write`, `test_p1_lock_excludes_second_writer`, `test_cli_writing_commands_refuse_while_p1_runs` |
| 2 | Restore test | `test_restore_round_trip_moves_old_files_aside` (garbage db + stale WAL → restored, reopened for writing). `verify_backup` restore-tests in a scratch folder. **Run on a copy of the owner's real data:** backup → restore `--yes` → `verify`: all checks passed |
| 3 | Backups capture un-checkpointed data | `test_backup_of_live_wal_database_includes_uncheckpointed_writes` |
| 4 | Damage detected | damaged backup, tampered Parquet, missing manifest (crash) → detected and repaired or refused |
| 5 | History equals `market.db` | `test_sync_exports_exactly_what_market_db_holds`; `verify` on real data: in sync |
| 6 | Memory cap holds | `test_reader_memory_cap_cannot_be_raised`. Real sync of 5,937 bars: 1.4 s, 135 MB peak resident memory |
| 7 | No SQL injection via symbols | `test_reader_symbols_are_parameters_not_sql` |
| 8 | P1 stays up when storage fails | `test_p1_backup_failure_is_reported_once_and_p1_keeps_running` |
| 9 | `make check` green | ruff, mypy (89 files), pytest 339, vitest 55, build, secret scan, smoke |

## 4. Real-data results (copy of the owner's `data/`, 2026-12-11)

- **Parquet:** `2026-12`, 5,937 bars, 280 KB with zstd. `market.db` is 1.5 MB.
- **Backups:** `market.db` 1.5 MB and `control.db` 0.1 MB, both restore-tested.
- **Projection:** about 3 MB of Parquet per year, so a decade fits in about 30 MB. Disk and memory are not constraints for daily bars.
- **Example query:** `quantpilot-data query KAPSTON` shows 691.9 → 152.15 with `flags=bar.price_jump`, consistent with a 1:5 split or bonus. This is why M6 needs corporate-action adjustment before any return is computed.

## 5. Limitations

- Backups are on the same disk. Off-machine copies (Time Machine) are the owner's operational responsibility, required before M10.
- `trading.db` schema deferred to M9/M10 (ADR-0010 §7).
- Corporate-action adjustment not done (M6). History holds raw prices and flags.
- Restore after an older backup requires re-dropping later raw files by hand (runbook step 7). Automating a replay from `data/raw/` is possible later.
- A month's Parquet can lag `market.db` by one P1 tick (about 5 s).
- The 2026 NSE holiday list is still incomplete (carried over from M4).

## 6. Owner actions

1. Review ADR-0010 and approve or change it.
2. Delete `data/inbox/Reports-Daily-Multiple/` or move it elsewhere. P1 now reports it once.
3. Confirm Time Machine (or another off-machine copy) covers this project folder.
4. Next `make run`: P1 builds `data/history/` and the first backups automatically. Then run `uv run quantpilot-data status`.

## 7. Next

M6 — quantitative feature engineering. It starts with corporate-action handling, because returns computed across an unadjusted split are wrong. That needs a decision on the corporate-action data source; NSE's terms apply as in C-18.
