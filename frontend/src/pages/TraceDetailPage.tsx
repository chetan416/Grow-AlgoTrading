import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, type Dataset } from "../api/client";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { DemoBanner } from "../components/DemoBanner";
import { EventDetail } from "../components/EventDetail";
import { OutcomePill } from "../components/EventTable";
import { Card } from "../components/ui/primitives";
import { istTime } from "../lib/format";
import { useState } from "react";

/** One trace as a causal chain: each event, in order, from data to decision. */
export function TraceDetailPage() {
  const { traceId = "" } = useParams();
  const [params] = useSearchParams();
  const dataset: Dataset = params.get("dataset") === "demo" ? "demo" : "live";
  const q = useQuery({ queryKey: ["trace", traceId, dataset], queryFn: () => api.trace(traceId, dataset) });
  const [open, setOpen] = useState<string | null>(null);

  return (
    <div>
      {q.data?.meta.is_mock ? <DemoBanner /> : null}
      <div className="p-4">
        <Link to={`/traces${dataset === "demo" ? "?dataset=demo" : ""}`} className="text-xs text-info hover:underline">
          ← Traces & Events
        </Link>
        <h1 className="mt-1 text-lg font-semibold">Trace</h1>
        <div className="num text-xs text-fg-3">{traceId}</div>
        <DataStateBoundary query={q} label="Trace">
          {({ data }) => (
            <ol className="mt-4 space-y-2 border-l border-line-strong pl-5">
              {data.events.map((e, i) => (
                <li key={e.event_id} className="relative">
                  <span
                    aria-hidden
                    className={`absolute top-3 -left-[25px] size-2.5 rounded-full ${e.outcome === "REJECTED" ? "bg-warn" : e.outcome === "ERROR" ? "bg-neg" : "bg-info"}`}
                  />
                  <Card>
                    <button type="button" className="flex w-full items-center gap-3 px-3 py-2 text-left" aria-expanded={open === e.event_id} onClick={() => setOpen(open === e.event_id ? null : e.event_id)}>
                      <span className="num w-6 text-fg-3">{i + 1}</span>
                      <span className="num w-20 text-fg-2">{istTime(e.occurred_at)}</span>
                      <span className="w-40 truncate text-fg-2">{e.source}</span>
                      <span className="num w-48 text-[12px]">{e.type}</span>
                      <OutcomePill outcome={e.outcome} />
                      <span className="flex-1 truncate text-fg-2">{e.summary}</span>
                    </button>
                    {open === e.event_id ? (
                      <div className="border-t border-line">
                        <EventDetail e={e} dataset={dataset} />
                      </div>
                    ) : null}
                  </Card>
                </li>
              ))}
            </ol>
          )}
        </DataStateBoundary>
      </div>
    </div>
  );
}
