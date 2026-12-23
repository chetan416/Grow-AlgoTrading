# Paper trading runbook (M10, ADR-0014)

Paper trading is **simulated**. No order reaches Groww; fills are priced from the next day's bhavcopy. Nothing here authorizes live trading or a real capital amount.

## Before the first run (owner)

1. **History.** Strategies need 260 sessions per stock before they can signal (M10_PLAN §4.5). Until the backfill is in, paper runs every step correctly but proposes nothing.
2. **Calendar.** Mark the year verified in `src/growalgo/domain/nse_holidays.json` once its holiday list has been checked against NSE's circular. An unverified year refuses every session (fail closed).
3. **Capital.** Write `capital_inr` in `config/paper.json`. It is a paper amount, not approved trading capital. Changing it later needs a new `trading.db`, because the account refuses a different capital.
4. **Start.** Choose the first session: a trading day whose bhavcopy is (or will be) in the inbox.

   ```sh
   uv run quantpilot-paper start --session 2027-01-04
   ```

   Nothing runs before this. Paper never starts on a guessed date.

## Daily

| When (IST) | What | Who |
|---|---|---|
| after the close | download the bhavcopy and the surveillance list, drop them into `data/inbox` | owner (manual; DATA_ROUTINE.md) |
| 20:00, 22:00, 07:30 | `run evening`: settles fills, marks to close, proposes the next session's orders, reconciles, runs the replay check. Catches up every stored session; with no new file it waits | launchd |
| 09:02 | `run morning`: data and reconciliation checks, your commands, risk decisions, submission to the paper broker. Orders not sent by 09:15 are MISSED | launchd |

Check at any time (read-only; creates nothing):

```sh
uv run quantpilot-paper status
uv run quantpilot-paper replay      # re-runs the replay check; exit 1 if unexplained differences
```

The Control Center's Portfolio, Orders and Risk pages show the same records.

## Installing the scheduled jobs (owner)

The tool writes the job files; it never installs them.

```sh
uv run quantpilot-paper launchd --out ~/Library/LaunchAgents
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.quantpilot.paper-evening.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.quantpilot.paper-morning.plist
```

- The files use the absolute path of the `quantpilot-paper` that wrote them (run it from the repository's `.venv`). They run in the repository folder, and their logs go to `data/logs/com.quantpilot.paper-*.log`.
- They are refused unless the Mac's time zone is IST all year, because launchd uses local time.
- A job missed while the Mac slept runs once on wake. A late morning then records every order MISSED (D5); that is expected, not an error.
- To remove them: `launchctl bootout gui/$(id -u)/com.quantpilot.paper-evening` (and `-morning`).

## Operator commands

Send them from the Control Center: **STOP TRADING** in the top bar (lockout, cancel pending) and the **Resume** box on the Risk page, shown while a lockout is active. The **next morning run** applies them, before any decision. One sent after a morning's checks waits for the next session.

| Command | Effect |
|---|---|
| Lockout new entries | OPERATOR lockout: no new buys; exits still go through |
| Resume | clears what you may clear; anything refused is listed with its reason |
| Cancel pending entries | the session's unsent buys become CANCELLED; exits and already-sent orders are kept |

Each outcome (APPLIED or REFUSED) appears on the command's trace.

## When something is wrong

| You see | Meaning | Do |
|---|---|---|
| `waiting for the bhavcopy of D` | D's file is not stored yet | drop it into the inbox; the next evening slot catches up |
| morning `blocked: the evening of D has not completed` | the previous evening could not run (usually missing data) | as above. That morning's orders expire; nothing is invented |
| `blocked: cannot read operator commands` | `control.db` exists but is unreadable | fix or restore it (BACKUP_AND_RESTORE.md). The morning will not run blind to a kill switch |
| `another paper job is running` | `data/paper/p2.lock` is held | wait. If no job is running, the lock is free: the OS releases it when a process exits |
| RECONCILIATION lockout, exits blocked | paper's own books or the replay disagree | `quantpilot-paper replay` lists the differences. Resume is refused until an evening reconciles clean; an unexplained difference is treated as a bug |
| `paper capital is not set` / `not verified` | setup incomplete | see "Before the first run" |

## Files

- `data/paper/trading.db`: the paper books (PAPER only; a LIVE file is refused, and the reverse). Append-only.
- `data/paper/p2.lock`: held while a job runs.
- Memory: about 0.66 GB for an evening and 0.57 GB for a morning on a one-year panel (M10_STATUS step 6). Each job runs for a few seconds, then exits.
