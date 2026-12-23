import { useHealth } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { PressureBadge, TriState } from "../components/status";
import { Card, CardHeader, KV, Pill } from "../components/ui/primitives";
import { bytes, istDateTime } from "../lib/format";

export function HealthPage() {
  const q = useHealth();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">I · System Health</h1>
      <DataStateBoundary query={q} label="Health metrics">
        {({ data: d, meta }) => {
          const swapFrac = d.memory.swap_used_bytes !== null && d.memory.swap_total_bytes ? d.memory.swap_used_bytes / d.memory.swap_total_bytes : null;
          return (
            <>
              <p className="text-xs text-fg-3">Measured on this Mac · {istDateTime(meta.generated_at)} · refreshes every 5 s</p>
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                <Card>
                  <CardHeader title="Memory" right={<PressureBadge p={d.memory.pressure} />} />
                  <div className="px-4 py-2">
                    <KV k="Unified memory" v={bytes(d.memory.total_bytes)} />
                    <KV k="Swap used" v={`${bytes(d.memory.swap_used_bytes)} / ${bytes(d.memory.swap_total_bytes)}`} />
                    {swapFrac !== null && swapFrac > 0.8 ? (
                      <p className="mt-1 text-xs text-warn">Swap is over 80% full. Close heavy apps before trading hours.</p>
                    ) : null}
                  </div>
                </Card>
                <Card>
                  <CardHeader title="Disk" right={<TriState ok={d.disk.free_bytes >= d.disk.min_free_bytes} yes="OK" no="LOW" />} />
                  <div className="px-4 py-2">
                    <KV k="Free" v={bytes(d.disk.free_bytes)} />
                    <KV k="Total" v={bytes(d.disk.total_bytes)} />
                    <KV k="Minimum required" v={bytes(d.disk.min_free_bytes)} />
                  </div>
                </Card>
                <Card>
                  <CardHeader title="Host" />
                  <div className="px-4 py-2">
                    <KV k="Architecture" v={d.host.machine} />
                    <KV k="Python" v={d.host.python_version} />
                    <KV k="CPU cores" v={d.host.cpu_count ?? "—"} />
                    <KV k="Load (1/5/15 m)" v={d.host.load_avg ? d.host.load_avg.map((x) => Number(x).toFixed(2)).join(" / ") : "—"} />
                  </div>
                </Card>
              </div>
              <Card>
                <CardHeader title="Processes" sub="RSS budgets from MAC_INFRASTRUCTURE.md" />
                <table className="w-full text-left">
                  <thead className="text-xs text-fg-2">
                    <tr className="border-b border-line">
                      <th className="px-4 py-2 font-medium">Process</th>
                      <th className="px-4 py-2 font-medium">State</th>
                      <th className="px-4 py-2 text-right font-medium">RSS / budget</th>
                      <th className="px-4 py-2 font-medium">Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.processes.map((p) => (
                      <tr key={p.process} className="border-b border-line last:border-0">
                        <td className="px-4 py-2 font-medium">{p.process}</td>
                        <td className="px-4 py-2">
                          <TriState ok={p.running} yes="RUNNING" no="STOPPED" unknown="NOT REPORTING" />
                        </td>
                        <td className="num px-4 py-2 text-right">
                          {bytes(p.rss_bytes)} / {bytes(p.rss_budget_bytes)}
                          {p.rss_bytes !== null && p.rss_bytes > p.rss_budget_bytes ? <Pill tone="warn">OVER</Pill> : null}
                        </td>
                        <td className="px-4 py-2 text-xs text-fg-2">{p.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
              <Card>
                <CardHeader title="Preflight checks" right={<TriState ok={d.preflight_ok} yes="ALL PASS" no="FAILING" />} />
                <ul>
                  {d.preflight.map((c) => (
                    <li key={c.name} className="flex items-center gap-3 border-b border-line px-4 py-2 last:border-0">
                      <TriState ok={c.ok} yes="PASS" no="FAIL" />
                      <span className="w-48 shrink-0 font-medium">{c.name}</span>
                      <span className="text-xs text-fg-2">{c.detail}</span>
                    </li>
                  ))}
                </ul>
              </Card>
            </>
          );
        }}
      </DataStateBoundary>
    </div>
  );
}
