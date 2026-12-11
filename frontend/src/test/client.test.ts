import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, resetSession, TOKEN_HEADER } from "../api/client";
import { fixtures } from "./fixtures";
import { mockFetch } from "./fetchMock";

afterEach(() => {
  vi.unstubAllGlobals();
  resetSession();
});

describe("api client", () => {
  it("validates responses against the contract", async () => {
    mockFetch({ "GET /api/v1/services": { body: { data: [], meta: { generated_at: "x" } } } });
    await expect(api.services()).rejects.toMatchObject({ code: "CONTRACT_MISMATCH" });
  });

  it("sends the session token on commands, and only on POST", async () => {
    const calls = mockFetch({ "POST /api/v1/commands/lockout": { status: 202, body: fixtures.command } });
    await api.services();
    const res = await api.command("lockout", "LOCKOUT_NEW_ENTRIES", "testing the stop");
    expect(res.data.status).toBe("RECORDED");
    const get = calls.find((c) => c.url.endsWith("/services"));
    const post = calls.find((c) => c.init?.method === "POST");
    expect(new Headers(get?.init?.headers).get(TOKEN_HEADER)).toBeNull();
    expect(new Headers(post?.init?.headers).get(TOKEN_HEADER)).toBe(fixtures.session.token);
    expect(JSON.parse(String(post?.init?.body))).toEqual({ command: "LOCKOUT_NEW_ENTRIES", reason: "testing the stop" });
  });

  it("renews the session after P3 restarts, without resending the command", async () => {
    const calls = mockFetch({
      "POST /api/v1/commands/lockout": {
        status: 403,
        body: { error: { code: "SESSION_TOKEN_REQUIRED", message: "missing or wrong token", trace_id: null } },
      },
    });
    await expect(api.command("lockout", "LOCKOUT_NEW_ENTRIES", "testing the stop")).rejects.toMatchObject({
      code: "SESSION_TOKEN_REQUIRED",
      message: expect.stringContaining("NOT recorded"),
    });
    expect(calls.filter((c) => c.init?.method === "POST")).toHaveLength(1); // no automatic resend
    await expect(api.command("lockout", "LOCKOUT_NEW_ENTRIES", "testing the stop")).rejects.toBeInstanceOf(ApiError);
    expect(calls.filter((c) => c.url.endsWith("/session"))).toHaveLength(2); // token fetched again
  });

  it("maps the error envelope to ApiError", async () => {
    mockFetch({ "POST /api/v1/services/risk-manager/pause": { status: 403, body: { error: { code: "SERVICE_NOT_PAUSABLE", message: "no", trace_id: null } } } });
    const err = await api.serviceCommand("risk-manager", "pause", "because").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 403, code: "SERVICE_NOT_PAUSABLE" });
  });

  it("reports an unreachable P3 as not recorded", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    await expect(api.services()).rejects.toMatchObject({ code: "P3_UNREACHABLE" });
  });
});
