# User Interaction, Safety & Accessibility Specification: QuantPilot Control Center

> **Alignment:** Strictly enforces `ADR-0001`, `ADR-0003`, and `SYSTEM_ARCHITECTURE.md` §6. Every UI control writes an audited request to `control.db` (`P3`), which `P2` evaluates independently against Risk Engine rules.

---

## 1. Interaction Classification & Confirmation Tiers

| Tier | Example Actions | Required UX Friction | Backend (`P2`/`P3`) Enforcement |
| :--- | :--- | :--- | :--- |
| **Tier 0 (Read-Only)** | Navigate modules, open Trace Drawer, filter events by ULID/`trace_id`, inspect charts, `⌘K` search | None (`< 100 ms` response) | Read-only SQLite WAL (`mode=ro`) / DuckDB queries |
| **Tier 1 (Low-Risk Ops)** | Pause `pausable: true` service (`market-scanner`, `strategy-evaluator`, `signal-generator`, `analytics-engine`), export Audit CSV | Confirmation popover + mandatory `reason` string | `P3` writes `OPERATOR_COMMAND` (`AUDIT`) to `control.db`; non-pausable services (`risk-manager`, `data-validator`, `execution-manager`, `portfolio-reconciler`, `supervisor`) have Pause disabled (`403` on backend) |
| **Tier 2 (Config / Strategy)** | Update risk threshold, switch to `PAPER` mode (`SET_MODE_PAPER`), toggle research strategy, promote `RESEARCH -> PAPER` | Diff modal (`Before -> After`) + mandatory `reason` field | Pydantic validation + `CONFIG_CHANGED` / `MODE_CHANGED` audit event; unvalidated strategies blocked from `PAPER`/`LIVE` |
| **Tier 3 (Emergency Lockout)** | Trigger `[ STOP TRADING ]` (`LOCKOUT_NEW_ENTRIES` or `CANCEL_PENDING_ENTRIES`), or request `RESUME` | Dedicated `role="alertdialog"` modal showing **open positions & pending entries**, impact explanation, and confirmation button | `P2` blocks new entries within `<= 2s` and records `LOCKOUT_ENTERED` (`RISK`); `RESUME` cannot override active automatic risk lockouts |
| **Prohibited in UI** | `SET_MODE_LIVE`, Direct arbitrary order placement, `FLATTEN_ALL` (Release 1) | **Blocked / Read-Only Info** (Explains offline `ADR-0003` CLI/host procedure for `LIVE`) | Backend has zero UI execution/live-toggle endpoints (`403 FORBIDDEN`) |

---

## 2. Emergency Stop Semantics (Aligned With `SYSTEM_ARCHITECTURE.md` §6)

Clicking persistent red `[ STOP TRADING ]` opens a focused confirmation dialog defining clear operational scope:
1. **`LOCKOUT_NEW_ENTRIES` (`REDUCE_ONLY` — Default):** Requests `P2` to block all new strategy entry intents immediately (`<= 2s`). Existing broker `SL`/`OCO`/`GTT` stops and exit logic remain active.
2. **`CANCEL_PENDING_ENTRIES`:** Blocks new entries **and** requests `P2` to cancel all open pending *entry* orders on Groww while keeping protective stops untouched.
3. **`PAUSE` Entry Generators (`strategy-evaluator`, `signal-generator`):** Freezes signal evaluation cleanly. **Pausing any service NEVER auto-liquidates open positions.**
4. **Emergency Liquidation (`FLATTEN_ALL` — Disabled in Release 1):** Explicitly marked `NOT ENABLED IN RELEASE 1` with clear note explaining why (never blindly liquidate manual holdings; requires future owner authorization + `system-owned` position tagging per `G09 #12` & `SYSTEM_ARCHITECTURE.md` §6).

---

## 3. Operating Mode Visibility & Live Activation Policy (`ADR-0003`)

- **Allowed from UI:** Viewing `RESEARCH` backtests, inspecting `PAPER` simulation, switching back to `PAPER` (`SET_MODE_PAPER`) at a safe checkpoint.
- **Never Allowed from UI (`SET_MODE_LIVE`):** `LIVE` mode cannot be activated via any button, toggle, or API request in QuantPilot Control Center (`ADR-0003`). The Settings -> Trading Mode view displays **read-only preflight readiness status** (`Auth Token`, `Static IP`, `Free Disk >= 10 GiB`, `Groww API Tier`, `Strategy Validation Gate`) and instructs the owner to execute the explicit host/CLI activation procedure when all three `ADR-0003` conditions are satisfied.

---

## 4. Keyboard Shortcuts & Accessibility Interactions

- **`⌘K` (or `Ctrl+K`):** Opens Global Trace & Entity Search (`trace_id` ULID, `order_ref`, `broker_order_id`, `instrument`, `strategy_id`).
- **`[`**: Toggles Left Navigation Rail (`224px` <-> `64px`) to maximize table/chart width on the `1280×800` MacBook Air M4 viewport.
- **`Esc`**: Closes active Trace Slide-Over Drawer or non-critical modal.
- **Accessibility:**
  - Modal dialogs (`role="alertdialog"`) trap keyboard focus and restore focus to the triggering element on close.
  - Top Bar `STALE DATA` and `CRITICAL` lockout transitions announce via `aria-live="assertive"`.
  - Every clickable table row supporting Trace Drawer inspection supports standard `Tab` + `Enter` activation.
