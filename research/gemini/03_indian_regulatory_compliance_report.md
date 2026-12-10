# Deliverable 3: Indian Regulatory Compliance Report (Module 2)

> **Regulatory Cut-Off Date:** December 10, 2026.
> **Core Verdict:** Running a **personal, self-developed algorithm** on one's own capital via Groww APIs is **legally permitted** under SEBI's active 2025–2026 retail algorithmic trading framework, provided the user qualifies as a **"tech-savvy retail investor"**, operates strictly within the **10 orders-per-second (OPS)** unregistered threshold (or registers the strategy above 10 OPS), binds API keys to a **whitelisted Static IP**, satisfies **OAuth + 2FA + daily logout** rules, executes the **mandatory exchange undertaking**, and never distributes signals or manages third-party funds.

---

## 1. Chronological Regulatory Timeline & Primary Sources `[Verified Fact]`

| Date | Regulator / Exchange | Circular / Notice No. | Title / Core Mandate | Effective / Milestone Date |
| :--- | :--- | :--- | :--- | :--- |
| **Feb 4, 2025** | **SEBI** | `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013` | *Safer participation of retail investors in Algorithmic trading* (Master framework: broker as principal, Static IP, Algo ID, OAuth+2FA, White/Black box) | Initially Aug 1, 2025 (extended) |
| **May 5, 2025** | **NSE** | `NSE/INVG/67858` | *Implementation Standards for Safer Participation of Retail Investors in Algorithmic Trading* (API key controls, 10 OPS rule, Static IP standards, audit trails) | Phased |
| **Jul 22, 2025** | **NSE** | `NSE/INVG/69255` | *Detailed Operational Modalities* (Vendor empanelment, algo registration workflows, broker server hosting rules) | Phased |
| **Jul 23, 2025** | **BSE** | `Notice No. 20250723-41` | *Operational Modalities and Standards for Retail Algorithmic Trading* | Phased |
| **Jul 29, 2025** | **SEBI** | `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/108` | First timeline extension circular | Oct 1, 2025 |
| **Aug 29, 2025** | **BSE** | `Notice No. 20250829-12` | Revised operational timelines / modalities update | Phased |
| **Sep 19, 2025** | **NSE** | `NSE/INVG/70309` | Corrigendum / Clarifications on Algo Provider empanelment criteria | Phased |
| **Sep 22, 2025** | **BSE** | `Notice No. 20250922-19` | Updated detailed operational modalities | Phased |
| **Sep 30, 2025** | **SEBI** | `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/132` | Glide path extension establishing final compliance milestones | **Apr 1, 2026** (Full Go-Live) |
| **Oct 31, 2025** | Exchanges | Milestone 1 (under glide path) | Deadline for brokers to apply for registration of retail algo products | Oct 31, 2025 |
| **Nov 30, 2025** | Exchanges | Milestone 2 (under glide path) | Deadline to complete retail algo registration | Nov 30, 2025 |
| **Jan 3–5, 2026** | Exchanges | Milestone 3 & Cutoff | Mandatory mock trading (Jan 3); non-compliant brokers barred from onboarding new retail API clients (Jan 5) | Jan 3–5, 2026 |
| **Apr 1, 2026** | **SEBI / NSE / BSE** | Framework Full Implementation | **Mandatory enforcement across all Indian brokers**: Static IP, Algo ID tagging, OAuth+2FA, broker RMS & 5-year audit trail | **Active since Apr 1, 2026** |
| **Nov 20, 2026** | **NSE** | `NSE/INSP/77559` (Circular 58/2026) | *Tech-savvy Retail Investors and misuse of Static IP facilities* — Strict crackdown on vendor static-IP loopholes; mandatory client undertaking | **Immediate (Nov 2026)** |
| **Nov 23, 2026** | **BSE** | `Notice No. 20261123-13` | Parallel BSE directive restricting Static IP API access exclusively to self-coding tech-savvy retail clients + grievance waiver | **Immediate (Nov 2026)** |

---

## 2. Personal Self-Developed Algo vs. Third-Party Algo Provider Matrix `[Verified Fact]`

