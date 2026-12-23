import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { LeftNavigationRail } from "./components/LeftNavigationRail";
import { PAGES } from "./lib/pages";
import { makeQueryClient } from "./lib/queryClient";
import { TopCommandBar } from "./components/TopCommandBar";
import { AgentsPage } from "./pages/AgentsPage";
import { HealthPage } from "./pages/HealthPage";
import { MarketDataPage } from "./pages/MarketDataPage";
import { OrdersPage } from "./pages/OrdersPage";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { PortfolioPage } from "./pages/PortfolioPage";
import { ResearchPage } from "./pages/ResearchPage";
import { RiskPage } from "./pages/RiskPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TraceDetailPage } from "./pages/TraceDetailPage";
import { TracesPage } from "./pages/TracesPage";

export function Shell() {
  return (
    <div className="flex h-full flex-col">
      <TopCommandBar />
      <div className="flex min-h-0 flex-1">
        <LeftNavigationRail />
        <main className="min-w-0 flex-1 overflow-auto">
          <Routes>
            <Route path="/agents" element={<AgentsPage />} />
            <Route path="/traces" element={<TracesPage />} />
            <Route path="/traces/:traceId" element={<TraceDetailPage />} />
            <Route path="/health" element={<HealthPage />} />
            <Route path="/data" element={<MarketDataPage />} />
            <Route path="/risk" element={<RiskPage />} />
            <Route path="/orders" element={<OrdersPage />} />
            <Route path="/portfolio" element={<PortfolioPage />} />
            <Route path="/research" element={<ResearchPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            {PAGES.filter((p) => p.available).map((p) => (
              <Route key={p.key} path={p.path} element={<PlaceholderPage code={p.key} title={p.label} milestone={p.available ?? ""} />} />
            ))}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export function App() {
  const [client] = useState(makeQueryClient);
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <Shell />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
