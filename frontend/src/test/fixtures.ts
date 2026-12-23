// Test-only fixtures, shaped by the backend contracts. Never imported by app code.
export const NOW = "2026-12-10T08:00:00Z";
const meta = { generated_at: NOW, mode: "RESEARCH", is_mock: false, data_as_of: null, stale: false, next_cursor: null };

export const ID = (n: number) => `01JF${String(n).padStart(22, "0")}`;

export const envelope = (n: number, over: Record<string, unknown> = {}) => ({
  schema_version: "1",
  event_id: ID(n),
  occurred_at: NOW,
  source: "control-center",
  sequence: n,
  category: "SYSTEM",
  type: "SERVICE_STARTED",
  mode: "RESEARCH",
  outcome: "INFO",
  summary: `event ${n}`,
  trace_id: null,
  parent_event_id: null,
  task_id: null,
  duration_ms: null,
  retry_count: 0,
  refs: {},
  payload: {},
  error: null,
  ...over,
});

export const fixtures = {
  session: { token: "test-session-value-123", started_at: NOW },
  events: { data: { items: [{ stream_seq: 1, event: envelope(1) }] }, meta },
  services: {
    data: [
      {
        descriptor: {
          service_id: "market-scanner",
          name: "Market Scanner",
          kind: "DETERMINISTIC",
          process: "P1_MARKET_DATA",
          responsibility: "Acquire market data",
          modules: ["marketdata"],
          pausable: true,
        },
        status: "DISCONNECTED",
        status_detail: "No heartbeat yet",
        last_heartbeat: null,
        pending_commands: [],
      },
      {
        descriptor: {
          service_id: "risk-manager",
          name: "Risk Manager",
          kind: "DETERMINISTIC",
          process: "P2_TRADING_ENGINE",
          responsibility: "Authorise or reject every order intent",
          modules: ["risk"],
          pausable: false,
        },
        status: "DISCONNECTED",
        status_detail: "No heartbeat yet",
        last_heartbeat: null,
        pending_commands: [],
      },
    ],
    meta,
  },
  command: {
    data: {
      command_id: ID(9),
      command: "LOCKOUT_NEW_ENTRIES",
      target: null,
      status: "RECORDED",
      detail: "AWAITING_P2: the trading engine applies this from M10",
      trace_id: ID(8),
      stream_seq: 7,
    },
    meta,
  },
  error: { error: { code: "SESSION_TOKEN_REQUIRED", message: "missing token", trace_id: null } },
  ping: { type: "ping", at: NOW, latest_stream_seq: 4 },
  streamEvent: { type: "event", stream_seq: 5, is_mock: false, event: envelope(5) },
};
