import { clsx } from "clsx";
import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

export function Card({ className, ...p }: HTMLAttributes<HTMLDivElement>) {
  return <div className={clsx("rounded-md border border-line bg-surface", className)} {...p} />;
}

export function CardHeader({ title, right, sub }: { title: string; right?: ReactNode; sub?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5">
      <div>
        <h2 className="text-[13px] font-semibold text-fg">{title}</h2>
        {sub ? <div className="text-xs text-fg-3">{sub}</div> : null}
      </div>
      {right}
    </div>
  );
}

type Variant = "default" | "danger" | "ghost" | "warn";

export function Button({ variant = "default", className, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type="button"
      className={clsx(
        "inline-flex h-8 items-center gap-1.5 rounded px-3 text-[13px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        variant === "default" && "border border-line-strong bg-elevated text-fg hover:bg-line-strong",
        variant === "danger" && "bg-neg text-white hover:bg-red-600",
        variant === "warn" && "border border-warn/60 bg-warn/10 text-warn hover:bg-warn/20",
        variant === "ghost" && "text-fg-2 hover:bg-elevated hover:text-fg",
        className,
      )}
      {...p}
    />
  );
}

export type Tone = "pos" | "neg" | "warn" | "info" | "neutral" | "ai";

const TONE: Record<Tone, string> = {
  pos: "border-pos/50 bg-pos/10 text-pos",
  neg: "border-neg/60 bg-neg/10 text-neg",
  warn: "border-warn/60 bg-warn/10 text-warn",
  info: "border-info/60 bg-info/10 text-info",
  neutral: "border-neutral/60 bg-neutral/10 text-fg-2",
  ai: "border-ai/60 bg-ai/10 text-ai",
};

/** Status pill: always text + colour, never colour alone (WCAG 1.4.1). */
export function Pill({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={clsx("inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-px text-[11px] font-semibold uppercase tracking-wide", TONE[tone])}>
      {children}
    </span>
  );
}

export function KV({ k, v }: { k: ReactNode; v: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1">
      <span className="text-fg-2">{k}</span>
      <span className="num text-right text-fg">{v}</span>
    </div>
  );
}