| Regulatory Dimension | Personal Self-Developed Algo ("Tech-Savvy Retail Investor") | Third-Party Algo Provider / Vendor (White-Box or Black-Box) |
| :--- | :--- | :--- |
| **Legal Definition** | Individual retail investor with programming knowledge who designs, codes, and runs custom strategy logic exclusively for their own account (and optionally permitted immediate family accounts). | External vendor/platform offering automated strategies or execution tools to multiple retail clients. |
| **Exchange Empanelment** | **Not required** (so long as strictly personal and not commercialized, shared publicly, or offered to outside clients). | **Mandatory.** Must be empanelled with NSE/BSE and formally onboarded by the broker as an agent. |
| **SEBI Research Analyst (RA) Registration** | **Not required** for trading one's own capital. *(Trigger warning: offering signals, Telegram alerts, copy-trading, or SaaS to third parties triggers RA/IA/vendor rules.)* | **Mandatory for Black-Box Algos** (where logic is hidden/non-replicable by the retail user). White-Box providers disclose full replicable logic. |
| **Static IP Whitelisting** | **Mandatory.** Primary Static IP (+ optional Secondary backup IP). Strictly restricted to self-coding investors under `NSE/INSP/77559` & `BSE 20261123-13`. | Vendors **cannot** bypass server-hosting rules by telling retail users to obtain Static IPs as fake "tech-savvy" users. |
| **Static IP Modification Limit** | Allowed max **once per week** (every 7 days) unless exceptional operational justification is accepted by broker. | Managed at broker/empanelled infrastructure level. |
| **Family IP Sharing** | Permitted among **immediate family members** only upon formal written/email request + 2FA validation submitted to the broker. | Prohibited across unrelated clients. |
| **Hosting Location** | **Client-side allowed:** Local Mac (with ISP static IP) OR personal Cloud VPS (e.g., AWS Mumbai with Elastic IP). | **Broker server hosting mandatory:** Execution logic must run on broker-controlled/approved servers per SEBI/NSE rules. |
| **Orders-Per-Second (OPS) Ceiling** | Up to **10 orders per second (OPS)** per exchange, per segment without formal exchange strategy registration. | Must register each strategy; above 10 OPS or vendor-driven execution requires formal exchange registration & unique Algo ID. |
| **Algo ID Tagging** | Orders $\le$ 10 OPS carry a **generic exchange-designated Algo ID** (commonly `99999`) injected via broker OMS. Orders $>$ 10 OPS require a **unique registered Algo ID**. | Every order must carry a **unique exchange-issued Algo ID** mapped to the pre-approved strategy. |
| **API Key Segregation** | All unregistered ($\le$ 10 OPS) custom scripts must route through **one designated API key** per segment/setup; separate keys are required for formally registered algos. | Distinct mapped keys/integrations tied to specific registered Algo IDs. |
| **Authentication & Session Life** | **OAuth + 2FA** mandatory; **compulsory daily logout** before next trading day (Groww invalidates tokens at 6:00 AM IST). | OAuth + 2FA + compulsory daily session reset; broker retains full control as Principal. |
| **Client Undertaking / Grievance Recourse** | **Mandatory (`NSE/INSP/77559` / `BSE 20261123-13`):** Client must declare programming capability and **waive recourse to Exchange Investor Grievance Mechanism** for losses from own algo logic. | Broker acts as Principal and assumes regulatory accountability for empanelled vendor execution & RMS checks. |
| **Modifications & Material Changes** | Unregistered $\le$ 10 OPS: Confirm internal broker policy (below registration threshold). Registered $>$ 10 OPS: Material logic/API/RMS changes require **re-registration**. | Any material change to core logic, API architecture, or black-box code requires **fresh registration / recertification**. |
| **Audit Trail Retention** | Broker preserves complete logs (Algo ID, Static IP, API key, RMS outcomes) for **5 years minimum**. Retail trader should maintain parallel immutable local logs. | Broker preserves complete 5-year audit trail; vendor subject to exchange/broker inspection. |

---

## 3. Deep-Dive on Specific Compliance Mechanics

### 3.1 The 10 Orders-Per-Second (OPS) Threshold vs. Groww Rate Limits
- Under NSE/SEBI rules, the **10 OPS** limit applies **per exchange, per segment** (e.g., NSE Cash vs NSE F&O).
- **Important Interaction with Groww API:** Groww enforces a categorical rate limit of **10 order requests/sec** AND **250 order requests/min** across `create`, `modify`, and `cancel` (`Deliverable 2`). Notice that `250 / 60 = 4.17 requests/sec` sustained average! Thus, Groww's own broker-level throttling keeps an individual API account safely inside the `10 OPS` unregistered regulatory boundary—**unless** a script fires bursts > 10 requests in a 1-second window across multiple sub-endpoints or misuses concurrent sessions, which triggers HTTP `429` or broker-level RMS blocking.
- **Compliance Safeguard:** Our Order Execution Engine (`Deliverable 8`) should enforce a hard client-side token-bucket cap well below the legal cliff—e.g., **max 5 orders/sec** and **max 150 order API calls/min**—to eliminate any risk of inadvertently tripping the 10 OPS threshold or `429` throttling during volatile stop-loss cascades.

