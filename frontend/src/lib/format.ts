const GIB = 1024 ** 3;
const MIB = 1024 ** 2;

export function bytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  if (n >= GIB) return `${(n / GIB).toFixed(1)} GiB`;
  return `${Math.round(n / MIB)} MiB`;
}

const IST = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const IST_FULL = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

/** HH:MM:SS in IST. Market time is always IST, whatever the laptop's zone. */
export function istTime(iso: string | Date): string {
  return IST.format(typeof iso === "string" ? new Date(iso) : iso);
}

export function istDateTime(iso: string | null | undefined): string {
  return iso ? `${IST_FULL.format(new Date(iso))} IST` : "—";
}

export function ageSeconds(iso: string, now: Date): number {
  return Math.max(0, (now.getTime() - new Date(iso).getTime()) / 1000);
}

export function ageLabel(seconds: number): string {
  if (seconds < 60) return `${Math.floor(seconds)}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  return `${Math.floor(seconds / 3600)}h ago`;
}

export function shortId(id: string | null | undefined): string {
  return id ? `${id.slice(0, 6)}…${id.slice(-4)}` : "—";
}
