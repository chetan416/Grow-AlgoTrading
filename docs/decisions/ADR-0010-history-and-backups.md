# ADR-0010: Parquet History, DuckDB Reads, Backups and Restore

- **Status:** Accepted (M5, 2026-12-11; owner approval 2026-12-11)
- **Builds on:** ADR-0002 (single writer, Parquet + DuckDB, `VACUUM INTO`), ADR-0006 (numerical stack), M4 (`market.db`)
- **Sources:** G07 §3 and §5, G15 §2.5; CONSOLIDATED_RESEARCH (hardware: 16 GB unified memory)

## Context

M4 stores validated daily bars in `market.db`. Backtests (M8) need to scan years of bars across about 3,000 symbols. They must stay inside our memory budget and never compete with P1 for the database. ADR-0002 chose Parquet for history and DuckDB for queries, and backups made with `VACUUM INTO`. It left open which process writes the history, how the files are laid out, how crashes are handled, and how a restore is proven.

Measured sizes from the owner's first files: about 2,970 EQ/BE bars a day, so about 62,000 a month and about 740,000 a year.

## Decision

### 1. `market.db` is the source of truth; Parquet is a derived copy

- History is a projection of `daily_bars`. It can always be rebuilt from `market.db`, and `market.db` from the archived raw files in `data/raw/nse/cm/`. Nothing is written to Parquet that is not already committed in `market.db`.
- Layout: `data/history/daily_bars/year=YYYY/month=MM/bars.parquet`. Hive-style folder names let DuckDB skip whole years or months it does not need.
- **One file per month:**
  - About 62,000 rows, roughly 1–2 MB with zstd compression.
  - A decade is only 120 files. One file per day would be 2,500 small files, which slows every scan.
  - Rewriting a month after a new day arrives costs milliseconds.
- Rows are sorted by `(trade_date, symbol, series)`. Columns are as in `daily_bars`, plus `flags`: the comma-joined rule IDs of data-quality flags such as `bar.price_jump`. A backtest can then exclude suspect bars without opening `market.db`.

### 2. P1 is the only writer of `history/` and `backups/`

P1 already owns `market.db` and holds `data/p1.lock`. The command-line tool (`quantpilot-data`) takes the same lock before any writing command, so P1 and the tool can never write at the same time. If P1 is running, the tool refuses and says that P1 does this automatically.

### 3. Change detection and crash safety

- Each month has a **fingerprint**: a hash of the export format version and, for each source file in that month, its SHA-256 and bar count. Stored data is append-only (M4), so equal fingerprints mean equal content.
- `history/manifest.json` records, per month, the fingerprint, the row count and the Parquet file's SHA-256.
- A write goes to a temporary file, is `fsync`ed, then renamed over the old file with `os.replace`. The rename is atomic, so a reader sees the old file or the new one, never a half-written file. The manifest is written the same way, afterwards.
- If P1 crashes between the two renames, the next sync sees a fingerprint mismatch and rewrites the month. Syncing is idempotent.
- P1 syncs at start-up (catch-up) and after every tick in which a file was accepted.
- **Orphaned partitions** are months on disk that `market.db` does not contain, for example after `market.db` is restored from an older backup. They are **reported, not deleted.** Deleting data automatically is the wrong default for a trading system.

### 4. Reads go through `HistoryReader` (DuckDB)

- An in-memory DuckDB connection reads the Parquet files in place.
  - `memory_limit` comes from settings (`GROWALGO_DUCKDB_MEMORY_LIMIT_GB`, default 2 GB, at most 8).
  - `threads` is 4: the M4 has 4 performance cores. More threads mostly add heat on a fanless MacBook Air.
  - Spill files go to `data/tmp/duckdb`.
- `SET lock_configuration = true` after setup. No query can raise the memory limit later.
- All filters are bound parameters, never string formatting.
- Results are Arrow tables. Numerical code converts to NumPy (ADR-0006). Nothing loads the full history into pandas.

### 5. Backups

- `VACUUM INTO` runs through a **read-only** connection. It is a read, so it keeps the single-writer rule. It produces a consistent snapshot of a live WAL database; copying the files instead could tear a page and miss WAL contents.
- Each backup is:
  1. written to a temporary name inside `data/backups/` (folder mode 0700, file mode 0600);
  2. checked with `PRAGMA integrity_check`;
  3. recorded in a JSON sidecar: SHA-256, size, row count per table, schema version;
  4. renamed into place.
- **Schedule:** P1 backs up `market.db` and `control.db` after any tick that accepted a file, and otherwise once per IST calendar day.
- **Retention:** the newest 14 per database (`GROWALGO_BACKUP_KEEP`).
- Not backed up here:
  - Parquet: rebuildable from `market.db`.
  - Raw NSE files: the owner's downloads. Time Machine should cover the whole `data/` folder.
- `data/backups/` is on the same disk as the data. It protects against corruption and mistakes, **not** against losing the Mac. An off-machine copy (Time Machine or an external drive) is an operations requirement (docs/operations/BACKUP_AND_RESTORE.md).

### 6. Restore is offline, verified and non-destructive

`quantpilot-data restore <backup>`:

1. Verifies the backup: sidecar SHA-256, integrity check and row counts on a scratch copy.
2. Refuses if P1 holds `p1.lock`, or if `lsof` shows any process with the target database open. If `lsof` cannot run, it refuses (fail closed).
3. Moves the current database **together with its `-wal` and `-shm` files** to `*.replaced-<timestamp>`. A leftover WAL file applied to a different database file corrupts it.
4. Copies the backup into place through a temporary file and an atomic rename, then checks it again.

Nothing is deleted. The replaced files stay until the owner removes them.

### 7. `trading.db` schema is deferred

P2 does not exist yet. Its schema (order intents, fills, positions) is designed with the risk and paper-trading work (M9/M10), where its requirements are known. The backup and restore code is generic, so `trading.db` gets backups by being added to the list.

## Consequences

- Backtests read years of data within a fixed memory cap and never touch P1's database.
- Each extra copy of the data has an owner, a rebuild path and a check (`quantpilot-data verify`).
- A month's Parquet file can lag `market.db` by one tick, about 5 s. Readers that need exactness check `verify`.
- Corporate-action adjustment is still not applied; flagged bars carry `bar.price_jump` (M6).

## Alternatives considered

- **Parquet per day.** Simpler writes, but many small files and slower scans.
- **Query SQLite directly for backtests.** Row-oriented; it would compete with P1's writer and has no memory cap.
- **Polars instead of DuckDB.** Capable, but ADR-0006 adds it only on measured need. DuckDB gives a hard memory limit and SQL.
- **Backups by file copy (`cp`).** Unsafe for a live WAL database.
- **Automatic deletion of orphaned partitions.** Rejected: fail loud, never destroy data silently.