### 3.2 "Tech-Savvy Retail Investor" & November 2026 Static IP Crackdown
- Circulars `NSE/INSP/77559` (Nov 20, 2026) and `BSE Notice 20261123-13` (Nov 23, 2026) were triggered because third-party platforms coached non-technical retail clients to obtain cloud Static IPs and pose as "tech-savvy" developers to circumvent empanelment and broker-server hosting rules.
- **Implication for Our Project:**
  1. Writing Python strategies locally using Claude Code/Pro as an engineering assistant—where **we own, understand, audit, and maintain the entire codebase** on our personal Mac or dedicated private VPS—fits the genuine "tech-savvy retail investor" profile, **provided** we do NOT run opaque third-party black-box binaries or connect to third-party signal servers.
  2. Groww (as our Trading Member) is obligated to obtain our **written/digital undertaking** affirming that we code our own algorithm and waive Exchange Investor Grievance Mechanism claims for losses caused by our own algorithmic bugs.
  3. **Mac Static IP Reality Check:** Residential Indian ISPs often use CGNAT or dynamic IPv4 leases, and changing a whitelisted IP on Groww is capped at **once every 7 days**. Therefore, either purchase a true dedicated **static IPv4 add-on** from your home broadband ISP (verify no CGNAT!) OR deploy execution from a **single Mumbai cloud VPS with a fixed Elastic IP** (with a secondary static IP configured as failover).

### 3.3 Order-to-Trade Ratio (OTR) & Exchange Microstructure Rules `[Verified Fact]`
Even below 10 OPS, all algorithmic orders count toward the broker/client **Order-to-Trade Ratio (OTR)**:
$$\text{OTR} = \frac{\text{Total Orders Placed + Modified}}{\text{Total Orders Executed (Traded)}}$$
- NSE levies progressive per-order penalty slabs once OTR crosses **50** (`~2 paise` per excess order for `50 <= OTR < 250`, `~10 paise` for `250 <= OTR < 500`, higher above `500`), and **OTR >= 500** triggers mandatory **cooling-off restrictions** (barred for first 15 minutes next day / risk-reduction mode).
- Therefore, quote-stuffing or frequent limit-order chasing/canceling (e.g., modifying limit orders every second without fills) is both technically slow via Groww AND financially penalized under NSE OTR surveillance.

### 3.4 Audit Trail & Recordkeeping `[Verified Fact]`
- Brokers must retain API/algo audit trails for **5 years**.
- As an independent best practice (and to defend against income tax scrutiny under Section 44AA / 44AB and potential broker reconciliation disputes), our Mac/VPS system must store an append-only, UTC+IST microsecond-timestamped execution log capturing:
  - Strategy version Git SHA
  - Exact input market snapshot/bar hash
  - Signal rationale & Risk Engine approval record
  - `order_reference_id`, `groww_order_id`, exchange order ID, Algo ID, Static IP used, and HTTP latency.

---

## 4. Compliance Questions Requiring Written Confirmation from Groww

The following critical ambiguities **cannot be inferred from public Groww docs** and must be confirmed in writing with Groww Support/Compliance before live trading (`Deliverable 14`):
1. **Tech-Savvy Undertaking (`NSE/INSP/77559` & `BSE 20261123-13`):** Where and how does Groww collect the mandatory November 2026 self-declaration and Investor Grievance waiver from API users? Is existing Static IP dashboard registration alone still valid, or is an updated e-sign required?
2. **Algo ID Tagging Behavior:** Confirm whether Groww's OMS automatically tags all personal API orders (`<= 10 OPS`) with the generic `99999` Algo ID, and whether multi-strategy personal bots must all share **one designated API key** per exchange/segment under `NSE/INVG/67858`.
3. **Unattended TOTP vs. OAuth + 2FA:** Confirm whether Groww's API Key + Secret + `pyotp` automated morning token generation complies fully with SEBI's post-April 2026 OAuth + 2FA daily login mandate, or if Groww plans to enforce manual interactive browser login daily.
4. **Algo Modification Rules for `<= 10 OPS`:** Confirm whether modifying parameters or strategy code in a personal self-developed `<= 10 OPS` algorithm requires any prior notification or re-approval on Groww's portal.
5. **NSE Mock Trading Access:** Does Groww support retail API user participation in NSE/BSE Saturday mock trading sessions (`NSE/INVG/67858`) for testing API execution logic safely?
6. **OTR Monitoring:** Does Groww impose a stricter internal client-level OTR cap below NSE's 50 threshold before throttling or suspending API access?

---

## 5. Sources
- SEBI Circular `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013` (Feb 4, 2025): https://www.sebi.gov.in
- SEBI Extension Circulars `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/108` (Jul 29, 2025) & `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/132` (Sep 30, 2025)
- NSE Circulars: `NSE/INVG/67858` (May 5, 2025), `NSE/INVG/69255` (Jul 22, 2025), `NSE/INVG/70309` (Sep 19, 2025), `NSE/INSP/77559` / Circular 58/2026 (Nov 20, 2026) — https://www.nseindia.com
- BSE Notices: `20250723-41` (Jul 23, 2025), `20250829-12` (Aug 29, 2025), `20250922-19` (Sep 22, 2025), `20261123-13` (Nov 23, 2026) — https://www.bseindia.com
- NSE Order-to-Trade Ratio (OTR) Guidelines — https://www.nseindia.com
- Groww Static IP & API Documentation — https://groww.in/trade-api/docs
