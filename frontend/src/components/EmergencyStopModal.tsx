import * as AlertDialog from "@radix-ui/react-alert-dialog";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { OctagonX } from "lucide-react";
import { useState } from "react";
import { api, COMMANDS, type CommandRoute } from "../api/client";
import { describe } from "../lib/errors";
import { Button, Pill } from "./ui/primitives";

interface Tier {
  route: CommandRoute | null;
  title: string;
  effect: string;
}

/**
 * INTERACTION_SPECIFICATION §emergency stop. Tiers 1-3 record an operator
 * command that P2 executes (from M10). Tier 4 (flatten all) does not exist in
 * Release 1 (R8) and is shown disabled so the owner knows it is deliberate.
 */
const TIERS: Tier[] = [
  { route: "lockout", title: "1 · Lock out new entries", effect: "No new positions. Exits and stops keep working." },
  { route: "cancel-pending", title: "2 · Cancel pending entries", effect: "Cancels open entry orders. Never touches exits or filled positions." },
  { route: "mode-paper", title: "3 · Switch to PAPER", effect: "Engine stops sending real orders. Open positions are NOT closed." },
  { route: null, title: "4 · Flatten all positions", effect: "Not available in Release 1 (R8). Close positions in the Groww app." },
];

export function EmergencyStopModal() {
  const [open, setOpen] = useState(false);
  const [tier, setTier] = useState<CommandRoute>("lockout");
  const [reason, setReason] = useState("");
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.command(tier, COMMANDS[tier], reason.trim()),
    onSuccess: () => void qc.invalidateQueries(),
  });
  const reasonOk = reason.trim().length >= 3;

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
        <Button variant="danger" aria-label="Stop trading">
          <OctagonX size={15} aria-hidden /> STOP TRADING
        </Button>
      </AlertDialog.Trigger>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 bg-black/70" />
        <AlertDialog.Content className="fixed top-1/2 left-1/2 w-[520px] max-w-[95vw] -translate-x-1/2 -translate-y-1/2 rounded-md border border-neg/60 bg-elevated p-5 shadow-2xl">
          <AlertDialog.Title className="text-base font-semibold text-neg">Emergency stop</AlertDialog.Title>
          <AlertDialog.Description className="mt-1 text-xs text-fg-2">
            Recorded in the audit log and executed by the trading engine (P2). P2 is not built yet (M10), so today the
            command is recorded and shown as awaiting P2. Nothing here liquidates positions.
          </AlertDialog.Description>

          <fieldset className="mt-4 space-y-2" disabled={m.isSuccess}>
            <legend className="sr-only">Stop level</legend>
            {TIERS.map((t) => (
              <label
                key={t.title}
                className={`flex cursor-pointer items-start gap-3 rounded border p-2.5 ${t.route === null ? "cursor-not-allowed border-line opacity-50" : tier === t.route ? "border-neg bg-neg/10" : "border-line hover:border-line-strong"}`}
              >
                <input
                  type="radio"
                  name="tier"
                  className="mt-1 accent-red-500"
                  disabled={t.route === null}
                  checked={t.route !== null && tier === t.route}
                  onChange={() => t.route && setTier(t.route)}
                />
                <span>
                  <span className="font-medium text-fg">{t.title}</span>
                  {t.route === null ? <Pill tone="neutral">Release 2</Pill> : null}
                  <span className="block text-xs text-fg-2">{t.effect}</span>
                </span>
              </label>
            ))}
          </fieldset>

          <label className="mt-4 block text-xs text-fg-2">
            Reason (required, recorded in the audit log)
            <textarea
              className="mt-1 block h-16 w-full rounded border border-line-strong bg-canvas p-2 text-[13px] text-fg"
              value={reason}
              maxLength={500}
              disabled={m.isSuccess}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>

          {m.isError ? (
            <p className="mt-3 rounded border border-neg/50 bg-neg/10 p-2 text-xs text-neg" role="alert">
              NOT recorded — {describe(m.error)}
            </p>
          ) : null}
          {m.isSuccess ? (
            <p className="mt-3 rounded border border-warn/50 bg-warn/10 p-2 text-xs text-warn" role="status">
              {m.data.data.command} RECORDED (#{m.data.data.stream_seq}). {m.data.data.detail}
            </p>
          ) : null}

          <div className="mt-5 flex justify-end gap-2">
            <AlertDialog.Cancel asChild>
              <Button variant="ghost">{m.isSuccess ? "Close" : "Cancel"}</Button>
            </AlertDialog.Cancel>
            {!m.isSuccess ? (
              <Button variant="danger" disabled={!reasonOk || m.isPending} onClick={() => m.mutate()}>
                {m.isPending ? "Recording…" : `Record ${COMMANDS[tier]}`}
              </Button>
            ) : null}
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
