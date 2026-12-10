import type { EventEnvelope } from "../api/types";
import type { Dataset } from "../api/client";
import { istDateTime } from "../lib/format";
import { OutcomePill } from "./EventTable";
import { TraceLink } from "./TraceLink";
import { KV } from "./ui/primitives";

export function EventDetail({ e, dataset }: { e: EventEnvelope; dataset: Dataset }) {
  const refs = Object.entries(e.refs ?? {}).filter(([, v]) => v !== null && v !== undefined);
  return (
    <div className="space-y-3 p-4 text-[13px]">
      <div>
        <div className="num text-xs text-fg-3">{e.event_id}</div>
        <div className="mt-1 font-semibold">{e.type}</div>
        <div className="mt-1 text-fg-2">{e.summary}</div>
      </div>
      <div>
        <KV k="Occurred" v={istDateTime(e.occurred_at)} />
        <KV k="Source · seq" v={`${e.source} · ${e.sequence}`} />
        <KV k="Category" v={e.category} />
        <KV k="Mode" v={e.mode} />
        <KV k="Outcome" v={<OutcomePill outcome={e.outcome} />} />
        <KV k="Trace" v={<TraceLink traceId={e.trace_id} dataset={dataset} />} />
        <KV k="Duration" v={e.duration_ms !== null && e.duration_ms !== undefined ? `${e.duration_ms} ms` : "—"} />
      </div>
      {refs.length ? (
        <div>
          <h3 className="mb-1 text-xs font-semibold text-fg-2">References</h3>
          {refs.map(([k, v]) => (
            <KV key={k} k={k} v={String(v)} />
          ))}
        </div>
      ) : null}
      {e.error ? (
        <div className="rounded border border-neg/50 bg-neg/10 p-2 text-xs">
          <div className="font-semibold text-neg">
            {e.error.category}
            {e.error.code ? ` · ${e.error.code}` : ""}
          </div>
          <div className="text-fg-2">{e.error.message}</div>
          <div className="text-fg-3">retryable read: {e.error.retryable ? "yes" : "no"}</div>
        </div>
      ) : null}
      <div>
        <h3 className="mb-1 text-xs font-semibold text-fg-2">Payload</h3>
        <pre className="num max-h-80 overflow-auto rounded bg-canvas p-2 text-[11.5px] text-fg-2">{JSON.stringify(e.payload ?? {}, null, 2)}</pre>
      </div>
    </div>
  );
}
