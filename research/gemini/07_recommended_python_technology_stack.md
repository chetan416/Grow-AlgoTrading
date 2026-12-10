# Deliverable 7: Recommended Python Technology Stack & Mac Hardware Evaluation (Module 8)

> **Design Philosophy:** Build a **single-process asynchronous core (`asyncio` + `uvloop`) backed by embedded columnar analytics (`Polars` + `DuckDB` + `Parquet`) and ACID transactional persistence (`SQLite WAL`)**. Avoid enterprise cluster overhead (Kafka, Kubernetes, Spark, mandatory Redis microservices) that adds failure modes without reducing broker/internet latency.

---

## 1. Workload Analysis on macOS: I/O-Bound vs. CPU-Bound

| Workload Component | Nature | Bottleneck | Optimal Python Concurrency Strategy on Mac |
| :--- | :--- | :--- | :--- |
| **GrowwFeed NATS WebSocket Ingestion** | I/O-bound (network sockets) | Network packet arrival & Protobuf decode | `asyncio` event loop (`uvloop`) — non-blocking single-thread concurrency. |
| **Groww REST Order / Margin / Position Calls** | I/O-bound (HTTPS TLS) | Groww gateway + OMS latency (`40–300 ms`) | `httpx.AsyncClient` with persistent HTTP/2 / TLS keep-alive connection pool (or async executor around `growwapi` sync calls). |
| **Live Feature Update (`<= 1,000` symbols)** | Light CPU-bound | Memory layout & GIL if pure Python loops | Vectorized `NumPy` / `Polars` incremental updates (`< 1–3 ms` per tick/bar batch — stays inside event loop without process IPC). |
| **Order Reconciliation, Risk Checks & Alerting** | I/O + deterministic state | SQLite disk flush & Telegram/Slack webhooks | Async tasks + SQLite `WAL` synchronous micro-commits (`< 0.5 ms`). |
| **Multi-Year Walk-Forward / CPCV Backtesting** | Heavy CPU-bound | Core count, RAM bandwidth, Python GIL | **`multiprocessing` / `ProcessPoolExecutor`** (`spawn` safe) + `Polars` Rust multithreading + `Numba` JIT for event-loop path sims. |

