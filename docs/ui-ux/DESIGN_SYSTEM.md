# Design System Specification: QuantPilot Control Center

> **Visual Philosophy:** Institutional precision dark mode modeled for extended daytime NSE session readability (`09:00–16:00 IST`) on a MacBook Air M4 Retina display. Zero decorative gradients, zero glow animations, zero visual noise. Color is reserved strictly for financial polarity and system state.

---

## 1. Dark-Mode Color Palette & Semantic Tokens

| Token | Hex | Contrast on `#0B0F17` | Semantic Usage |
| :--- | :--- | :---: | :--- |
| `--bg-canvas` | `#0B0F17` | Base | Primary application background |
| `--bg-surface` | `#111827` | 1.2:1 lift | Cards, tables, charts, drawers |
| `--bg-surface-elevated` | `#1A2234` | 1.6:1 lift | Modals, active row hover, popovers |
| `--border-subtle` | `#1F2937` | — | Hairline structural borders (`1px solid`) |
| `--border-strong` | `#374151` | — | Focused inputs, active drawer dividers |
| `--text-primary` | `#F3F4F6` | `15.4:1` (AAA) | Headings, primary figures, symbols |
| `--text-secondary` | `#9CA3AF` | `6.8:1` (AA+) | Column headers, secondary metadata |
| `--text-muted` | `#6B7280` | `4.1:1` | Units, chart axis labels *(large/meta only)* |
| `--fin-positive` | `#10B981` | `8.2:1` (AAA) | Positive Net/Realized P&L, `APPROVED`, `MATCHED`, `RUNNING`/`OK` |
| `--fin-negative` | `#EF4444` | `5.3:1` (AA) | Negative P&L, `REJECTED`, `FAILED`, `CRITICAL`, Emergency Stop |
| `--status-warn` | `#F59E0B` | `9.2:1` (AAA) | `STALE DATA`, `PAUSED`, `PAPER` mode indicator, `POLLING FALLBACK`, `429` throttle |
| `--status-info` | `#3B82F6` | `4.9:1` (AA) | Selected trace node, `RESEARCH` / active filter selection |
| `--status-neutral` | `#64748B` | `4.6:1` (AA) | `IDLE`, `COMPLETED`, `DISABLED` |
| `--badge-ai-accent` | `#8B5CF6` | `5.1:1` (AA) | Exclusively marks offline `AI Research Assistant` (separates from deterministic services) |

### Strict Color Restraint Rules
- **Never** color positive/negative numbers purely by green/red alone; always include explicit `+` / `−` signs and directional arrows (`▲`/`▼`) for colorblind accessibility.
- **Mode Distinction:**
  - `RESEARCH`: Neutral Slate pill (`#64748B` border)
  - `PAPER`: Amber pill (`#F59E0B` text + subtle `#F59E0B20` fill)
  - `LIVE`: High-visibility Emerald/Crimson frame (`#EF4444` border with explicit `LIVE CAPITAL` label) so the owner can *never* mistake paper for live trading!

---

## 2. Typography & Numerical Alignment

- **UI Sans Font:** `-apple-system, BlinkMacSystemFont, "Inter", "SF Pro Text", sans-serif` (zero extra webfont download overhead on macOS!).
- **Monospace Financial & ID Font:** `"JetBrains Mono", "SF Mono", ui-monospace, monospace`
- **Mandatory Financial Rule:** Every price, P&L, percentage, bps, timestamp, ID, and table cell containing numbers **must** apply:
  ```css
  font-variant-numeric: tabular-nums;
  font-feature-settings: "tnum" 1;
  ```
- **Type Scale:**
  - `Page Title`: `18px / 600` (`-0.01em`)
  - `KPI Hero Figure`: `24px / 600` (`tabular-nums`, monospace)
  - `Section Header`: `13px / 600` (`uppercase`, `0.04em` tracking, `--text-secondary`)
  - `Body / Table Cell`: `13px / 400` (`20px` line-height for compact financial density)
  - `Metadata / Freshness Footer`: `11px / 500` (`--text-secondary`)

---

## 3. Spacing, Radius & Layout Grid

- **Base Grid Unit:** `4px` (`4, 8, 12, 16, 20, 24px`).
- **Card Padding:** `16px` (`p-4`), internal metric gap `8px`.
- **Border Radius:** Crisp `6px` (`rounded-md`) for panels/cards; `4px` (`rounded`) for status pills and buttons.
- **Table Density:** Compact `36px` row height (`py-1.5 px-3`) allowing 15–20 orders or events on a MacBook Air 1280×800 screen without excessive scrolling.

---

## 4. Standard Component State Patterns (Mandatory Across Every Widget)

| State | Visual Specification | Required Behavior |
| :--- | :--- | :--- |
| **Loading** | Crisp skeleton shimmer matching exact row/card height (`animate-pulse bg-slate-800/60`) | Never shift layout once data resolves; timeout warning after `> 5s`. |
| **Empty** | Centered neutral icon + explicit factual message (e.g., `"No live orders placed today in PAPER mode"`) | Never fill empty charts with placeholder fake curves! |
| **Stale Data** | Amber `2px` top accent border + pill `[STALE: Last update 24s ago]` | Freeze live tickers at last valid server timestamp; never interpolate fake ticks. |
| **Disconnected** | Persistent banner in Top Bar + grayed-out stale overlays (`UI Stream: OFFLINE — Retry in 4s`) | Preserve read-only access to cached SQLite historical views; disable mutating buttons unless HTTP health checks succeed. |
| **Error** | Inline red callout with error code, endpoint, timestamp, and `[Retry]` action | Never fail silently with blank white/dark boxes. |
| **Insufficient Sample** | Metric renders `"-- (N < 30)"` with muted tooltip explaining statistical threshold | Protects against misleading Sharpe/Win-Rate displays on 2–3 trades. |

---

## 5. Charting Governance Rules

1. **Every chart MUST display a persistent header/footer strip** containing:
   - **Mode Badge** (`RESEARCH` / `PAPER` / `LIVE`)
   - **Time Period** (e.g., `2026-12-01 to 2026-12-10 IST`)
   - **Units** (`₹ INR`, `%`, `bps`)
   - **Data Freshness** (`Updated 10:42:15 IST` or `EOD 15:30 IST`)
2. **Engine Assignment:**
   - **TradingView Lightweight Charts (Canvas):** OHLCV candlesticks, Volume histogram, Equity Curve, Drawdown Curve (`60 FPS` on M4, zero SVG DOM bloat).
   - **Recharts (SVG):** Monthly/Daily P&L bar charts, Strategy Attribution bars, Asset Allocation breakdowns (`< 200` data points max).

---

## 6. Accessibility (WCAG 2.1 AA)

- Minimum `4.5:1` contrast on all interactive text and financial data.
- Visible `2px` `#3B82F6` keyboard focus rings (`focus-visible:outline-2`).
- Complete keyboard operability (`Tab`, `Enter`, `Esc` to close drawers/modals, `⌘K` global trace palette, `[` sidebar toggle).
- All status badges and emergency actions include `aria-label`, `role="status"` for live alert regions, and `role="alertdialog"` with focus trap for Emergency Stop and Live Mode confirmation modals.
