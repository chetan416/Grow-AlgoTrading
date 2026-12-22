# ADR-0013: Exchange Surveillance Flags in the Universe

- **Status:** Proposed (M7, 2026-12-22); implements the policy the owner approved on 2026-12-11
- **Owner decision:** exclude stocks on any stage of GSM, long- or short-term ASM, ESM, or under the insolvency process; data from NSE's daily `REG1_IND` file, downloaded by hand (approval of `docs/research/NSE_SURVEILLANCE_LISTS.md`, policy P1–P7)
- **Sources:** NSE ASM, GSM and ESM FAQs (2026); owner's real `REG1_IND091226.csv` and `REG1_IND101226.csv`; ADR-0011 (manual NSE files, append-only facts); ADR-0012 (shared universe)

## Context

Surveillance frameworks select stocks on unusual price and volume behaviour, exactly what TF-1 and VB-1 look for. On 10 Dec 2026, 46 of the 797 EQ stocks that pass the price and one-day liquidity proxy were on a list, so the liquidity rule does not filter them out. Being on a list can mean 100 % margin, trade-for-trade settlement, a 5 % price band or once-a-week trading. Each breaks the cost and fill model.

## Decision

| Part | Decision |
|---|---|
| Source | NSE's daily regulatory indicator file `REG1_IND<ddmmyy>.csv` (also `REG_IND`), from the same manual daily download as the bhavcopy. No new website and no automated collection |
| Recognition | By header (Symbol, Series, GSM, long-term ASM, short-term ASM, ESM, IRP columns). The date comes from the file name, because the file has none inside; a name without a date is quarantined |
| Meaning of cells | `100` = not applicable; any other value = the stage. **Inferred from the files** (most stocks carry 100); to be confirmed against NSE's file description. Until confirmed, every non-100 value excludes, which can only exclude more |
| Gates | The date is a past or current trading day; ≥ 500 rows (a full file lists about 3,600); ≤ 1 % unreadable rows; no conflict with flags already stored for that date (a conflict is quarantined for review, like a revised bhavcopy) |
| Storage | `market.db` table `surveillance_flags` (schema version 3, additive, append-only). The file record carries no trade date, so it never blocks the bhavcopy of the same day. Archived under `raw/nse/cm/surveillance/` |
| History | `history/surveillance.parquet`, fingerprinted and checked by `verify` like the corporate-actions export |
| Point in time | For each session the latest list with `as_of ≤ date` applies. `as_of` is the close the file describes; signals at that close may use it |
| Fail closed | A stock missing from the list counts as flagged. No list, or a list more than **5 sessions** old: every stock counts as flagged, so no new entries. Exits are never blocked |
| Strategies | One more universe rule: `~surveillance`. A held stock that becomes flagged leaves the universe; TF-1 then exits after 5 sessions and VB-1 at its time stop, unless a stop fires first (policy P2) |
| Backtests | Historical point-in-time lists are not in our data. A backtest must opt out explicitly with `SharedRules(require_surveillance=False)`, and must report it as a known bias (policy P6). Without the opt-out, a panel without lists raises `SurveillanceUnavailableError` |
| Visibility | `quantpilot-data status` shows the latest list, the flagged count, and a warning or STALE line when lists lag the bhavcopy |

## Consequences

- One more daily file for the owner, in the same download.
- Paper and live trading cannot start new positions without current lists. That is intended: unknown status is treated like flagged.
- Backtests carry a known optimistic bias: they can enter stocks the live system would refuse. M8 reports the share of backtest entries in stocks that later moved to the BE series as a sensitivity check.

## Not done yet

- **Alert on a held position entering a list** (policy P2, "alert the same evening"). It needs the risk and alerting path (M9/M11). Today it shows only through the universe exit.
- **Broker check** (P7): whether Groww blocks or flags such orders. REQUIRES BROKER CONFIRMATION.
- **Confirming the `100` convention** against NSE's file description.
