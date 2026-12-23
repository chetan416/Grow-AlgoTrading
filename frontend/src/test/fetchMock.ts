import { vi } from "vitest";
import { fixtures } from "./fixtures";

export interface Call {
  url: string;
  init: RequestInit | undefined;
}

/** Routes fetch() to fixtures. Records calls so tests can inspect headers and bodies. */
export function mockFetch(routes: Record<string, { status?: number; body: unknown }> = {}) {
  const calls: Call[] = [];
  const table: Record<string, { status?: number; body: unknown }> = {
    "GET /api/v1/session": { body: fixtures.session },
    "GET /api/v1/services": { body: fixtures.services },
    ...routes,
  };
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    const key = `${init?.method ?? "GET"} ${url.split("?")[0]}`;
    const hit = table[key];
    if (!hit) return new Response(JSON.stringify({ error: { code: "NOT_FOUND", message: key } }), { status: 404 });
    return new Response(JSON.stringify(hit.body), { status: hit.status ?? 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}
