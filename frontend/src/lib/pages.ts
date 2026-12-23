import {
  Activity,
  BarChart3,
  Bot,
  BriefcaseBusiness,
  Database,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  ListOrdered,
  Settings,
  ShieldAlert,
  Signal,
} from "lucide-react";

/** INFORMATION_ARCHITECTURE.md pages A-K. `available` names the milestone that brings real data. */
export const PAGES = [
  { key: "A", path: "/", label: "Overview", icon: LayoutDashboard, available: "M11" },
  { key: "B", path: "/agents", label: "Agents", icon: Bot, available: null },
  { key: "C", path: "/traces", label: "Traces & Events", icon: GitBranch, available: null },
  { key: "D", path: "/signals", label: "Signals", icon: Signal, available: "M11" },
  { key: "E", path: "/risk", label: "Risk", icon: ShieldAlert, available: null },
  { key: "F", path: "/orders", label: "Orders", icon: ListOrdered, available: null },
  { key: "G", path: "/portfolio", label: "Portfolio", icon: BriefcaseBusiness, available: null },
  { key: "H", path: "/performance", label: "Performance", icon: BarChart3, available: "M11" },
  { key: "L", path: "/data", label: "Market Data", icon: Database, available: null },
  { key: "I", path: "/health", label: "System Health", icon: Activity, available: null },
  { key: "J", path: "/research", label: "Research", icon: FlaskConical, available: null },
  { key: "K", path: "/settings", label: "Settings", icon: Settings, available: null },
] as const;
