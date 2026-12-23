import { useSettings, useSystemStatus } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { ModeBadge, TriState } from "../components/status";
import { Card, CardHeader, KV, Pill } from "../components/ui/primitives";

export function SettingsPage() {
  const q = useSettings();
  const status = useSystemStatus();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">K · Settings</h1>
      <p className="text-xs text-fg-2">
        Read-only. Configuration lives in environment variables and the macOS Keychain on this Mac; the UI never
        receives secret values, only whether each is configured (R7).
      </p>
      <DataStateBoundary query={q} label="Settings">
        {({ data: s }) => (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <Card>
              <CardHeader title="Runtime configuration" right={<Pill tone="neutral">Read-only</Pill>} />
              <div className="px-4 py-2">
                <KV k="Trading mode" v={<ModeBadge mode={s.mode} />} />
                <KV k="Data directory" v={s.data_dir} />
                <KV k="Compliance record" v={s.compliance_record_path} />
                <KV k="Groww data enabled" v={s.groww_data_enabled ? "yes" : "no"} />
                <KV k="Groww auth method" v={s.groww_auth_method} />
                <KV k="DuckDB memory limit" v={`${s.duckdb_memory_limit_gb} GB`} />
                <KV k="Min free disk" v={`${s.min_free_disk_gb} GB`} />
                <KV k="Max swap used" v={`${s.max_swap_used_gb} GB`} />
              </div>
            </Card>
            <Card>
              <CardHeader title="Credentials" sub="Status only. Values never leave the trading engine." />
              <ul>
                {s.credentials.map((c) => (
                  <li key={c.name} className="flex items-center gap-3 border-b border-line px-4 py-2 last:border-0">
                    <TriState ok={c.configured} yes="CONFIGURED" no="MISSING" />
                    <span className="num">{c.name}</span>
                    <span className="ml-auto text-xs text-fg-3">{c.detail}</span>
                  </li>
                ))}
              </ul>
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="LIVE readiness" sub="LIVE is activated only on the host, never from this UI (ADR-0003)" />
              {status.data ? (
                <ul>
                  {status.data.data.live_readiness.map((c) => (
                    <li key={c.name} className="flex items-center gap-3 border-b border-line px-4 py-2 last:border-0">
                      <TriState ok={c.ok} yes="READY" no="NOT READY" />
                      <span className="w-56 shrink-0 font-medium">{c.name}</span>
                      <span className="text-xs text-fg-2">{c.detail}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="p-4 text-xs text-fg-3">Loading…</p>
              )}
            </Card>
          </div>
        )}
      </DataStateBoundary>
    </div>
  );
}
