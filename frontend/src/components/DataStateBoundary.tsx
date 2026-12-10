import { AlertTriangle, Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { describe } from "../lib/errors";
import { Button } from "./ui/primitives";

interface Props<T> {
  query: { data: T | undefined; error: unknown; isPending: boolean; refetch: () => unknown };
  children: (data: T) => ReactNode;
  label: string;
}

/**
 * Every data panel goes through here, so loading / unreachable / contract
 * mismatch are always explicit. Stale data is never silently shown as fresh:
 * on a refetch error the last data stays visible under a STALE warning.
 */
export function DataStateBoundary<T>({ query, children, label }: Props<T>) {
  const { data, error, isPending } = query;
  if (isPending)
    return (
      <div className="flex items-center gap-2 p-4 text-fg-2" role="status">
        <Loader2 size={14} className="animate-spin" aria-hidden /> Loading {label}…
      </div>
    );
  if (data === undefined)
    return (
      <div className="m-3 flex items-start gap-2 rounded border border-neg/50 bg-neg/10 p-3 text-neg" role="alert">
        <AlertTriangle size={16} aria-hidden className="mt-0.5 shrink-0" />
        <div className="flex-1">
          <div className="font-semibold">{label}: UNAVAILABLE</div>
          <div className="text-xs text-fg-2">{describe(error)}</div>
        </div>
        <Button onClick={() => void query.refetch()}>Retry</Button>
      </div>
    );
  return (
    <>
      {error ? (
        <div className="m-3 rounded border border-warn/50 bg-warn/10 px-3 py-1.5 text-xs text-warn" role="alert">
          STALE — last refresh failed: {describe(error)}
        </div>
      ) : null}
      {children(data)}
    </>
  );
}
