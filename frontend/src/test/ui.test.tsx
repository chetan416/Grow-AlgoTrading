import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { resetSession } from "../api/client";
import { EmergencyStopModal } from "../components/EmergencyStopModal";
import { makeQueryClient } from "../lib/queryClient";
import { AgentsPage } from "../pages/AgentsPage";
import { PlaceholderPage } from "../pages/PlaceholderPage";
import { fixtures } from "./fixtures";
import { mockFetch } from "./fetchMock";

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

describe("EmergencyStopModal", () => {
  it("offers tiers 1-3, shows flatten-all disabled, and requires a reason", async () => {
    const calls = mockFetch({ "POST /api/v1/commands/lockout": { status: 202, body: fixtures.command } });
    const user = userEvent.setup();
    wrap(<EmergencyStopModal />);
    await user.click(screen.getByRole("button", { name: /stop trading/i }));
    const dialog = screen.getByRole("alertdialog");
    const radios = within(dialog).getAllByRole("radio");
    expect(radios).toHaveLength(4);
    expect((radios[3] as HTMLInputElement).disabled).toBe(true);
    const record = within(dialog).getByRole("button", { name: /record LOCKOUT_NEW_ENTRIES/i }) as HTMLButtonElement;
    expect(record.disabled).toBe(true);
    await user.type(within(dialog).getByRole("textbox"), "manual test");
    expect(record.disabled).toBe(false);
    await user.click(record);
    expect(await within(dialog).findByText(/RECORDED/)).toBeTruthy();
    expect(calls.filter((c) => c.init?.method === "POST")).toHaveLength(1);
  });

  it("never offers LIVE activation", async () => {
    const user = userEvent.setup();
    mockFetch();
    wrap(<EmergencyStopModal />);
    await user.click(screen.getByRole("button", { name: /stop trading/i }));
    expect(screen.queryByText(/SET_MODE_LIVE|switch to live/i)).toBeNull();
  });
});

describe("AgentsPage", () => {
  it("offers pause only for pausable services", async () => {
    mockFetch();
    wrap(<AgentsPage />);
    expect(await screen.findByText("Market Scanner")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Pause" })).toHaveLength(1);
    expect(screen.getByText(/not pausable/i)).toBeTruthy();
    expect(screen.getAllByText("NONE YET")).toHaveLength(2);
  });

  it("shows UNAVAILABLE, not empty data, when P3 is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("down"))));
    wrap(<AgentsPage />);
    expect(await screen.findByText(/UNAVAILABLE/, undefined, { timeout: 4000 })).toBeTruthy();
  });
});

describe("PlaceholderPage", () => {
  it("shows no numbers for pages without a backend", () => {
    const { container } = wrap(<PlaceholderPage code="G" title="Portfolio" milestone="M10" />);
    const text = (container.textContent ?? "").replace("M10", "");
    expect(text).not.toMatch(/₹|\d/);
  });
});
