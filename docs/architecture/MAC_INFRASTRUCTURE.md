# Mac Infrastructure Architecture — MacBook Air M4, 16 GB

> **Milestone:** M0 proposal · **Prepared:** 2026-12-10 · **Status:** Proposed, awaiting owner approval
> **Based on:** G07, G08, G15 and the measured machine profile in [CONSOLIDATED_RESEARCH.md §8](../research/CONSOLIDATED_RESEARCH.md).
> **Scope:** How the system runs on this laptop from M1 through paper trading (M10/M11). Where live money runs is decided in M13 (T-53).

---

## 1. Design Principles

1. **The laptop is a development, research and paper-trading machine.** It is not an unattended live-money host: it sleeps on battery and with the lid closed, auto-installs OS updates, uses Wi-Fi, and has an unknown public IP type.
2. **Modular monolith, three processes.** One codebase and one virtual environment, run as three OS processes with clear jobs.
3. **No daemons we don't need.** No Docker Desktop, Redis, Postgres server, Kafka or local LLMs. SQLite and DuckDB are libraries inside our processes.
4. **Budget memory and disk explicitly.** The machine is already swapping heavily and its disk is nearly full.
5. **Fail closed.** If any dependency of the trading engine is missing or stale, it stops opening new positions.

---

## 2. Why Three Processes (and not one)

The Gemini research (G07/G08/G15) recommends one asyncio process. CLAUDE.md proposes three. Both work at our scale. **Recommendation: three processes** (contradiction C-03), because:

| Concern | Single process | Three processes |
| :--- | :--- | :--- |
| Dashboard crashes or leaks memory (Streamlit re-runs scripts, holds dataframes) | Can take the trading engine down | Engine unaffected — a CLAUDE.md requirement |
| Feed library hangs or a reconnect storm | Blocks or slows the engine's event loop | Engine notices a stale heartbeat and fails closed |
| Restart one part | Restart everything | Restart only the failed process |
| Hand-off latency feed → engine | In-memory, microseconds | Through SQLite, ~100 ms–1 s polling |
| Complexity | Lower | Moderate: needs heartbeats and a clear ownership rule per database |

The extra hand-off latency does not matter for strategies that act on 15-minute or daily bars (CR §4). If a future strategy proves that it needs a faster hand-off, the market-data and trading processes can be merged without changing module boundaries.

**Concept — SQLite WAL mode:** In write-ahead-logging mode, a writer appends changes to a separate `-wal` file while readers keep reading a consistent snapshot. One writer and many readers can work at the same time without blocking each other. We keep it safe by giving **each database file exactly one writing process**.

---

## 3. Process Architecture

```mermaid
flowchart LR
    subgraph EXT["External"]
        GF["Groww feed (NATS/WebSocket)"]
        GR["Groww REST API"]
    end

    subgraph P1["P1 · Market Data Service"]
        ING["Ingest + validate + normalise"]
        BAR["Bar builder (IST sessions)"]
        HB1["Heartbeat writer"]
    end

    subgraph P2["P2 · Trading Engine"]
        FEAT["Features"] --> STRAT["Strategies"] --> SIGV["Signal validation"] --> PORT["Portfolio"] --> RISK["Independent risk"] --> EXEC["Execution (paper | live)"]
        RECON["Reconciliation"]
        HB2["Heartbeat writer"]
    end

    subgraph P3["P3 · Monitoring Service"]
        DASH["Streamlit dashboard (read-only)"]
        ALRT["Alerts + health checks"]
    end

    subgraph STORE["Local storage (data/)"]
        MDB[("market.db — writer: P1")]
        TDB[("trading.db — writer: P2")]
        CDB[("control.db — writer: operator CLI / P3 control page")]
        PQ[("Parquet lake — writer: batch loader")]
    end

    GF --> ING --> BAR --> MDB
    GR -->|historical backfill| ING
    HB1 --> MDB
    MDB -->|poll new bars + heartbeat| FEAT
    PQ -->|warm-up history| FEAT
    EXEC -->|orders (LIVE only)| GR
    GR -->|orders, positions| RECON
    GF -->|order updates| RECON
    RECON --> TDB
    EXEC --> TDB
    HB2 --> TDB
    CDB -->|kill switch, mode| RISK
    MDB --> DASH
    TDB --> DASH
    TDB --> ALRT
    MDB --> ALRT
```

### 3.1 Process responsibilities

