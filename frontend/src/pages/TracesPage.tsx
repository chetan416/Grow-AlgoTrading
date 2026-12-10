import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type Dataset } from "../api/client";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { DemoBanner } from "../components/DemoBanner";
import { EventDetail } from "../components/EventDetail";
import { EventTable } from "../components/EventTable";
import { Card, Pill, type Tone } from "../components/ui/primitives";
import type { StreamItem } from "../stream/merge";
import { useEventStream, type StreamState } from "../stream/useEventStream";

const STREAM_TONE: Record<StreamState, Tone> = { LIVE: "pos", CONNECTING: "neutral", RECONNECTING: "warn", OFFLINE: "neg" };

export function TracesPage() {
  const [params, setParams] = useSearchParams();
  const dataset: Dataset = params.get("dataset") === "demo" ? "demo" : "live";
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [outcome, setOutcome] = useState("");

  const stream = useEventStream(dataset === "live");
  const demo = useQuery({ queryKey: ["events", "demo"], queryFn: () => api.events({ dataset: "demo", limit: 500 }), enabled: dataset === "demo" });

  const all: StreamItem[] = useMemo(
    () => (dataset === "live" ? stream.items : ((demo.data?.data.items ?? []) as StreamItem[])),
    [dataset, stream.items, demo.data],
  );
  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return all
      .filter((i) => !outcome || i.event.outcome === outcome)
      .filter((i) => !f || `${i.event.type} ${i.event.source} ${i.event.summary} ${i.event.trace_id ?? ""}`.toLowerCase().includes(f))
      .slice()
      .reverse(); // newest first
  }, [all, filter, outcome]);
  const sel = all.find((i) => i.event.event_id === selected)?.event;

  const setDataset = (d: Dataset) => {
    setSelected(null);
    setParams(d === "demo" ? { dataset: "demo" } : {});
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {dataset === "demo" && demo.data?.meta.is_mock ? <DemoBanner /> : null}
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2.5">
        <h1 className="mr-2 text-lg font-semibold">C · Traces & Events</h1>
        <div role="radiogroup" aria-label="Dataset" className="flex overflow-hidden rounded border border-line-strong">
          {(["live", "demo"] as const).map((d) => (
            <button
              key={d}
              type="button"
              role="radio"
              aria-checked={dataset === d}
              onClick={() => setDataset(d)}
              className={`px-3 py-1 text-xs font-medium ${dataset === d ? (d === "demo" ? "bg-ai/20 text-ai" : "bg-info/20 text-fg") : "text-fg-2 hover:bg-elevated"}`}
            >
              {d === "live" ? "Live (control.db)" : "Demo dataset"}
            </button>
          ))}
        </div>
        {dataset === "live" ? (
          <Pill tone={STREAM_TONE[stream.state]} title={stream.error ?? undefined}>
            Stream {stream.state}
          </Pill>
        ) : null}
        <input
          aria-label="Filter events"
          placeholder="Filter type, source, summary, trace…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="h-8 w-72 rounded border border-line-strong bg-canvas px-2 text-[13px]"
        />
        <select aria-label="Outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)} className="h-8 rounded border border-line-strong bg-canvas px-2 text-[13px]">
          <option value="">All outcomes</option>
          {["OK", "INFO", "REJECTED", "ERROR"].map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
        <span className="num ml-auto text-xs text-fg-3">
          {shown.length} / {all.length} events
        </span>
      </div>
      <div className="flex min-h-0 flex-1">
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          {dataset === "demo" ? (
            <DataStateBoundary query={demo} label="Demo events">
              {() => <EventTable items={shown} dataset={dataset} selected={selected} onSelect={setSelected} />}
            </DataStateBoundary>
          ) : shown.length === 0 ? (
            <p className="p-4 text-xs text-fg-2">
              {stream.state === "LIVE" || stream.state === "CONNECTING"
                ? "No events yet. Events appear here as the Control Center and, from M4, the engine record them."
                : `Stream ${stream.state}: ${stream.error ?? "reconnecting"}`}
            </p>
          ) : (
            <EventTable items={shown} dataset={dataset} selected={selected} onSelect={setSelected} />
          )}
        </div>
        {sel ? (
          <Card className="m-2 w-[380px] shrink-0 overflow-auto">
            <EventDetail e={sel} dataset={dataset} />
          </Card>
        ) : null}
      </div>
    </div>
  );
}
