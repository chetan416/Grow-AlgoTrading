/**
 * The only way the UI talks to P3. Every response is validated against the
 * backend's JSON Schema (precompiled from shared/contracts/api) before React
 * sees it: a contract mismatch is shown as an error, never rendered as data.
 */
import type {
  CommandResponse,
  ErrorResponse,
  EventsResponse,
  HealthResponse,
  MarketDataStatusResponse,
  PaperOrdersResponse,
  PaperPortfolioResponse,
  ResearchTrialsResponse,
  RiskStatusResponse,
  ServicesResponse,
  SessionInfo,
  SettingsResponse,
  SystemStatusResponse,
  TraceResponse,
} from "./generated/types";
import {
  validateCommandResponse,
  validateErrorResponse,
  validateEventsResponse,
  validateHealthResponse,
  validateMarketDataStatusResponse,
  validatePaperOrdersResponse,
  validatePaperPortfolioResponse,
  validateResearchTrialsResponse,
  validateRiskStatusResponse,
  validateServicesResponse,
  validateSessionInfo,
  validateSettingsResponse,
  validateSystemStatusResponse,
  validateTraceResponse,
  type ValidateFn,
} from "./generated/validators";

export const TOKEN_HEADER = "X-QuantPilot-Token";
export const API = "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export function assertValid<T>(validate: ValidateFn, data: unknown, what: string): T {
  if (!validate(data)) {
    const first = validate.errors?.[0];
    const where = first ? `${first.instancePath || "/"} ${first.message ?? ""}` : "";
    throw new ApiError(0, "CONTRACT_MISMATCH", `${what} did not match its contract: ${where}`.trim());
  }
  return data as T;
}

async function parse<T>(res: Response, validate: ValidateFn, what: string): Promise<T> {
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    throw new ApiError(res.status, "BAD_RESPONSE", `${what}: response was not JSON (HTTP ${res.status})`);
  }
  if (!res.ok) {
    if (validateErrorResponse(body)) {
      const e = (body as ErrorResponse).error;
      if (res.status === 403 && e.code === "SESSION_TOKEN_REQUIRED") {
        // P3 restarted and issued a new token. Fetch it next time; never auto-resend
        // a command: the operator decides whether to repeat it.
        resetSession();
        throw new ApiError(403, e.code, "Control Center restarted: session renewed. Command NOT recorded; repeat it if still wanted.");
      }
      throw new ApiError(res.status, e.code, e.message);
    }
    throw new ApiError(res.status, "HTTP_ERROR", `${what}: HTTP ${res.status}`);
  }
  return assertValid<T>(validate, body, what);
}

async function get<T>(path: string, validate: ValidateFn, what: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { headers: { Accept: "application/json" }, cache: "no-store" });
  } catch {
    throw new ApiError(0, "P3_UNREACHABLE", "Control Center service is not reachable");
  }
  return parse<T>(res, validate, what);
}

// --- session token ---------------------------------------------------------------
// Fetched once and cached; dropped when P3 refuses it (P3 restarted with a new
// token), so the next request fetches the new one. Same-origin policy stops other
// sites reading it.

let sessionPromise: Promise<SessionInfo> | null = null;

export function getSession(): Promise<SessionInfo> {
  sessionPromise ??= get<SessionInfo>("/session", validateSessionInfo, "session").catch((e: unknown) => {
    sessionPromise = null;
    throw e;
  });
  return sessionPromise;
}

/** Forget the cached token (P3 restarted, or tests). */
export function resetSession(): void {
  sessionPromise = null;
}

async function post<T>(path: string, body: unknown, validate: ValidateFn, what: string): Promise<T> {
  const { token } = await getSession();
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json", [TOKEN_HEADER]: token },
      body: JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "P3_UNREACHABLE", "Control Center service is not reachable; command NOT recorded");
  }
  return parse<T>(res, validate, what);
}

// --- endpoints -------------------------------------------------------------------

export type Dataset = "live" | "demo";

export interface EventQuery {
  dataset: Dataset;
  after_event_id?: string;
  source?: string;
  type?: string;
  category?: string;
  outcome?: string;
  trace_id?: string;
  limit?: number;
}

export function eventQueryString(q: EventQuery): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v !== undefined && v !== "") p.set(k, String(v));
  }
  return p.toString();
}

export const api = {
  health: () => get<HealthResponse>("/health/metrics", validateHealthResponse, "health"),
  systemStatus: () => get<SystemStatusResponse>("/system/status", validateSystemStatusResponse, "system status"),
  settings: () => get<SettingsResponse>("/settings", validateSettingsResponse, "settings"),
  marketData: () =>
    get<MarketDataStatusResponse>("/marketdata/status", validateMarketDataStatusResponse, "market data status"),
  services: () => get<ServicesResponse>("/services", validateServicesResponse, "services"),
  // Read-only, simulated paper records and backtest trials (M8-M10).
  paperPortfolio: () =>
    get<PaperPortfolioResponse>("/paper/portfolio", validatePaperPortfolioResponse, "paper portfolio"),
  paperIntents: () => get<PaperOrdersResponse>("/paper/intents", validatePaperOrdersResponse, "paper orders"),
  riskStatus: () => get<RiskStatusResponse>("/risk/status", validateRiskStatusResponse, "risk status"),
  researchTrials: () =>
    get<ResearchTrialsResponse>("/research/trials", validateResearchTrialsResponse, "backtest trials"),
  events: (q: EventQuery) => get<EventsResponse>(`/events?${eventQueryString(q)}`, validateEventsResponse, "events"),
  trace: (traceId: string, dataset: Dataset) =>
    get<TraceResponse>(
      `/traces/${encodeURIComponent(traceId)}?dataset=${dataset}`,
      validateTraceResponse,
      "trace",
    ),
  command: (route: CommandRoute, command: OperatorCommand, reason: string) =>
    post<CommandResponse>(`/commands/${route}`, { command, reason }, validateCommandResponse, "command"),
  serviceCommand: (serviceId: string, action: "pause" | "resume", reason: string) =>
    post<CommandResponse>(
      `/services/${encodeURIComponent(serviceId)}/${action}`,
      { reason },
      validateCommandResponse,
      "service command",
    ),
};

/** The only four operator commands that exist (ADR-0003, R8). No LIVE, no FLATTEN_ALL. */
export const COMMANDS = {
  lockout: "LOCKOUT_NEW_ENTRIES",
  "cancel-pending": "CANCEL_PENDING_ENTRIES",
  resume: "RESUME",
  "mode-paper": "SET_MODE_PAPER",
} as const;
export type CommandRoute = keyof typeof COMMANDS;
export type OperatorCommand = (typeof COMMANDS)[CommandRoute];
