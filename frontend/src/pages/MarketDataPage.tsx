import { Copy } from "lucide-react";
import { useMarketData } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { TraceLink } from "../components/TraceLink";
import { Button, Card, CardHeader, KV, Pill } from "../components/ui/primitives";
import { istDateTime } from "../lib/format";

/** D5: daily market data from the owner's manual NSE downloads (P1). */
export function MarketDataPage() {
  const q = useMarketData();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">L · Market Data</h1>
      <DataStateBoundary query={q} label="Market data status">
        {({ data: d }) => (
          <>
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
              <Card>
                <CardHeader
                  title="Freshness"
                  right={
                    d.latest_trade_date === null ? (
                      <Pill tone="neutral">No data yet</Pill>
                    ) : d.stale ? (
                      <Pill tone="warn">STALE</Pill>
                    ) : (
                      <Pill tone="pos">CURRENT</Pill>
                    )
                  }
                />
                <div className="px-4 py-2">
                  <KV k="Latest trade date" v={d.latest_trade_date ?? "—"} />
                  <KV k="Expected by now" v={d.expected_trade_date} />
                  <KV k="Trading days stored" v={d.accepted_days} />
                  <KV k="Bars stored" v={d.bar_count.toLocaleString("en-IN")} />
                </div>
              </Card>
              <Card className="lg:col-span-2">
                <CardHeader title="Add a day's data" sub="NSE's terms forbid automated downloads, so this step is manual" />
                <ol className="list-decimal space-y-1 px-8 py-3 text-[13px] text-fg-2">
                  <li>
                    On NSE's website, open <span className="text-fg">All Reports → Equities</span> and download the{" "}
                    <span className="text-fg">CM bhavcopy (UDiFF)</span> for the trading day, after about 19:00 IST.
                  </li>
                  <li>
                    Move the downloaded <span className="num text-fg">BhavCopy_NSE_CM_…csv.zip</span> into the inbox folder:
                    <div className="mt-1 flex items-center gap-2">
                      <code className="num rounded bg-canvas px-2 py-1 text-fg">{d.inbox_path}</code>
                      <Button variant="ghost" aria-label="Copy inbox path" onClick={() => void navigator.clipboard?.writeText(d.inbox_path)}>
                        <Copy size={13} aria-hidden />
                      </Button>
                    </div>
                  </li>
                  <li>P1 picks it up within seconds, validates it, and the result appears below and in Traces & Events.</li>
                </ol>
              </Card>
            </div>

            {d.missing_days.length > 0 ? (
              <Card>
                <CardHeader title="Missing trading days" sub={d.calendar_note} right={<Pill tone="warn">{d.missing_days.length}</Pill>} />
                <p className="num px-4 py-3 text-[12.5px] text-fg-2">{d.missing_days.join(" · ")}</p>
              </Card>
            ) : null}

            <Card>
              <CardHeader title="Ingested files" sub={d.source} />
              {d.recent_files.length === 0 ? (
                <p className="px-4 py-3 text-xs text-fg-2">
                  {d.available ? "No files yet. Drop a bhavcopy into the inbox." : "P1 has not run yet. Start it with make run."}
                </p>
              ) : (
                <table className="w-full text-left">
                  <thead className="text-xs text-fg-2">
                    <tr className="border-b border-line">
                      <th className="px-4 py-2 font-medium">Trade date</th>
                      <th className="px-4 py-2 font-medium">Status</th>
                      <th className="px-4 py-2 text-right font-medium">Accepted</th>
                      <th className="px-4 py-2 text-right font-medium">Rejected</th>
                      <th className="px-4 py-2 text-right font-medium">Flagged</th>
                      <th className="px-4 py-2 font-medium">Received</th>
                      <th className="px-4 py-2 font-medium">Trace</th>
                      <th className="px-4 py-2 font-medium">Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.recent_files.map((f) => (
                      <tr key={f.trace_id} className="border-b border-line last:border-0" title={f.file_name}>
                        <td className="num px-4 py-2">{f.trade_date ?? "—"}</td>
                        <td className="px-4 py-2">
                          <Pill tone={f.status === "ACCEPTED" ? "pos" : "neg"}>{f.status}</Pill>
                        </td>
                        <td className="num px-4 py-2 text-right">{f.accepted}</td>
                        <td className="num px-4 py-2 text-right">{f.rejected}</td>
                        <td className="num px-4 py-2 text-right">{f.flagged}</td>
                        <td className="px-4 py-2 text-xs text-fg-2">{istDateTime(f.received_at)}</td>
                        <td className="px-4 py-2">
                          <TraceLink traceId={f.trace_id} dataset="live" />
                        </td>
                        <td className="max-w-80 truncate px-4 py-2 text-xs text-fg-2">{f.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </>
        )}
      </DataStateBoundary>
    </div>
  );
}