### Critical macOS Python Caveat (`spawn` vs. `fork`)
- Since Python 3.8, **macOS defaults `multiprocessing` start method to `spawn`** (unlike Linux's `fork`) because macOS Objective-C/CoreFoundation frameworks crash on `fork()`.
- **Impact:** Every worker process launched by `ProcessPoolExecutor` starts a fresh Python interpreter and pickles arguments. Never spawn processes inside the live trading hot path! Reserve `multiprocessing` strictly for **offline batch backtesting/CPCV** where each worker memory-maps read-only **Apache Parquet / DuckDB** files directly from disk rather than pickling giant DataFrames over IPC pipes.

---

## 2. Memory, Storage & Hardware Requirements (Mac Tiers)

| Resource | Minimum Viable Mac (`16 GB RAM`, M1/M2/M3) | Comfortable Quant R&D Mac (`32–64 GB Unified RAM`, M-Pro/Max) |
| :--- | :--- | :--- |
| **Live Trading Engine Process** | `~250–600 MB` RAM (1,000 instruments, rolling 250-bar `NumPy` buffers, SQLite cache) | Same (`~250–600 MB` — ultra-lightweight!) |
| **10-Yr Daily + 5-Yr 1-Min NSE Parquet Archive** | `~2–8 GB` compressed on NVMe SSD; queried lazily via DuckDB out-of-core streaming | Fits comfortably in unified RAM for instant vectorized CPCV |
| **Concurrent Dev Tools (IDE + Claude Code + Notebook)** | Manageable (close heavy browser tabs during massive CPCV sweeps) | Seamless simultaneous CPCV sweeps + local LLM/IDE tooling |
| **CPU Execution** | `4–8` perf cores handle full NSE daily + intraday WFA cleanly | `10–16` cores cut multi-parameter CPCV sweeps by 2x–3x |

---

## 3. Local Storage vs. Redis Evaluation

### 3.1 Dual-Engine Embedded Storage (Recommended Core)
1. **Analytical Time-Series Store — `DuckDB` + `Apache Parquet`:**
   - Stores OHLCV bars (`1m`, `5m`, `1d`), option chain snapshots, corporate action tables, and backtest tick/bar runs partitioned by `segment/year/symbol`.
   - Zero server daemon to manage, ACID transactions, SQL window queries directly over Parquet files at C++ vectorized speed.
2. **Operational Transactional Store — `SQLite` in `WAL` (Write-Ahead Logging) Mode:**
   - Stores `orders`, `fills`, `positions`, `risk_state`, `kill_switch_flags`, `idempotency_keys`, and the **5-year immutable audit log** (`Deliverable 3`).
   - `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;` (or `FULL` for orders) delivers microsecond reads and concurrent reader-writer safety without Postgres admin overhead.
   - *(Optional upgrade to PostgreSQL/TimescaleDB only if migrating to multi-node distributed production later.)*

### 3.2 Do We Need `Redis`?
- **Phase 1–3 Verdict: NO (`SKIP`).**
  - In a single-process `asyncio` trading engine managing `<= 1,000` symbols and `<= 250` order calls/min, **Python in-memory dicts + `NumPy` ring buffers** achieve `~100 ns` reads compared to `~50–150 µs` TCP loopback serialization overhead for Redis!
  - Adding Redis introduces a separate daemon that can desync from SQLite or crash on OOM without giving any speed benefit.
- **When Redis Becomes Useful:** Only if you deliberately decouple `Market Data Collector`, `Strategy Engine`, and `Web Dashboard` into **separate OS processes** needing sub-millisecond Pub/Sub IPC (even then, `ZeroMQ` or Unix domain sockets + SQLite WAL often suffice).

---

## 4. Network, Power, UPS & Local Mac vs. Cloud VPS Deployment

| Operational Factor | Local Mac (Home / Office) | Dedicated Mumbai Cloud VPS (`AWS ap-south-1` / `GCP asia-south1`) |
| :--- | :--- | :--- |
| **Static IP Compliance** | Hard! Many Indian residential ISPs use **CGNAT** or dynamic IPv4; dedicated static IP costs extra & breaks if ISP fails over to mobile hotspot (remember Groww locks Static IP edits for **7 days**!). | **Native & Reliable!** Elastic Static IPv4 included; bind secondary failover Elastic IP in minutes. |
| **Network Latency to Groww/NSE** | `15–80+ ms` ISP jitter + Wi-Fi packet loss risk. | **`1–5 ms`** to Mumbai cloud gateways (`ap-south-1`), zero Wi-Fi packet drops. |
| **Power & UPS Requirements** | **MacBook Pro/Air** has built-in battery, **HOWEVER your Wi-Fi router / Fiber ONT will die instantly on power cut** unless plugged into a **DC Mini-UPS (12V)**! **Mac mini / Mac Studio** requires a pure sine-wave UPS (`>= 600VA–1000VA`) powering Mac + ONT + router + monitor. | **99.95%+ data-center power & redundant fiber SLA.** Zero home UPS maintenance needed. |
| **macOS Sleep / OS Update Hazard** | macOS idle sleep, App Nap, or overnight OS auto-restarts silently kill live trading bots unless prevented via `caffeinate -dims` + `pmset`. | Headless Ubuntu LTS `systemd` service with watchdog auto-restart and `6:00 AM IST` scheduled token refresh cron. |
| **Best Role** | **Primary Development, Research, Backtesting, AI Research Assistant & Live Monitoring UI.** | **Primary Production Live Execution Host** (`~₹1,200–₹2,500/month`). |

**Recommended Hybrid Topology:**
- Develop, run heavy DuckDB/Polars CPCV backtests, and audit performance on your **Local Mac**.
- Deploy the lean headless Python live execution daemon (`<= 500 MB` RAM, 2 vCPU, 2–4 GB RAM) to a **Mumbai Cloud VPS with a fixed Elastic IP** (plus secondary backup IP whitelisted on Groww), monitored securely from your Mac via Tailscale/SSH tunnel + Telegram alerts!

---

## 5. Recommended Python Technology Stack (`Python 3.12+`)

| Layer | Selected Library / Tool | Version / Role | Why Selected Over Alternatives |
| :--- | :--- | :--- | :--- |
| **Runtime & Env** | Python `3.12` + `uv` | Deterministic dependency & venv management | Fastest, lockfile-reproducible Python package manager (`uv.lock`). |
| **Broker Integration** | `growwapi` (`>= 1.5.0`) + `pyotp` | Official Groww REST & NATS WebSocket SDK + TOTP | Official SDK maintaining Protobuf/NATS compatibility. |
| **Async / Networking** | `asyncio` + `uvloop` + `httpx` + `tenacity` | High-efficiency event loop, connection pooling, bounded retries | `uvloop` drops Python event loop overhead 2x–4x on macOS/Linux; `tenacity` prevents blind infinite retry storms on orders! |
| **Data & Serialization** | `orjson`, `pydantic v2`, `numpy`, `polars` | Schema validation, fast JSON, vectorized math | `pydantic v2` (Rust core) validates every external API payload & risk rule strictly; `Polars` beats `pandas` 5x–20x in speed & memory. |
| **Local Storage** | `duckdb` + `pyarrow` (Parquet) + `sqlite3` (WAL) | Columnar backtest lake + ACID live OMS/audit DB | Zero server ops, deterministic backups, SQL analytical power. |
| **Quantitative Stats & Math** | `scipy`, `statsmodels`, `numba`, `scikit-learn` (strictly regularized/purged) | Cointegration (ADF/Johansen), OU fitting, DSR/PBO stats, JIT loops | Industry-standard, battle-tested numerical libraries. |
| **Config & Secrets** | `pydantic-settings`, **macOS Keychain** (`keyring`) / Linux `systemd` `EnvironmentFile` (mode `0600`) | Credential isolation | Never store Groww API keys, Secrets, or TOTP seeds in `.git` or plaintext scripts. |
| **Testing & Quality** | `pytest`, `pytest-asyncio`, `hypothesis`, `ruff`, `mypy` | Property-based testing, strict static typing, linting | `hypothesis` catches NaN/zero-division/negative-qty edge cases in Risk & Sizing engines; `mypy` prevents float/Decimal/str bugs. |
| **Observability** | `structlog` + `prometheus-client` (optional) + Telegram Bot API | Immutable JSON audit logs + real-time push alerts | Instant mobile alerts on fills, disconnects, reconciliation mismatches, and kill-switch trips. |

---

## 6. Sources & Hardware-Specific Companion
- **MacBook Air M4 (16 GB ARM64) Deep Optimization Spec:** See [`deliverables/15_macbook_air_m4_infrastructure_optimization.md`](./15_macbook_air_m4_infrastructure_optimization.md) for exact `pyproject.toml`, `uv` installation steps, Apple Accelerate (`VECLIB_MAXIMUM_THREADS=1`), 16 GB memory budget, fanless thermal limits, `launchd` crash recovery, `caffeinate` clamshell caveats, Keychain security, and `VACUUM INTO` SQLite WAL backups.
- Python Software Foundation: `multiprocessing` `spawn` default on macOS (Python 3.8+): https://docs.python.org/3/library/multiprocessing.html
- Groww Python SDK (`growwapi` v1.5.0): https://groww.in/trade-api/docs/python-sdk
- DuckDB & SQLite WAL Documentation: https://duckdb.org and https://www.sqlite.org/wal.html
- Polars User Guide: https://docs.pola.rs