| Process | Does | Never does | RAM target | On failure |
| :--- | :--- | :--- | :---: | :--- |
| **P1 Market Data Service** | Connect feed; validate and normalise ticks; build bars; backfill gaps from historical API; write bars + heartbeat to `market.db`; download instrument master | Generate signals, place orders | ≤ 300 MB | launchd restarts it; P2 sees stale heartbeat (> 15 s in market hours) → blocks new entries |
| **P2 Trading Engine** | Read bars; compute features; run strategies; validate signals; size; **authorise in risk engine**; execute (paper simulator or Groww); reconcile; write orders, positions, risk state, audit log to `trading.db` | Read credentials it doesn't need in PAPER mode; write to `market.db` | ≤ 600 MB | launchd restarts it; **boot reconciliation** runs before any new signal is accepted |
| **P3 Monitoring Service** | Read-only views of P&L, positions, health; raise alerts; host a control page that writes only to `control.db` | Write to `market.db`/`trading.db`; hold broker credentials | ≤ 400 MB | Engine unaffected; restart freely |
| **Batch jobs** (not resident) | Historical download into Parquet; backtests; nightly backup | Run during market hours when RAM is tight | ≤ 2 GB (cap) | Re-run; idempotent by partition |

### 3.2 Kill switch path

The operator (CLI or P3 control page) writes `HALT` into `control.db`. P2 checks `control.db` before every authorisation and on a 1-second timer. A dead-man check also runs in P2: if P2's own heartbeat or P1's heartbeat is stale, P2 moves to `REDUCE_ONLY`. In LIVE mode the Groww app remains the manual last resort.

### 3.3 Mode handling

| Mode | P1 | P2 execution | Broker credentials needed |
| :--- | :--- | :--- | :--- |
| RESEARCH | Not running (batch loaders only) | Backtest engine only | Historical data only |
| PAPER | Running on live data | Paper simulator, live data, simulated costs | Data APIs only (whether static IP is needed is Q19) |
| LIVE | Running | Groww adapter | Full — only after M13 gate |

---

## 4. Resource Budgets

### 4.1 Memory (16 GB)

| Consumer | Budget | Notes |
| :--- | :---: | :--- |
| macOS + system services | ~5 GB | Observed baseline is higher because many apps are open |
| VS Code + Claude Code + terminal | ~2–3 GB | |
| **One** browser with few tabs | ≤ 2 GB | Chrome currently uses ~4.7 GB — the largest single consumer |
| P1 + P2 + P3 | ≤ 1.3 GB | 300 + 600 + 400 MB |
| Batch job (DuckDB/Polars) | **2 GB default**; 4 GB in a deliberate research session | `memory_limit` set in config, not hard-coded |
| Headroom | ≥ 3 GB | Keep `memory_pressure` green |
| **Avoid during sessions** | — | Docker Desktop VM, Ollama models, Redis, other AI desktop apps |

Each process reports its RSS; P3 alerts if swap grows by more than 1 GB during market hours or memory pressure turns yellow.

### 4.2 Disk

| Item | Estimate |
| :--- | :---: |
| `.venv` + uv cache (scientific stack) | 1.5–2.5 GB |
| Daily bars, ~500 symbols × 15 years (Parquet) | < 1 GB |
| Intraday 1m/5m, ~200 symbols × 5 years (Parquet) | 3–8 GB |
| SQLite DBs + logs + 30 days of backups | 1–3 GB |
| macOS update headroom + swap growth | 10+ GB |
| **Required free space before M1** | **≥ 40 GB** (2.3 GiB today) |

P2 refuses to start in PAPER/LIVE if free disk < 10 GB.

### 4.3 CPU and thermal

- P1/P2/P3 together are expected to use < 10% of one core in market hours [EST — measure in M10].
- Backtests: `ProcessPoolExecutor(max_workers ≤ 4)`, `VECLIB_MAXIMUM_THREADS=1`, `OMP_NUM_THREADS=1` in every worker; DuckDB `threads ≤ 4`.
- Long sweeps run in chunks with checkpointing so throttling or a restart loses at most one chunk.
- **Low Power Mode is on** for both AC and battery; it will slow backtests. Owner may disable it on AC for research sessions.

---

## 5. Storage Layout (proposed for M2)

