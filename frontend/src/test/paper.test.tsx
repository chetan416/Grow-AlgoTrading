import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { resetSession } from "../api/client";
import {
  validatePaperOrdersResponse,
  validatePaperPortfolioResponse,
  validateResearchTrialsResponse,
  validateRiskStatusResponse,
} from "../api/generated/validators";
import { makeQueryClient } from "../lib/queryClient";
import { PAGES } from "../lib/pages";
import { OrdersPage } from "../pages/OrdersPage";
import { PortfolioPage } from "../pages/PortfolioPage";
import { ResearchPage } from "../pages/ResearchPage";
import { RiskPage } from "../pages/RiskPage";
import { mockFetch } from "./fetchMock";
import { fixtures, NOW } from "./fixtures";

afterEach(() => {
  vi.unstubAllGlobals();
  resetSession();
});

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const meta = { generated_at: NOW, mode: "PAPER", is_mock: false, data_as_of: null, stale: false, next_cursor: null };
const PATH = "data/paper/trading.db";
const none = { available: false, path: PATH, detail: "No paper records yet: the paper jobs have not run" };
const ok = { available: true, path: PATH, detail: "Simulated paper records written by the P2 jobs" };
const INTENT = "a".repeat(64);
const snap = (session: string, equity: number) => ({ session, equity, cash: equity - 200_000, exposure: 200_000, costs_cum: 450 });

const portfolio = (over: Record<string, unknown> = {}) => ({
  data: {
    simulated: true,
    source: ok,
    capital_inr: 2_000_000,
    start: "2026-12-01",
    latest: snap("2026-12-03", 2_010_000),
    net_return: 0.005,
    gross_return: 0.005225,
    positions: [{ symbol: "INFY", shares: 100, strategy_id: "tf1", entry_session: "2026-12-02", entry_price: 1999.5 }],
    strategies: [{ strategy_id: "tf1", net_pnl: 10_000, costs: 450, gross_pnl: 10_450 }],
    history: [snap("2026-12-01", 2_000_000), snap("2026-12-02", 1_995_000), snap("2026-12-03", 2_010_000)],
    last_evening: "2026-12-03",
    last_evening_at: NOW,
    recent_steps: [{ session: "2026-12-03", step: "evening.done", completed_at: NOW, detail: "" }],
    ...over,
  },
  meta,
});

const order = (over: Record<string, unknown> = {}) => ({
  intent_id: INTENT,
  session: "2026-12-04",
  signal_date: "2026-12-03",
  strategy_id: "vb1",
  strategy_version: "1.0.0",
  symbol: "TCS",
  side: "BUY",
  quantity: 20,
  reference_price: 3500,
  limit_price: null,
  exit_reasons: [],
  status: "RISK_REJECTED",
  history: [
    { status: "PROPOSED", at: NOW, detail: "" },
    { status: "RISK_REJECTED", at: NOW, detail: "exposure.position" },
  ],
  risk_verdict: "REJECTED",
  risk_decision_id: "01JF0000000000000000000001",
  failed_rules: ["exposure.position"],
  fills: [],
  ...over,
});

const risk = (over: Record<string, unknown> = {}) => ({
  data: {
    simulated: true,
    source: ok,
    lockout: "UNLOCKED",
    causes: [],
    exits_allowed: true,
    peak_equity: 2_010_000,
    last_mark: 2_010_000,
    last_mark_session: "2026-12-03",
    drawdown: 0,
    approved: 3,
    rejected: 1,
    rejections_by_rule: { "exposure.position": 1 },
    decisions: [],
    events: [],
    ...over,
  },
  meta,
});

describe("paper contracts", () => {
  it("fixtures match the backend contracts, and simulated cannot be false", () => {
    expect(validatePaperPortfolioResponse(portfolio())).toBe(true);
    expect(validateRiskStatusResponse(risk())).toBe(true);
    const orders = { data: { simulated: true, source: ok, counts: {}, total: 1, items: [order()] }, meta };
    expect(validatePaperOrdersResponse(orders)).toBe(true);
    expect(validatePaperPortfolioResponse(portfolio({ simulated: false }))).toBe(false);
    expect(validatePaperOrdersResponse({ ...orders, data: { ...orders.data, items: [order({ status: "SENT_LIVE" })] } })).toBe(false);
    expect(validateResearchTrialsResponse({ data: { simulated: false, available: false, path: "x", total: 0, items: [], holdout_claims: [] }, meta })).toBe(false);
  });

  it("the navigation no longer marks these pages as coming later", () => {
    const later = Object.fromEntries(PAGES.map((p) => [p.label, p.available]));
    expect([later.Risk, later.Orders, later.Portfolio, later.Research]).toEqual([null, null, null, null]);
  });
});

describe("PortfolioPage", () => {
  it("says the paper jobs have not run, with no numbers", async () => {
    mockFetch({ "GET /api/v1/paper/portfolio": { body: portfolio({ source: none, latest: null, capital_inr: null, start: null, net_return: null, gross_return: null, positions: [], strategies: [], history: [], last_evening: null, last_evening_at: null, recent_steps: [] }) } });
    wrap(<PortfolioPage />);
    expect(await screen.findByText(/paper jobs have not run/)).toBeTruthy();
    expect(screen.getByText(/SIMULATED/)).toBeTruthy();
    expect(screen.queryByText(/₹/)).toBeNull();
  });

  it("shows equity, gross and net, positions and the daily change, labelled simulated", async () => {
    mockFetch({ "GET /api/v1/paper/portfolio": { body: portfolio() } });
    wrap(<PortfolioPage />);
    expect(await screen.findByText("INFY")).toBeTruthy();
    expect(screen.getByText(/SIMULATED/)).toBeTruthy();
    expect(screen.getByText("+0.50%")).toBeTruthy(); // net
    expect(screen.getByText("+0.52%")).toBeTruthy(); // gross
    expect(screen.getByText("+₹10,450")).toBeTruthy(); // tf1 gross P&L
    expect(screen.getByText("−₹5,000")).toBeTruthy(); // 2026-12-02 change: sign in text, not colour only
    const closes = screen.getByText("Session closes").closest("div.rounded-md") as HTMLElement;
    const rows = within(closes).getAllByRole("row");
    expect(rows[1]?.textContent).toContain("2026-12-03"); // newest first
  });

  it("shows UNAVAILABLE when P3 sends something off-contract", async () => {
    mockFetch({ "GET /api/v1/paper/portfolio": { body: portfolio({ simulated: false }) } });
    wrap(<PortfolioPage />);
    expect(await screen.findByText(/UNAVAILABLE/, undefined, { timeout: 4000 })).toBeTruthy();
  });
});

