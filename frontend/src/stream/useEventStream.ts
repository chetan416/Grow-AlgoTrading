import { useEffect, useRef, useState } from "react";
import { api, getSession, resetSession } from "../api/client";
import { validateStreamEventMessage, validateStreamPingMessage } from "../api/generated/validators";
import type { StreamEventMessage, StreamPingMessage } from "../api/generated/types";
import { backoffMs, mergeItems, type StreamItem } from "./merge";

export type StreamState = "CONNECTING" | "LIVE" | "RECONNECTING" | "OFFLINE";

export interface EventStream {
  items: StreamItem[];
  state: StreamState;
  lastPingAt: string | null;
  error: string | null;
}

/**
 * Live event stream (ws /ws/stream). Loads the latest REST page first, then
 * streams from the last event it holds, so nothing between the two is lost.
 * On disconnect it reconnects from the last event_id it saw (gap replay);
 * duplicates are dropped by mergeItems. Live data only; demo never streams.
 */
export function useEventStream(enabled: boolean): EventStream {
  const [items, setItems] = useState<StreamItem[]>([]);
  const [state, setState] = useState<StreamState>("CONNECTING");
  const [lastPingAt, setLastPingAt] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lastId = useRef<string | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let stopped = false;

    const add = (incoming: StreamItem[]) => {
      const last = incoming[incoming.length - 1];
      if (last) lastId.current = last.event.event_id;
      setItems((prev) => mergeItems(prev, incoming));
    };

    const connect = async () => {
      try {
        if (lastId.current === null) {
          // Initial backfill: newest page of history up to 500 events.
          let after: string | undefined;
          for (;;) {
            const page = await api.events({ dataset: "live", after_event_id: after, limit: 500 });
            add(page.data.items as StreamItem[]);
            if (page.data.items.length < 500 || !page.meta.next_cursor) break;
            after = page.meta.next_cursor;
          }
        }
        const { token } = await getSession();
        if (stopped) return;
        const proto = location.protocol === "https:" ? "wss" : "ws";
        const q = new URLSearchParams({ token });
        if (lastId.current) q.set("after_event_id", lastId.current);
        ws = new WebSocket(`${proto}://${location.host}/ws/stream?${q.toString()}`);
        let opened = false;
        ws.onopen = () => {
          opened = true;
          attempt = 0;
          setState("LIVE");
          setError(null);
        };
        ws.onmessage = (m: MessageEvent<string>) => {
          let msg: unknown;
          try {
            msg = JSON.parse(m.data);
          } catch {
            setError("Stream sent a non-JSON message; ignored");
            return;
          }
          if (validateStreamEventMessage(msg)) {
            const e = msg as StreamEventMessage;
            add([{ stream_seq: e.stream_seq, event: e.event }]);
          } else if (validateStreamPingMessage(msg)) {
            setLastPingAt((msg as StreamPingMessage).at);
          } else {
            setError("Stream message did not match its contract; ignored");
          }
        };
        ws.onclose = () => {
          ws = null;
          if (stopped) return;
          // Refused before opening: most likely P3 restarted with a new session token.
          // Drop the cached one so the next attempt fetches it (no endless 403 loop).
          if (!opened) resetSession();
          schedule();
        };
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
        schedule();
      }
    };

    const schedule = () => {
      setState(attempt >= 3 ? "OFFLINE" : "RECONNECTING");
      timer = setTimeout(() => void connect(), backoffMs(attempt));
      attempt += 1;
    };

    void connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [enabled]);

  return { items, state, lastPingAt, error };
}
