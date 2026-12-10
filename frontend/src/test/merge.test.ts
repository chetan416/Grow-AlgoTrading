import { describe, expect, it } from "vitest";
import { backoffMs, mergeItems, type StreamItem } from "../stream/merge";
import { envelope } from "./fixtures";

const item = (n: number) => ({ stream_seq: n, event: envelope(n) }) as unknown as StreamItem;

describe("mergeItems", () => {
  it("drops duplicates replayed after a reconnect", () => {
    const a = mergeItems([], [item(1), item(2)]);
    const b = mergeItems(a, [item(2), item(3)]);
    expect(b.map((i) => i.stream_seq)).toEqual([1, 2, 3]);
  });

  it("keeps stream order even when a page arrives late", () => {
    expect(mergeItems([item(3)], [item(1), item(2)]).map((i) => i.stream_seq)).toEqual([1, 2, 3]);
  });

  it("caps memory, keeping the newest", () => {
    const many = Array.from({ length: 10 }, (_, i) => item(i + 1));
    expect(mergeItems([], many, 4).map((i) => i.stream_seq)).toEqual([7, 8, 9, 10]);
  });

  it("returns the same array when nothing is new (no re-render)", () => {
    const a = mergeItems([], [item(1)]);
    expect(mergeItems(a, [item(1)])).toBe(a);
  });

  it("backs off 1s, 2s, 4s … capped at 15s", () => {
    expect([0, 1, 2, 3, 4, 10].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 15000, 15000]);
  });
});
