import { Link } from "react-router-dom";
import type { Dataset } from "../api/client";
import { shortId } from "../lib/format";

export function TraceLink({ traceId, dataset }: { traceId: string | null | undefined; dataset: Dataset }) {
  if (!traceId) return <span className="text-fg-3">—</span>;
  return (
    <Link className="num text-info hover:underline" title={traceId} to={`/traces/${traceId}?dataset=${dataset}`}>
      {shortId(traceId)}
    </Link>
  );
}
