# ADR-0014: The Daily Paper Cycle and P2 as Scheduled Jobs

- **Status:** Accepted (M10, 2026-12-23). The owner approved M10_PLAN D1, D2, D5 and D6, which this ADR records
- **Amends:** ADR-0001, where P2 was described as a resident process. Its responsibilities and its single-writer rule are unchanged
- **Sources:** M10_PLAN §3, §6, §7; ADR-0001, ADR-0002; SYSTEM_ARCHITECTURE §7 (P2 ≤ 600 MB); `launchd.plist(5)` (a calendar job missed during sleep runs once on wake)

## Context

The strategies use daily bars. The owner downloads each session's bhavcopy by hand in the evening. Only two moments matter in a day:

- after the bhavcopy of session *t* is stored, when fills are settled and signals computed;
- before the open of *t+1*, when the orders are risk-checked and submitted.

A resident P2 would spend about 23 hours a day idle, holding up to 600 MB on a 16 GB laptop, and it would need reconnection and sleep/wake handling for nothing.

## Decision

**P2 is two short jobs, started by launchd, that run a step of the cycle and exit.**

| Job | When (IST) | Does |
|---|---|---|
| `evening` | 20:00, 22:00 and 07:30 (catch-up) | If a session newer than the last processed one is stored: settle that session's fills from its bar, apply corporate actions, mark to close, run the risk close and session start, compute exits and entries, size them, persist intents as PROPOSED, reconcile, run the replay check. Otherwise it records "nothing new" and exits |
| `morning` | 09:02 | Read operator commands from `control.db`. Risk-check every PROPOSED intent for today's session, persist each decision and approval, and submit approved orders to the paper broker. Must finish by **09:15**; any order not submitted by then is recorded **MISSED** and never filled (D5) |

Rules:

- **One writer.** Both jobs take `data/p2.lock`. A second job that finds the lock held exits without doing anything. The OS releases the lock if a job dies.
- **Idempotent steps.** Every write is keyed by session and `intent_id`. A job that crashed is finished by the next job, which folds the logs and redoes only the missing steps.
- **Late runs are not "fixed".** If the Mac was asleep, launchd starts the job on wake. The morning job then finds it is past 09:15 and records MISSED. A daily bar cannot say what price was available at 11:00 (D5).
- **Operator commands are applied in the morning only, before the session's first decision** (M10 step 5). A command recorded later waits for the next session. Either way the replay applies it where paper did: the engine sizes entries at the close and applies external risk events after sizing.
- **Missing data stalls the cycle.** With no new session there are no fills and no signals. The data status turns stale and blocks entries until the file arrives (D6).
- **Resource limits.** Each job loads the panel it needs (about 550 calendar days) and exits. *Amended 2026-12-23 (owner approval):* a paper job may peak at **1 GB**, not 600 MB. Measured: evening ~0.66–0.68 GB, morning ~0.57 GB on a one-year panel; about 0.8 GB is expected at 550 days. A job lives for seconds, so the peak is brief, and the resident budget (P1, P3) is unchanged. Above 1 GB, the job is to be optimised, not the limit raised again.

## Alternatives considered

- **Resident P2 (ADR-0001 as written):** always ready, but holds memory all day, needs sleep/wake and reconnection handling, and gains nothing at daily frequency. Revisit for intraday strategies or live order monitoring (M12).
- **One evening job with a simulated morning:** simpler, but it would fabricate the morning's state (lockouts, operator commands, data freshness) and the decision time that the risk gateway checks.

## Consequences

- P1 is unchanged. P3 reads `trading.db` read-only, as ADR-0001 says. *Amended 2026-12-23 at the owner's request:* P3 and the frontend gained read-only Portfolio, Orders, Risk and Research pages in M10 (API_CONTRACTS §5), instead of waiting for M11.
- Service heartbeats for P2 come from job runs rather than a loop. The Control Center shows a P2 service as `IDLE` between runs, with its last run's outcome (M11).
- Paper evidence depends on the Mac being awake at 09:02 on trading days. Misses are recorded and counted in the M10 operational gate.
- LIVE (M14) will need order-state monitoring during the day. That is a separate decision there.
