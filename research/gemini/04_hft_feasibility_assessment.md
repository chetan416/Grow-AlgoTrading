# Deliverable 4: HFT Feasibility Assessment & Microstructure Reality Check (Module 3)

> **Core Conclusion:** True High-Frequency Trading (HFT) and latency-sensitive market making are **physically, architecturally, and economically impossible** via Groww's retail API and a local Mac. Attempting sub-second or spread-capture HFT on retail infrastructure guarantees **adverse selection** against co-located institutional firms operating **3 to 4 orders of magnitude faster**. Our platform must strictly target **medium-frequency intraday (minutes to hours) and multi-day/positional systematic strategies** where a **50–300 ms** execution latency introduces negligible edge decay.

---

## 1. Anatomy of Institutional HFT Infrastructure vs. Retail Reality

To understand why "fast automated execution in Python" is **not** HFT, we trace the full round-trip lifecycle of a market event and order response across three distinct infrastructure tiers.

### 1.1 The 10 Microstructure Layers

1. **Colocation (`Colo`):** Placing trading servers directly inside the NSE data center (BKC, Mumbai) with equal-length fiber patch cords enforced under SEBI's Fair Access guidelines `[Verified Fact]`. Eliminates long-haul ISP routing. Retail APIs connect over public internet via broker cloud gateways.
2. **Kernel Bypass:** Institutional Linux engines bypass the OS network stack (`TCP/IP` context switches and interrupts) using **Solarflare OpenOnload**, **DPDK**, or **Exablaze** user-space NIC drivers, cutting network I/O overhead from ~15–50 µs to `< 1–3 µs`. Python `asyncio` on macOS/Linux traverses standard OS sockets and the Python interpreter loop.
3. **FPGA Acceleration:** Hardware-coded tick-to-trade pipelines on Field-Programmable Gate Arrays parse exchange binary packets and emit pre-validated FIX/NNF order frames directly from the NIC in **~0.5–3 microseconds**, before the host CPU even wakes up. Completely absent and pointless when internet RTT is `> 40,000 µs`.
4. **Direct Market Access (DMA) & CTCL/NNF:** Institutional members speak native exchange protocols (NSE **NNF — Non-NEAT Front-end** / FIX) directly into exchange gateways after inline pre-trade risk checks. Retail Groww APIs route through **REST JSON over HTTPS** and **NATS over WebSockets** into Groww's cloud API gateway, then Groww's internal RMS/OMS, then Groww's exchange lease lines.
5. **Order Book Processing (TBT vs. Snapshot):** NSE co-located desks ingest **Tick-by-Tick (TBT) L3 feeds** over multicast UDP/TCP containing every individual `New`, `Modify`, `Cancel`, and `Trade` message with sequence numbers `[Verified Fact]`. Groww's retail feed (`GrowwFeed`) delivers aggregated/L2 quote snapshots over NATS WebSockets (`max 1,000 instruments`), lacking individual order-ID queue visibility.
6. **Market Data Feed Latency:** Colo TBT receives updates within **tens of microseconds** of the matching engine event. Retail NATS WebSockets incur exchange dissemination -> vendor/broker aggregation -> TLS/NATS serialization -> public internet transit -> Python Protobuf decoding (**~20–150+ ms lag** `[Reasoned Estimate]`).
7. **Network Latency:** Dedicated dark fiber / microwave links between Mumbai/GIFT City vs consumer broadband Wi-Fi/fiber (`15–60 ms` to Mumbai AWS `ap-south-1`, plus jitter/packet loss) or Mumbai cloud VPS (`~1–5 ms` to Groww cloud gateway if co-located in the same AWS Mumbai AZ, still constrained by Groww's internal OMS hop `[Reasoned Estimate]`).
8. **Exchange Matching Engine Latency:** NSE's core matching engine processes orders in **microseconds** `[Verified Fact]`, enforcing strict **Price-Time Priority (FIFO)**.
9. **Execution Queue Priority:** At any price tick (e.g., NIFTY 24,000 CE bid ₹100.05), resting limit orders execute in exact arrival order. A co-located market maker sees an institutional sweep and cancels/reposts in **10–50 µs**. A retail script reacting in **100,000 µs (100 ms)** arrives **thousands of queue positions behind**—receiving fills *only* when toxic informed flow sweeps through the entire price level (**adverse selection**).
10. **Market-Making Economics & Regulatory Barriers:** HFT market makers earn fractional ticks per unit by capturing the bid-ask spread at ultra-low institutional clearing costs, no retail ₹20/order fee, high leverage/netting, and active OTR management (`OTR < 50` free, `>= 50` penalized, `>= 500` 15-min halt `[Verified Fact]`). Retail traders pay **₹20 per order + 2026 STT (0.05% futures sell / 0.15% options sell premium / 0.025% intraday equity sell) + NSE True-to-Label fees**, making spread-capture mathematically negative!

---

## 2. Three-Tier Comparative Architecture Table

| Capability / Dimension | Tier A: Institutional HFT (NSE Colo) | Tier B: Pro Low-Latency Prop Desk (Non-Colo / Hybrid) | Tier C: Retail API Trading (Groww + Mac / VPS) |
| :--- | :--- | :--- | :--- |
| **Physical Location** | NSE BKC Data Center Racks (equal-length fiber) `[Verified Fact]` | Dedicated Mumbai DC / Lease-Line connected to Broker Colo | Home Mac (`ISP Static IP`) or Mumbai Cloud VPS (`ap-south-1`) |
| **Feed Type** | NSE TBT L3 Multicast (every order add/mod/cancel) `[Verified Fact]` | TBT or high-speed L2 snapshot via broker API / FIX | Groww NATS WebSocket + Protobuf (`<= 1,000` symbols) `[Verified Fact]` |
| **Order Protocol** | Native Exchange Binary (NNF) / FIX over Kernel Bypass | Broker CTCL / FIX / Direct OMS API | Groww REST HTTPS (`JSON`) `[Verified Fact]` |
| **Tick-to-Trade Latency** | **1 – 30 µs** `[Verified Fact]` / `[Reasoned Estimate]` | **0.5 – 10 ms** `[Reasoned Estimate]` | **40 – 300+ ms** (VPS ~40–100 ms; Home Mac ~80–400 ms) `[Reasoned Estimate]` |
| **Core Tech Stack** | C++20, FPGA (Verilog/VHDL), DPDK/OpenOnload, PTP GPS clocks | C++ / Rust / Optimized Java, FIX engines, Redis/Aeron | Python 3.11+, `asyncio`/`uvloop`, Polars, DuckDB, SQLite/Postgres |
| **Throughput Ceiling** | Thousands of orders/sec (subject to NSE OTR fees) `[Verified Fact]` | Hundreds of orders/sec (registered Exchange Algo IDs) | **Max 10 req/s burst, 250 req/min (~4.17/s avg)** `[Verified Fact]` |
| **Regulatory Burden** | Broker/Prop Member + Exchange Algo Approval + Annual System Audit | Registered Algo ID + Prop/Authorized Person compliance | Tech-Savvy Retail (`<= 10 OPS`, Static IP, `99999` tag, undertaking) `[Verified Fact]` |
| **Viable Strategy Horizon** | Sub-millisecond arbitrage, queue-jump MM, cross-venue stat-arb | Multi-second to multi-minute micro-alpha, options gamma scalping | **15-min to Multi-Hour Intraday; Multi-Day Swing / Positional** |

---

## 3. Technology Triage: Keep vs. Discard for Our Groww System

| Technology / Practice | Verdict for Our Project | Technical Rationale |
| :--- | :--- | :--- |
| **Python `asyncio` + `uvloop` + `orjson`** | **KEEP (Essential)** | Eliminates I/O blocking when waiting on Groww REST calls and NATS WebSocket frames concurrently on macOS. |
| **Zero-Copy / Vectorized Data (`Polars` / `NumPy` / `DuckDB`)** | **KEEP (Essential)** | Processes 1,000-symbol feature updates and multi-year historical backtests in milliseconds without C++ complexity. |
| **Deterministic In-Memory State & Local WAL (`SQLite WAL` / `Parquet`)** | **KEEP (Essential)** | Guarantees zero duplicate orders, fast crash recovery, and complete 5-year audit trail locally. |
| **Mumbai Cloud VPS (`ap-south-1`) with Elastic IP** | **KEEP (Production Recommended)** | Eliminates home Wi-Fi packet drops, residential CGNAT/dynamic IP blocks, and power outages while reducing network RTT by 30–100 ms vs residential broadband. |
| **Strict Pre-Trade Client-Side Rate Limiter & Idempotency** | **KEEP (Essential)** | Prevents `429` rejections, `10 OPS` regulatory breaches, and runaway order loops. |
| **C++20 Rewrite of Strategy Loop** | **DISCARD (Over-Engineering)** | Saving `200 µs` of Python execution inside a `100,000 µs` HTTPS network path yields `< 0.2%` latency improvement at 5x–10x engineering cost. *(Only optimize CPU-bound backtesting via Numba/Polars/Rust extensions if needed.)* |
| **Kernel Bypass (DPDK / Solarflare) & FPGA** | **DISCARD (Impossible)** | Cannot connect to NSE matching engine; Groww speaks public HTTPS/WSS over TLS. Hardware kernel bypass does nothing over standard ISP/cloud gateways. |
| **Sub-Second Latency Arbitrage / HFT Market Making** | **DISCARD (Financially Ruinous)** | Guaranteed adverse selection + ₹20/order + 2026 STT + OTR penalties ensure negative expected value. |
| **Distributed Kafka / Kubernetes Microservices** | **DISCARD (Over-Engineering)** | Adds massive operational failure modes and latency hops for a single-user personal account running `<= 1,000` symbols and `<= 250` order calls/min. |

---

## 4. Latency Budget Estimation for Our Target Architecture `[Reasoned Estimate]`

Assuming a Mumbai VPS (`AWS ap-south-1`) or clean wired fiber Mac in India running Python 3.12 (`uvloop`):

| Stage in Tick-to-Order Path | Local Mac (Wired Fiber, India) | Mumbai VPS (`ap-south-1`) | Dominant Bottleneck |
| :--- | :--- | :--- | :--- |
| 1. NSE Match -> Groww Feed Aggregation -> NATS Push | 15 – 60 ms | 15 – 50 ms | Groww backend feed fan-out & Protobuf batching |
| 2. Internet Transit (Feed -> Client) | 15 – 60 ms (city-dependent) | 1 – 5 ms | ISP routing & distance to Mumbai |
| 3. Python Decode + Feature + Risk Check | 0.5 – 3 ms | 0.5 – 3 ms | Negligible (Polars/NumPy + in-memory checks) |
| 4. HTTPS TLS Order POST -> Groww API Gateway | 20 – 70 ms | 2 – 8 ms | TCP/TLS keep-alive eliminates handshake overhead |
| 5. Groww RMS/OMS Validation -> Exchange Lease Line -> NSE Ack | 20 – 100 ms | 20 – 100 ms | Broker internal OMS/RMS queue & exchange round-trip |
| **Estimated Total Tick-to-Order-Ack RTT** | **~70 – 290+ ms** | **~38 – 165+ ms** | **Broker gateway + internet + RMS (outside our control)** |

**Design Rule Derived from Latency Budget:** Never design a strategy whose expected edge depends on price stability inside a **< 5 second** window, nor one that assumes fills at exact bar-close prices without modeling **1–2 tick adverse slippage**.

---

## 5. Sources
- SEBI Fair Access & Colocation Framework / NSE TBT Architecture: https://www.nseindia.com and https://www.sebi.gov.in
- NSE Order-to-Trade Ratio (OTR) Circulars & Penalty Framework: https://www.nseindia.com
- Groww Trade API Rate Limits & NATS WebSocket Specs: https://groww.in/trade-api/docs
- Aldridge, I. (2013). *High-Frequency Trading: A Practical Guide to Algorithmic Strategies and Trading Systems*. Wiley.
- Harris, L. (2003). *Trading and Exchanges: Market Microstructure for Practitioners*. Oxford University Press.
