# Owner's Data Routine

> NSE's website terms forbid automated collection (CONSOLIDATED_RESEARCH C-18). These downloads are done by hand in a browser. P1 does everything after the file lands in `data/inbox/`.

## Every trading day, after about 19:00 IST

1. On nseindia.com, open the daily reports for the capital market segment and download:
   - the **CM bhavcopy**: `BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv.zip`;
   - the **regulatory indicator file**: `REG1_IND<ddmmyy>.csv` (surveillance stages: GSM, ASM, ESM, insolvency; ADR-0013).
2. Drop both files **directly** into `data/inbox/`, not into a subfolder. P1 reports folders and does not read them.
3. **Keep NSE's file names.** The surveillance file has no date inside it: the date comes from the name. A renamed file is quarantined.

You don't need the other reports in NSE's multi-report bundle. `REG_IND<ddmmyy>.csv` carries the same flags; dropping it as well does no harm (0 new rows).

**If you skip the surveillance file:** `quantpilot-data status` warns from the first missing day. After 5 trading sessions without a new list, the strategies treat every stock's status as unknown and **block new entries** (exits are never blocked). Without any list at all, paper and live trading take no new positions.

## Once a week, and before any backtest

1. On nseindia.com, open the corporate actions page for equities and choose a date range that **overlaps** your last download. A month back is fine: duplicates are ignored.
2. Download the CSV and drop it into `data/inbox/`. P1 recognises it by its columns; the file name doesn't matter.
3. Run:

   ```bash
   uv run quantpilot-data corporate-actions
   ```

   | Section | What to do |
   |---|---|
   | **Held for review** | Rights issues, demergers, schemes and unreadable splits or bonuses are never guessed. Read NSE's announcement, then add an entry to `config/corporate_action_overrides.json` (example below) and commit it. Until then, these stocks' bars are marked `ca_review` and strategies skip them. |
   | **Factor mismatches** | The factor does not explain the ex-date price gap. Check the announcement. If NSE's text was misread, add an override. |
   | **Unexplained price jumps** | A > 20 % move with no corporate action that day. Usually a real move. If it looks like a split or bonus, your corporate-actions download probably doesn't cover that date: download again with a wider range. |

### Override example

```json
{
  "overrides": [
    {
      "symbol": "EXAMPLE",
      "ex_date": "2026-12-10",
      "price_factor": 0.95,
      "reason": "Rights 1:10 at Rs 50; TERP 95% of cum-rights close per NSE circular"
    }
  ]
}
```

- `price_factor` multiplies prices **before** the ex-date: 0.5 for a 1:1 bonus, 0.2 for a split from Rs 10 to Rs 2.
- `1.0` means "checked, no price adjustment needed".
- `reason` is required.

## Once, before paper trading: the backfill (M10 D10)

The strategies need 260 sessions of a stock's history before they can trade it. Paper trading starts usefully only after about 13 months of past bhavcopies are stored.

1. For each past trading day from about **November 2025** up to the first day already stored (`quantpilot-data status` shows it), download that day's **CM bhavcopy** by hand, as in the daily routine. NSE's daily reports page lets you choose a past date. Keep NSE's file names.
2. Drop the bhavcopy files **directly** into `data/inbox/`, in any order and in batches of any size. P1 checks each file on its own (tested with 275 files out of order on a copy of the data: 22 s to ingest, 3 s to rebuild the history).
3. Past surveillance files (`REG1_IND`) are **optional** for the backfill. Paper trading only needs each day's current list, from the daily routine. Without past lists, a backtest over those months must run with the "no surveillance lists" known bias.
4. Download corporate actions covering the **whole backfill range** (step "once a week" with a 14-month range). Otherwise a split inside the range shows up as an unexplained price jump, and the stock is adjusted wrongly.
5. Run `uv run quantpilot-data status` and `uv run quantpilot-data verify`. Missing weekdays are listed as "missing, or a holiday not in the calendar".

Past bhavcopies list every stock that traded on that day, including stocks later delisted, so the backfilled history has no survivorship bias.

## Checks

```bash
uv run quantpilot-data status                       # coverage, surveillance-list freshness, backups
uv run quantpilot-data verify                       # history, corporate actions, backups
uv run quantpilot-data query KAPSTON --limit 10     # raw close / adjusted close per day
```