```
Grow-AlgoTrading/
  src/growalgo/            # single package, modules per CLAUDE.md §5
  tests/
  docs/
  research/gemini/         # original research, read-only
  data/                    # git-ignored, chmod 700
    market.db              # P1 writer
    trading.db             # P2 writer (orders, positions, risk, audit)
    control.db             # operator / P3 control writer
    parquet/segment=CASH/interval=1d/year=YYYY/*.parquet
    backups/               # VACUUM INTO snapshots + integrity results
  logs/                    # git-ignored, JSON logs, redacted
```

SQLite settings: `journal_mode=WAL`; `synchronous=FULL` on `trading.db`, `NORMAL` on `market.db`; `busy_timeout` set; `foreign_keys=ON`. Note: Python's bundled SQLite here is 3.43.1 (C-11) — all features we need are available.

---

## 6. Operations on a Laptop

| Hazard | Measured state today | Mitigation for PAPER sessions |
| :--- | :--- | :--- |
| Sleep on battery / lid close | Battery `sleep 1`; on battery at inspection | AC power, lid open, `caffeinate -i -s` around the session |
| Low Power Mode | On (AC and battery) | Optional: disable on AC |
| Auto-install macOS updates | On; 27.2.1 pending (restart required) | Owner: turn off auto-install; update on weekends |
| Wi-Fi drop | Wi-Fi only (en0) | Wired Ethernet if available; feed watchdog + backfill |
| Router/ONT power loss | Unknown | 12 V mini-UPS for router/ONT (G15) |
| Public IP type | Unknown (NAT behind 192.168.1.1) | Owner checks router WAN IP vs public IP to detect CGNAT; matters for LIVE only |
| Background services | Redis, Ollama, Docker helper running | Stop during sessions (owner decision) |
| Clock | +2 ms vs Apple time | Network time on; log both UTC and IST |

Processes run as **user LaunchAgents** (`KeepAlive`, `ThrottleInterval=10`), so they can read the login Keychain. LaunchAgents are created in M10, not earlier.

---

## 7. Security

- FileVault and the firewall are already on.
- Groww credentials go into the login Keychain through an interactive prompt — never via chat, shell history, `.env` files or Git.
- `data/` and `logs/` are `chmod 700` and git-ignored. Logs pass through a redaction filter.
- AI tools (Claude Code, Gemini) never receive credentials or access to an order path (T-57).
- Backups are encrypted before leaving the machine.

---

## 8. Backup and Recovery

- Nightly at 16:00 IST: `VACUUM INTO data/backups/trading_YYYYMMDD.db`, then `PRAGMA integrity_check` on the copy. Same for `market.db` and `control.db`. **Never `cp` a live WAL database.**
- Parquet partitions are immutable once written; back up new partitions.
- Monthly restore drill: restore a backup into a scratch folder, boot P2 against it in PAPER mode, and confirm boot reconciliation.

---

## 9. Failure Scenarios

| Scenario | Detection | System behaviour |
| :--- | :--- | :--- |
| P1 crash / feed stall | Heartbeat age > 15 s in market hours | P2 → `REDUCE_ONLY`; launchd restarts P1; P1 backfills gaps; P2 resumes after clean data |
| P2 crash | launchd exit | Restart → boot reconciliation → resume only if local and broker state agree |
| P3 crash | launchd exit | No effect on trading; restart |
| Disk below 10 GB | Startup and periodic check | Refuse to start / `REDUCE_ONLY` + alert |
| Memory pressure yellow/red | Periodic probe | Alert; batch jobs pause; P2 continues |
| Mac sleeps mid-session | Heartbeat gap on wake | Treat as outage: reconcile, backfill, then resume |
| Token expiry (06:00 IST) | Expiry time tracked | Pre-market auth check; no requests with an expired token |
| Network loss | Request errors + stale feed | `REDUCE_ONLY`; no blind retries; reconcile on reconnect |

---

## 10. Pre-M1 Owner Actions (none performed by Claude)

1. Free **≥ 40 GB** on the Data volume. Largest candidates: Docker Desktop VM data (~20 GB, not used by this project), Ollama models (~13 GB), `~/Library/Caches` (~15 GB), npm cache (~5 GB).
2. Decide whether to stop or uninstall the Redis and Ollama background services.
3. Turn off automatic installation of macOS updates (System Settings → General → Software Update).
4. Optionally disable Low Power Mode on AC power.
5. Check your public IP type (router WAN IP vs public IP) and whether wired Ethernet is available.
