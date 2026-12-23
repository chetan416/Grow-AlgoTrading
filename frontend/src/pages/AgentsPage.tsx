import * as AlertDialog from "@radix-ui/react-alert-dialog";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useServices } from "../api/hooks";
import type { ServiceView } from "../api/types";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { describe } from "../lib/errors";
import { FreshnessBadge } from "../components/FreshnessBadge";
import { AgentStatusBadge, KindBadge } from "../components/status";
import { Button, Card, Pill } from "../components/ui/primitives";

export function AgentsPage() {
  const q = useServices();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">B · Agents</h1>
      <p className="text-xs text-fg-2">
        Services from the registry (shared/contracts/service_registry.json). Status comes from heartbeats, which P1/P2
        send from M4. Pausing stops a service from starting new work; it never closes positions (R9).
      </p>
      <DataStateBoundary query={q} label="Services">
        {({ data }) => (
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            {data.map((s) => (
              <ServiceCard key={s.descriptor.service_id} s={s} />
            ))}
          </div>
        )}
      </DataStateBoundary>
    </div>
  );
}

function ServiceCard({ s }: { s: ServiceView }) {
  const d = s.descriptor;
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-semibold">{d.name}</h2>
            <KindBadge kind={d.kind} />
          </div>
          <div className="num text-xs text-fg-3">
            {d.service_id} · {d.process}
          </div>
        </div>
        <AgentStatusBadge status={s.status} />
      </div>
      <p className="mt-2 text-xs text-fg-2">{d.responsibility}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
        <span className="text-fg-3">Heartbeat</span>
        <FreshnessBadge at={s.last_heartbeat} never="NONE YET" />
        <span className="text-fg-3">· {s.status_detail}</span>
        {s.pending_commands.map((c) => (
          <Pill key={c} tone="warn">
            {c} pending
          </Pill>
        ))}
      </div>
      <div className="mt-3">
        {d.pausable ? (
          <PauseControl serviceId={d.service_id} name={d.name} paused={s.status === "PAUSED"} />
        ) : (
          <span className="text-xs text-fg-3" title="Safety-critical: cannot be paused from the UI (R9)">
            Not pausable (safety-critical)
          </span>
        )}
      </div>
    </Card>
  );
}

function PauseControl({ serviceId, name, paused }: { serviceId: string; name: string; paused: boolean }) {
  const action = paused ? "resume" : "pause";
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.serviceCommand(serviceId, action, reason.trim()),
    onSuccess: () => void qc.invalidateQueries(),
  });
  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          m.reset();
          setReason("");
        }
      }}
    >
      <AlertDialog.Trigger asChild>
        <Button variant="warn">{paused ? "Resume" : "Pause"}</Button>
      </AlertDialog.Trigger>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 bg-black/70" />
        <AlertDialog.Content className="fixed top-1/2 left-1/2 w-[440px] max-w-[95vw] -translate-x-1/2 -translate-y-1/2 rounded-md border border-line-strong bg-elevated p-5">
          <AlertDialog.Title className="font-semibold">
            {paused ? "Resume" : "Pause"} {name}?
          </AlertDialog.Title>
          <AlertDialog.Description className="mt-1 text-xs text-fg-2">
            Recorded for the trading engine to apply. Open positions and exits are not affected.
          </AlertDialog.Description>
          <label className="mt-3 block text-xs text-fg-2">
            Reason
            <input
              className="mt-1 block h-8 w-full rounded border border-line-strong bg-canvas px-2 text-[13px] text-fg"
              value={reason}
              maxLength={500}
              disabled={m.isSuccess}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          {m.isError ? (
            <p role="alert" className="mt-3 text-xs text-neg">
              NOT recorded — {describe(m.error)}
            </p>
          ) : null}
          {m.isSuccess ? (
            <p role="status" className="mt-3 text-xs text-warn">
              {m.data.data.command} RECORDED. {m.data.data.detail}
            </p>
          ) : null}
          <div className="mt-4 flex justify-end gap-2">
            <AlertDialog.Cancel asChild>
              <Button variant="ghost">{m.isSuccess ? "Close" : "Cancel"}</Button>
            </AlertDialog.Cancel>
            {!m.isSuccess ? (
              <Button variant="warn" disabled={reason.trim().length < 3 || m.isPending} onClick={() => m.mutate()}>
                {paused ? "Record resume" : "Record pause"}
              </Button>
            ) : null}
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
