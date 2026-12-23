import type { EventsResponseNS } from "../api/generated/types";

export type StreamItem = EventsResponseNS.StreamItem;

/** Max events kept in the browser (16 GB machine budget; older ones stay in control.db). */
export const MAX_ITEMS = 2000;

/**
 * Merge new stream items into the list: de-duplicates by event_id (a reconnect
 * or a REST page may resend events), keeps stream_seq order, and caps memory.
 */
export function mergeItems(existing: readonly StreamItem[], incoming: readonly StreamItem[], cap = MAX_ITEMS): StreamItem[] {
  if (incoming.length === 0) return existing as StreamItem[];
  const seen = new Set(existing.map((i) => i.event.event_id));
  const fresh = incoming.filter((i) => {
    if (seen.has(i.event.event_id)) return false;
    seen.add(i.event.event_id);
    return true;
  });
  if (fresh.length === 0) return existing as StreamItem[];
  const merged = [...existing, ...fresh].sort((a, b) => a.stream_seq - b.stream_seq);
  return merged.length > cap ? merged.slice(merged.length - cap) : merged;
}

/** Reconnect delay: 1s, 2s, 4s … capped at 15s. Deterministic (no jitter needed for one local client). */
export function backoffMs(attempt: number): number {
  return Math.min(15_000, 1000 * 2 ** Math.max(0, attempt));
}
