// Static checks over the UI source for the owner's non-negotiable guardrails.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return f === "test" || f === "generated" ? [] : files(p);
    return /\.(ts|tsx)$/.test(f) ? [p] : [];
  });
}

const app = files(SRC).map((p) => ({ p, s: readFileSync(p, "utf8") }));

describe("UI guardrails", () => {
  it("never uses Math.random (zero fake financial data)", () => {
    expect(app.filter((f) => f.s.includes("Math.random")).map((f) => f.p)).toEqual([]);
  });

  it("has no LIVE activation, flatten-all or order placement call", () => {
    const bad = /SET_MODE_LIVE|mode-live|FLATTEN_ALL["']?\s*[,)]/;
    expect(app.filter((f) => bad.test(f.s)).map((f) => f.p)).toEqual([]);
    // api/client.ts is the only module that calls P3; it must have no order endpoint.
    const client = app.find((f) => f.p.endsWith(join("api", "client.ts")));
    expect(client?.s).toBeDefined();
    expect(client?.s).not.toMatch(/["'`]\/orders|place_?order|modify_?order/i);
  });

  it("never stores the session token in browser storage", () => {
    expect(app.filter((f) => /localStorage|sessionStorage|document\.cookie/.test(f.s)).map((f) => f.p)).toEqual([]);
  });

  it("talks only to same-origin P3 (no external URLs)", () => {
    expect(app.filter((f) => /https?:\/\/(?!127\.0\.0\.1|localhost)/.test(f.s)).map((f) => f.p)).toEqual([]);
  });
});
