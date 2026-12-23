# Backup and Restore Runbook

> Applies to: `market.db` (P1) and `control.db` (P3). `trading.db` (P2) joins this list when P2 exists. Design: ADR-0010.

## What happens automatically

| What | When | Where |
|---|---|---|
| Backup of `market.db` and `control.db` | After any P1 tick that accepted a bhavcopy, and otherwise once per IST day while P1 runs | `data/backups/<db>-<UTC time>.db` + `.json` sidecar |
| Integrity check of each new backup | Before it is kept | — |
| Pruning | After each backup; newest 14 per database are kept (`GROWALGO_BACKUP_KEEP`) | — |
| Parquet history sync | P1 start-up, and after any tick that accepted a file | `data/history/daily_bars/year=…/month=…/bars.parquet` |

Every outcome appears in the Control Center event stream:

- source `market-scanner`
- `TASK_COMPLETED` or `TASK_FAILED`
- `payload.task` = `backup` or `history_sync`

A repeating failure is shown once until it changes.

## Daily and weekly checks

```bash
uv run quantpilot-data status    # history coverage, latest backups (safe while P1 runs)
uv run quantpilot-data verify    # history == market.db; latest backups pass a restore test
make verify-data                 # same as verify
```

Weekly, or before any risky change: `uv run quantpilot-data verify --all-backups`.

## Off-machine copy (required)

`data/backups/` is on the same SSD as the live data. It protects against corruption and mistakes, **not** against losing or damaging the Mac. Before paper trading (M10), make sure `data/` is copied somewhere else:

- **Time Machine** to an external drive is the simplest option. It also covers `data/raw/nse/` (your original downloads), from which `market.db` can be rebuilt.
- Or set `GROWALGO_BACKUP_DIR` to a folder on an external drive.

Do not put `data/` in a cloud-synced folder without thinking it through. It contains your trading records, and sync tools copy SQLite files mid-write.

## Restore procedure

Use this when a database is damaged (`verify` reports problems, P1 or P3 fails to open it) or after a bad manual change.

1. **Stop everything**: Ctrl+C on `make run`. The tool refuses while P1 holds `data/p1.lock` or while any process (such as the DB Browser app) has the file open.
2. List the backups: `uv run quantpilot-data status`, or `ls data/backups/`.
3. Dry run (changes nothing):

   ```bash
   uv run quantpilot-data restore data/backups/market-20261211T043859Z.db
   ```

4. Restore:

   ```bash
   uv run quantpilot-data restore data/backups/market-20261211T043859Z.db --yes
   ```

   The current `market.db`, `market.db-wal` and `market.db-shm` are moved to `*.replaced-<time>`. They are **never deleted**: delete them yourself once you are satisfied.
5. Start `make run`. P1 re-syncs the Parquet history automatically.
6. Run `uv run quantpilot-data verify`.
7. **Re-drop lost files.** Any bhavcopy accepted after the backup was taken is not in the restored database. Its original is in `data/raw/nse/cm/<year>/`: copy it back into `data/inbox/`. P1 recognises it by checksum as new to this database and ingests it again.

### Why the `-wal` file must move too

In WAL mode, recent writes live in `market.db-wal` until they are copied into the main file (a "checkpoint"). If a restored `market.db` were opened next to the **old** WAL, SQLite would apply the old database's pages to the new file and corrupt it. That is why the tool moves the three files as a group, and why you should never restore by copying only `market.db`.

## If `verify` reports a history problem

| Message | Meaning | Action |
|---|---|---|
| `not exported yet` / `stale` | P1 has not synced since the last accepted file | Start P1, or stop it and run `uv run quantpilot-data sync-history` |
| `checksum` / `unreadable Parquet file` | A Parquet file was changed or damaged | Same: the sync rebuilds it from `market.db` |
| `orphaned partition` | Parquet has a month that `market.db` does not, usually after restoring an older `market.db` | Re-drop the raw files for that month (step 7 above). Or, if you are sure, delete that `year=/month=` folder yourself. Nothing deletes it automatically |
