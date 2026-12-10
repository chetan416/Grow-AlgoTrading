# Deliverable 14: Unanswered Questions Requiring Written Groww Confirmation

> **Protocol Rule:** Never infer undocumented API behavior or regulatory interpretation from third-party tutorials. Every item below must receive **written confirmation from Groww Developer Support / Compliance** before committing live trading capital.

---

## Section A: SEBI / NSE / BSE Regulatory Compliance (Post-April & November 2026)

1. **November 2026 "Tech-Savvy Investor" Undertaking (`NSE/INSP/77559` & `BSE 20261123-13`):**
   - *Question:* What is Groww's official workflow (e-sign / portal checkbox / email declaration) to submit the mandatory "tech-savvy retail investor" undertaking and Investor Grievance waiver required under the November 2026 exchange circulars? Is existing dashboard Static IP whitelisting sufficient, or is an additional confirmation pending?
2. **Automated TOTP Login vs. SEBI OAuth + 2FA Mandate:**
   - *Question:* Does Groww's programmatic `API Key + Secret + TOTP (pyotp)` daily token generation remain fully compliant with SEBI's post-April 2026 OAuth + 2FA rules, or does Groww require/plan to require manual interactive browser OAuth 2FA login every morning?
3. **Exact Algo ID Tagging & Multi-Key Isolation (`NSE/INVG/67858`):**
   - *Question:* When a personal self-developed algorithm places orders (`<= 10 OPS`) via Groww Trade API, does Groww's OMS automatically inject the generic `99999` Algo ID? Furthermore, if running multiple self-developed strategies across `CASH` and `FNO`, must they all share **one designated API key** per exchange/segment?
4. **Algo Modification Reporting (`<= 10 OPS` Self-Developed):**
   - *Question:* When modifying strategy logic or parameters inside a personal unregistered algorithm (`<= 10 OPS`), is any prior notification or re-approval required on Groww's developer portal?
5. **Internal Client-Level OTR Thresholds:**
   - *Question:* Does Groww enforce an internal client Order-to-Trade Ratio (OTR) limit stricter than NSE's `50:1` penalty threshold before throttling or disabling an API account?
6. **Family Static IP Sharing:**
   - *Question:* If deploying algorithms across an immediate family member's Groww account from the same VPS Static IP, what exact written/2FA approval procedure does Groww require?

---

## Section B: Market Data, Depth & Historical Archive Fidelity

7. **Corporate Action Adjustments in `/v1/historical/candles`:**
   - *Question:* Are historical Equity Cash (`CASH`) OHLCV candles returned by `GET /v1/historical/candles` adjusted backward for **stock splits, bonus issues, rights issues, and extraordinary dividends**, or are they unadjusted raw historical exchange prices?
8. **Expired F&O Contracts & Survivorship Scope:**
   - *Question:* Can `GET /v1/historical/candles` retrieve historical daily/intraday candles for **expired** Futures & Options contracts, and are delisted/suspended equities accessible via historical endpoints?
9. **Exact `GrowwFeed` Dissemination Cadence & Depth Levels:**
   - *Question:* What is the exact publication interval/granularity of `GrowwFeed` NATS WebSocket market data (true exchange tick-by-tick vs throttled 500ms/1s snapshots)? How many price levels are returned in `depth.buy` and `depth.sell` (5-level vs 20-level), and are per-level `orders` counts included?
10. **WebSocket Connection & Subscription Scope:**
    - *Question:* Is the `1,000`-instrument subscription cap enforced per WebSocket session or per account, and how many concurrent `GrowwFeed` connections are allowed per API subscription? Does `GrowwFeed` queue or drop missed ticks/order updates during brief reconnects?

---

## Section C: Execution, Smart Orders, Testing & Latency

11. **Sandbox / Paper Trading / NSE Mock Trading Support:**
    - *Question:* Does Groww provide an isolated non-production **sandbox/paper-trading API environment** (note: the ₹0 Free Trial connects to production order endpoints!), and can API users test automated scripts against Groww during official **NSE/BSE Saturday mock trading sessions**?
12. **Atomic Basket / Iceberg Order Execution:**
    - *Question:* While `POST /v1/margins/detail/orders` supports multi-leg `FNO` basket margin estimation, is there any native single-call **basket order execution** or **iceberg/slicing** endpoint on the roadmap to mitigate legging risk?
13. **Smart Orders (`GTT` / `OCO`) Execution Mechanics & `MIS` Interaction:**
    - *Question:* When an `OCO` Smart Order (`POST /v1/order-advance/create`) triggers one leg, what is the guaranteed cancel latency on the opposing leg (preventing double-fill in violent spikes)? Are `OCO` orders supported with `MIS` intraday square-off behavior, and what happens if an account auto-squares off at `15:15–15:20 IST`?
14. **Exact Groww `MIS` Auto-Square-Off Window & Penalty Fees:**
    - *Question:* What is the exact cutoff minute (e.g., `15:15` vs `15:20 IST`) when Groww's RMS initiates automated `MIS` square-off, and what exact auto-square-off call-and-trade/RMS fee applies?
15. **Server Region & Egress Recommendation:**
    - *Question:* Which cloud region (e.g., AWS `ap-south-1` Mumbai) hosts Groww's Trade API gateway, and are there any cloud-provider IP blocks or WAF rules against standard Mumbai VPS Elastic IPs?
16. **Order Reference ID (`order_reference_id`) Server-Side Idempotency:**
    - *Question:* Does Groww enforce server-side uniqueness/deduplication on `order_reference_id` (rejecting accidental duplicate submissions within the same trading day), or is it strictly a pass-through client metadata field?