describe("OrdersPage", () => {
  it("shows why risk rejected an order, and its history on demand", async () => {
    const filled = order({
      intent_id: "b".repeat(64),
      symbol: "INFY",
      status: "FILLED",
      risk_verdict: "APPROVED",
      failed_rules: [],
      history: [{ status: "FILLED", at: NOW, detail: "FILLED" }],
      fills: [{ session: "2026-12-04", status: "FILLED", quantity: 20, price: 3503.5, costs: 21.4, slippage_bps: 10 }],
    });
    mockFetch({
      "GET /api/v1/paper/intents": {
        body: { data: { simulated: true, source: ok, counts: { RISK_REJECTED: 1, FILLED: 1 }, total: 2, items: [order(), filled] }, meta },
      },
    });
    const user = userEvent.setup();
    wrap(<OrdersPage />);
    expect(await screen.findByText("TCS")).toBeTruthy();
    expect(screen.getAllByText("exposure.position").length).toBeGreaterThan(0);
    expect(screen.getByText(/20 @ ₹3,503.50/)).toBeTruthy();
    expect(screen.queryByText(/Place order|Buy now|Submit order/i)).toBeNull();
    await user.click(screen.getByRole("button", { name: /History of BUY TCS/ }));
    expect(screen.getByText(/signal 2026-12-03/)).toBeTruthy();
  });
});

const opCause = {
  cause: "OPERATOR",
  since: NOW,
  session: "2026-12-04",
  actor: "operator",
  detail: "testing the kill switch",
  clears: "Operator RESUME",
};

describe("RiskPage", () => {
  it("records a RESUME only with a reason, and only while locked", async () => {
    const calls = mockFetch({
      "GET /api/v1/risk/status": { body: risk({ lockout: "REDUCE_ONLY", causes: [opCause] }) },
      "POST /api/v1/commands/resume": { status: 202, body: { ...fixtures.command, data: { ...fixtures.command.data, command: "RESUME" } } },
    });
    const user = userEvent.setup();
    wrap(<RiskPage />);
    const record = (await screen.findByRole("button", { name: /record RESUME/i })) as HTMLButtonElement;
    expect(record.disabled).toBe(true);
    await user.type(screen.getByLabelText(/Resume: reason/), "kill switch test done");
    await user.click(record);
    expect(await screen.findByText(/RESUME RECORDED/)).toBeTruthy();
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual({ command: "RESUME", reason: "kill switch test done" });
  });

  it("offers no RESUME when nothing is locked", async () => {
    mockFetch({ "GET /api/v1/risk/status": { body: risk() } });
    wrap(<RiskPage />);
    expect(await screen.findByText(/No lockout is active/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /record RESUME/i })).toBeNull();
  });

  it("explains a halt, how it clears, and that exits are blocked", async () => {
    const cause = {
      cause: "RECONCILIATION",
      since: NOW,
      session: "2026-12-04",
      actor: "risk",
      detail: "broker holds an order paper does not know",
      clears: "Operator RESUME with a reason, once reconciliation matches",
    };
    mockFetch({ "GET /api/v1/risk/status": { body: risk({ lockout: "HALTED", causes: [cause], exits_allowed: false }) } });
    wrap(<RiskPage />);
    expect(await screen.findByText("HALTED")).toBeTruthy();
    expect(screen.getByText(/once reconciliation matches/)).toBeTruthy();
    expect(screen.getByText(/Exits are blocked too/)).toBeTruthy();
    expect(screen.getByText(/SIMULATED/)).toBeTruthy();
  });
});

describe("ResearchPage", () => {
  it("lists trials with net and gross, labelled backtest", async () => {
    const trial = {
      trial_id: 7,
      recorded_at: NOW,
      evaluation_set: "tf1@1.0.0",
      strategies: ["tf1"],
      segment: "discovery",
      first_date: "2025-01-01",
      last_date: "2025-06-30",
      code_version: "abc1234def",
      cost_version: "1",
      dataset_fingerprint: "fp",
      note: "",
      net_total_return: -0.02,
      gross_total_return: 0.01,
      net_sharpe: -0.4,
      net_max_drawdown: 0.08,
      trades: 7,
      costs_paid: 1234.5,
    };
    mockFetch({
      "GET /api/v1/research/trials": {
        body: { data: { simulated: true, available: true, path: "data/experiments.db", total: 1, items: [trial], holdout_claims: [] }, meta },
      },
    });
    wrap(<ResearchPage />);
    expect(await screen.findByText("−2.00%")).toBeTruthy();
    expect(screen.getByText("+1.00%")).toBeTruthy();
    expect(screen.getByText(/BACKTEST/)).toBeTruthy();
    expect(screen.getByText(/not evidence of future profit/)).toBeTruthy();
  });
});
