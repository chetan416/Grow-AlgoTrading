import { ageLabel, ageSeconds } from "../lib/format";
import { useNow } from "../lib/useNow";
import { Pill } from "./ui/primitives";

/** Age of a timestamp; turns amber past `staleAfterS`. Null means never seen. */
export function FreshnessBadge({ at, staleAfterS = 30, never = "NO DATA" }: { at: string | null | undefined; staleAfterS?: number; never?: string }) {
  const now = useNow(1000);
  if (!at) return <Pill tone="neutral">{never}</Pill>;
  const age = ageSeconds(at, now);
  return age > staleAfterS ? <Pill tone="warn">STALE · {ageLabel(age)}</Pill> : <span className="num text-xs text-fg-2">{ageLabel(age)}</span>;
}
