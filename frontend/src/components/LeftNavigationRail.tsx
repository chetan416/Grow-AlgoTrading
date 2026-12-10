import { clsx } from "clsx";
import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { PAGES } from "../lib/pages";


export function LeftNavigationRail() {
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.key === "[" && !(t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable))) setCollapsed((c) => !c);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <nav aria-label="Main" className={clsx("shrink-0 border-r border-line bg-surface py-2", collapsed ? "w-12" : "w-52")}>
      <ul>
        {PAGES.map((p) => (
          <li key={p.key}>
            <NavLink
              to={p.path}
              end={p.path === "/"}
              title={`${p.key} · ${p.label}`}
              className={({ isActive }) =>
                clsx(
                  "mx-1.5 flex h-8 items-center gap-2.5 rounded px-2 text-[13px]",
                  isActive ? "bg-info/15 text-fg" : "text-fg-2 hover:bg-elevated hover:text-fg",
                )
              }
            >
              <p.icon size={15} aria-hidden className="shrink-0" />
              {collapsed ? <span className="sr-only">{p.label}</span> : (
                <>
                  <span className="flex-1 truncate">{p.label}</span>
                  {p.available ? <span className="text-[10px] text-fg-3">{p.available}</span> : null}
                </>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
      {!collapsed ? <p className="mt-3 px-3 text-[11px] text-fg-3">Press [ to collapse</p> : null}
    </nav>
  );
}
