# Component Hierarchy & Frontend Architecture Specification

> **Stack:** React 18+ • TypeScript (strict) • Vite • Tailwind CSS • shadcn/ui (Radix primitives) • TanStack Query v5 • TradingView Lightweight Charts (`lightweight-charts`, Apache 2.0) • Recharts (for aggregated summaries only).

---

## 1. Top-Level Component Hierarchy

```text
AppRoot
├── QueryClientProvider (TanStack Query — staleTime & polling fallback policies)
├── TelemetryStreamProvider (Single shared WebSocket manager + sequence deduplication)
├── AppShell
│   ├── TopCommandBar
│   │   ├── ModeBadge (RESEARCH | PAPER | LIVE)
│   │   ├── MarketClockBadge (NSE Session + IST clock)
│   │   ├── HealthPillGroup (Broker API | Market Feed | UI Stream)
│   │   ├── DailyRiskMiniMeter
│   │   ├── GlobalSearchTrigger (⌘K)
│   │   └── EmergencyStopTrigger (Always accessible crimson CTA)
│   ├── LeftNavigationRail (Collapsible 224px <-> 64px, Module groups A–K)
│   ├── MainWorkspace (Lazy-loaded route views per Module A–K)
│   ├── GlobalTraceDrawer (Slide-over right panel openable from ANY order/signal/alert)
│   ├── GlobalCommandPalette (⌘K search across trace_id, order_id, symbol, strategy_id)
│   └── EmergencyStopModal (4-Tier safety confirmation dialog)
```

---

## 2. Shared Financial & Observability Primitives (`src/components/shared/`)

| Component | Props Contract (Summary) | Rendering & Safety Guarantee |
| :--- | :--- | :--- |
| `<MoneyValue />` | `amount: string \| null`, `currency: 'INR'`, `showSign?: boolean`, `polarity?: boolean` | Parses decimal INR strings (`"1234.50"` per `API_CONTRACTS.md` §4, never binary floats), renders `tabular-nums`, Indian grouping (`₹10,14,820.00`), explicit `+`/`−`, `"--"` on `null`. |
| `<PnLBreakdownCard />` | `gross`, `brokerage`, `taxes`, `slippage`, `net`, `realized`, `unrealized`, `mode`, `updatedAt` | Forces explicit breakdown tooltip/rows; prohibits displaying Gross as Net. |
| `<FreshnessBadge />` | `lastUpdateIso: string \| null`, `staleThresholdSec: number` | Live ticks seconds elapsed; flips amber `STALE` automatically if `age > staleThresholdSec`. |
| `<AgentStatusBadge />` | `status: ServiceStatus` (`IDLE`..`DISABLED`), `kind: 'DETERMINISTIC' \| 'AI_OFFLINE'` | Enforces distinct styling matching `service_descriptor.schema.json`. |
| `<TraceLink />` | `traceId: string`, `label?: string` | Clickable monospace pill that opens `GlobalTraceDrawer` or navigates to `/traces/:traceId`. |
| `<DataStateBoundary />` | `isLoading`, `error`, `isEmpty`, `isStale`, `staleAgeSec`, `children` | Uniform Loading / Error / Empty / Stale wrapper used by every module card and table. |
| `<LightweightEquityChart />` | `series: EquityPoint[]`, `drawdown: DrawdownPoint[]`, `mode`, `timeframe`, `updatedAt` | Imperative `useRef` Canvas lifecycle with strict `.remove()` cleanup on unmount (zero M4 memory leaks). |
| `<LightweightCandleChart />` | `candles: OHLCV[]`, `overlays?: LineSeries[]`, `markers?: TradeMarker[]`, `isStale` | Canvas chart updated via `.update()` on new closed/live bars without React state thrashing. |
| `<RechartsSummaryChart />` | `data: PeriodBucket[]`, `metric: 'net_pnl' \| 'allocation'` | Strictly bounded `< 200` SVG points for aggregated bars/breakdowns. |

---

## 3. Module-Specific Component Decomposition

- **Module A (`OverviewPage`):** `ExecutiveKpiStrip`, `EquityAndDrawdownPanel`, `StrategyContributionTable`, `AllocationSummaryPanel`, `RecentOrdersList`, `CriticalAlertsFeed`.
- **Module B (`AgentOpsPage`):** `ServiceVsAiSummaryBar`, `AgentRegistryTable`, `AgentDetailDrawer` (contract, task history, failure traceback summary, safe `Pause`/`Resume` action).
- **Module C (`TraceabilityPage`):** `TraceFilterToolbar` (10-facet filters), `ChronologicalEventTable` (virtualized list via `@tanstack/react-virtual` for 10,000+ rows at 60 FPS on M4), `TraceCausalTimeline`, `DecisionEvidenceInspector` (renders structured `input_refs`, `rule_evaluations`, `tool_calls`, `api_calls` — never CoT!).
- **Module D (`AnalyticsPage`):** `CostWaterfallHeader`, `NetVsGrossEquityPanel`, `PeriodPnLBarChart`, `AttributionTabs` (`Strategy` | `Instrument` | `Closed Trades`), `ElevenMetricsScorecard` (with `N >= 30` sample-size guard).
- **Module E (`MarketsPage`):** `FeedHealthBanner`, `WatchlistDataGrid`, `MarketChartWorkspace`, `Top5DepthAndFeaturesPanel` (strictly shows `"Unavailable"` when trial/unsubscribed).
- **Module F (`StrategyLabPage`):** `StrategyListPanel`, `StrategyRulesAndDiffView`, `ValidationScorecardView` (`WFA`, `CPCV`, `DSR`, `PBO`), `PaperVsLiveComparisonTable`, `StrategyComparisonModal`, `ModePromotionChecklistModal`.
- **Module G (`RiskCenterPage`):** `RiskMetersStrip`, `FourTierEmergencyPanel`, `RiskDecisionsTable` (expandable rule failure reason), `ActiveLockoutsBanner`.
- **Module H (`OrdersPage`):** `OrderStatusTabs`, `ExecutionOrdersTable`, `SlippageLatencySummary`, `OrderDetailDrawer` (links `Strategy -> Signal -> RiskDecision -> Task -> Broker Payload -> Recon`).
- **Module I (`SystemHealthPage`):** `M4ResourceGauges` (CPU P/E, RAM/Pressure, Swap, Thermal), `ProcessUptimePanel`, `SqliteWalBackupCard`, `GrowwRateBucketMeters`, `SystemAlertRulesFeed`.
- **Module J (`AuditPage`):** `AuditFilterBar`, `ImmutableAuditTable`, `SignedReportExportControl`.
- **Module K (`SettingsPage`):** `SettingsCategoryTabs` (read-only until M11 per `API_CONTRACTS.md` R10; risk limits tighten-only once enabled), `VersionedConfigViewer`, `CredentialConfigStatusPanel` (strictly `configured: true | false` booleans per secret name — zero masked prefixes/suffixes per R7).

---

## 4. State Management & Memory Hygiene on MacBook Air M4

- **Server State (`TanStack Query`):** Caches REST slices (`gcTime: 5 minutes`, `refetchOnWindowFocus: false` for heavy backtest reports so switching browser tabs never triggers redundant DuckDB scans!).
- **Live Telemetry Buffer (`Zustand` or scoped `useRef` ring buffer):** Caps in-memory live event stream at **max 1,000 recent events** and **max 500 candles per open chart** in the browser, keeping Chrome/Safari tab RAM strictly under **`250–350 MB`**.
- **Table Virtualization:** Use `@tanstack/react-virtual` for Modules C, H, and J so scrolling 10,000+ events renders only ~25 visible DOM rows.
