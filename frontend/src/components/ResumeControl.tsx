import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { describe } from "../lib/errors";
import { Button } from "./ui/primitives";

/**
 * Records an operator RESUME (M10 step 5). The paper morning run decides what
 * it may clear: automatic causes and an unmatched reconciliation are refused,
 * with the reason, on the command's trace. Shown only while a lockout is active.
 */
export function ResumeControl() {
  const [reason, setReason] = useState("");
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.command("resume", "RESUME", reason.trim()),
    onSuccess: () => void qc.invalidateQueries(),
  });
  const ok = reason.trim().length >= 3;
  return (
    <div className="border-t border-line px-4 py-3 text-xs">
      <label className="block text-fg-2">
        Resume: reason (required, recorded in the audit log)
        <input
          className="mt-1 block w-full rounded border border-line-strong bg-canvas p-1.5 text-[13px] text-fg"
          value={reason}
          maxLength={500}
          disabled={m.isSuccess}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <div className="mt-2 flex items-center gap-2">
        {!m.isSuccess ? (
          <Button disabled={!ok || m.isPending} onClick={() => m.mutate()}>
            {m.isPending ? "Recording…" : "Record RESUME"}
          </Button>
        ) : null}
        <span className="text-fg-3">Applied at the next morning run, if the conditions allow.</span>
      </div>
      {m.isError ? (
        <p className="mt-2 text-neg" role="alert">
          NOT recorded — {describe(m.error)}
        </p>
      ) : null}
      {m.isSuccess ? (
        <p className="mt-2 text-warn" role="status">
          RESUME RECORDED (#{m.data.data.stream_seq}). {m.data.data.detail}
        </p>
      ) : null}
    </div>
  );
}
