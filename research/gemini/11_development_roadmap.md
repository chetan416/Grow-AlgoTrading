# Deliverable 11: Phased Development & Validation Roadmap

> **Governing Principle:** Never write execution code before regulatory, data, and economic foundations pass validation. Each phase concludes with an explicit **Go / No-Go Gate**; failing any gate stops live progression until remediated.

---

## Overview Timeline & Critical Path

```mermaid
flowchart LR
    P0["Phase 0\nGroww & SEBI\nVerification"] --> P1["Phase 1\nData Lake &\nBacktest Engine"]
    P1 --> P2["Phase 2\nQuant R&D &\nCPCV Validation"]
    P2 --> P3["Phase 3\nExecution, Risk &\nPaper Simulator"]
    P3 --> P4["Phase 4\nMicro-Capital\nShadow Live"]
    P4 --> P5["Phase 5\nScaled Live &\nContinuous Audit"]
```

---

## Phase 0: Regulatory, Broker & Infrastructure Setup (`Weeks 1–2`)
- **Objectives:**
  1. Submit all 16 questions in [`14_unanswered_questions_for_groww.md`](./14_unanswered_questions_for_groww.md) to Groww Developer Support/Compliance and archive written replies.
  2. Complete Groww's "tech-savvy retail investor" declaration per `NSE/INSP/77559` (Nov 20, 2026) and `BSE 20261123-13` (Nov 23, 2026).
  3. Provision production Static IP (either dedicated ISP static IPv4 + UPS for local Mac OR Mumbai `AWS ap-south-1` VPS + Elastic IP + secondary failover IP) and whitelist on Groww API Dashboard.
  4. Initialize Python 3.12 project repo (`uv`), macOS Keychain secret storage (`keyring`), pre-commit `ruff`/`mypy`/`pytest` CI.
- **Go / No-Go Gate 0:** Written Groww confirmation on TOTP/OAuth compliance, corporate-action adjustment behavior, and verified Static IP outbound API handshake (`get_user_profile` + `get_margins` returning HTTP 200).

---

## Phase 1: Historical Data Lake & Reality-Grade Backtest Engine (`Weeks 3–5`)
- **Objectives:**
  1. Build Engine 2 (`Instrument Universe Manager`) and Engine 3 (`Data Storage Engine`: Parquet + DuckDB + SQLite WAL).
  2. Acquire clean multi-year external NSE dataset (minimum 10 years daily survivorship-free + corporate action adjustments; plus 5+ years 1m/5m intraday if targeting ORB/Intraday Momentum). Store Groww daily history via `/v1/historical/candles` alongside for cross-reconciliation.
  3. Implement Stage A (`Polars` vectorized screener) and Stage B (Event-Driven Simulator) encoding **exact 2026 Indian friction** (`Deliverable 12`: Groww brokerage, 2026 STT, NSE True-to-Label fees, IPFT, SEBI, Stamp, 18% GST, DP) and **square-root market impact** (`Deliverable 10`).
  4. Write adversarial `pytest` & `hypothesis` look-ahead bias tests (verify signal at $t$ is strictly invariant to mutated bars $> t$).
- **Go / No-Go Gate 1:** Zero unit-test failures on causality checks; simulated contract notes match Groww manual trade fee breakdown to within `₹1`.

---

## Phase 2: Quantitative Strategy Research & Adversarial Validation (`Weeks 6–9`)
- **Objectives:**
  1. Implement causal feature pipeline (Engine 4) shared identically between backtest and live paths.
  2. Test Tier 1A & 1B strategies first (`Deliverable 5` & `Deliverable 6`):
     - Strategy 8: Daily/Weekly Trend Following & Cross-Sectional Momentum (`CNC` + Liquid ETF risk-off)
     - Strategy 9 & 3: Volatility Squeeze + Volume Breakout (`CNC` swing)
     - Strategy 5: Short-Horizon Mean Reversion (`CNC` liquid pullbacks, strictly survivorship-free)
     - Strategy 2: Opening Range Breakout (`MIS` liquid stocks, strictly on multi-year external 5m history)
  3. Execute full validation protocol (`Deliverable 10`): Walk-Forward Efficiency ($\text{WFE} \ge 0.50$), Purged CPCV, Deflated Sharpe Ratio ($\text{DSR} \ge 0.95$), Probability of Backtest Overfitting ($\text{PBO} \le 0.25$), and $1.5\times$ cost/slippage stress test, before touching the locked 20% Holdout Vault **once**.
- **Go / No-Go Gate 2:** At least one strategy achieves positive net post-cost expectancy on untouched Holdout Vault across multiple market regimes with $\text{DSR} \ge 0.95$ and $\text{PBO} \le 0.25$. **If ZERO strategies pass, STOP and pivot hypotheses — do NOT force live deployment.**

---

## Phase 3: Live Execution, Independent Risk Engine & Paper Simulator (`Weeks 10–13`)
- **Objectives:**
  1. Implement Engines 1, 6, 7, 8, 9, 10, 11 (`Deliverable 8` & `Deliverable 9`):
     - `GrowwFeed` NATS ingestion + 15s stale watchdog + historical candle gap backfill
     - `Independent Risk Engine` issuing 2-second HMAC `RiskApprovalTokens`
     - Idempotent `order_reference_id` ledger in SQLite WAL + client token-bucket (`<= 5 req/s`, `<= 150 req/m`)
     - `Order Reconciliation Engine` + `15:10 IST` MIS square-off scheduler
     - Telegram alerting + CLI/Telegram Kill Switch
  2. Run **Minimum 4–6 Weeks Live Shadow / Paper Trading**: ingest real `GrowwFeed` ticks during live NSE hours (`09:15–15:30 IST`), run full Risk/Reconciliation loops against live quotes, simulate fills conservatively against live top-of-book depth (`depth.buy/sell`), and verify zero crashes, zero missed 06:00 AM token rotations, and zero memory leaks.
  3. Participate in official NSE Saturday Mock Trading (if confirmed available by Groww in Gate 0) to verify real REST order routing, `SL`/`OCO` attachment, and reconciliation states without financial exposure.
- **Go / No-Go Gate 3:** 20+ consecutive trading days of live paper execution with `99.9%` uptime, zero unhandled exceptions, zero stale-data ghost entries, and verified Kill Switch response `< 2 seconds`.

---

## Phase 4: Micro-Capital Controlled Live Canary (`Months 4–5`)
- **Objectives:**
  1. Deploy **10%–20% of intended strategy capital** (minimum ticket floor `>= ₹50,000` per order where feasible, or single-slot canary on `CNC`/liquid cash) running **one** validated Tier-1 strategy first.
  2. Reconcile **every single live fill** via Engine 12 (`Performance Analytics`) against backtest predictions: compare actual Groww REST RTT latency, actual spread/slippage vs modeled slippage, actual Groww contract notes vs our cost simulator, and actual ITR-3 tax ledger tracking.
  3. Use Engine 13 (`AI Research Assistant`, strictly offline read-only) to audit execution drift and anomaly logs weekly.
- **Go / No-Go Gate 4:** Live execution slippage within `1.25x` of modeled slippage over `>= 30` live trades (or `30–45` trading days), zero risk-control breaches, zero broker reconciliation mismatches.

---

## Phase 5: Gradual Scaling & Multi-Strategy Portfolio Operation (`Month 6+`)
- **Objectives:**
  1. Scale capital incrementally (`25% -> 50% -> 100%`) as live performance tracks out-of-sample confidence bounds.
  2. Add orthogonal second strategy (e.g., combining uncorrelated Swing Trend Following + Mean Reversion or ORB) strictly honoring portfolio-level daily loss (`-1.5% to -2.0%`), drawdown halt (`-12% to -15%`), and aggregate rate/OTR caps.
  3. Conduct quarterly out-of-sample decay reviews, annual CA audit / ITR-3 reconciliation, and ongoing SEBI/NSE/BSE circular tracking (`prompts/module_prompts.md`).
