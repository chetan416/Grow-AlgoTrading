import { Card } from "../components/ui/primitives";

/** Honest empty state: no mock numbers for pages whose backend does not exist yet. */
export function PlaceholderPage({ code, title, milestone }: { code: string; title: string; milestone: string }) {
  return (
    <div className="p-4">
      <h1 className="text-lg font-semibold">
        {code} · {title}
      </h1>
      <Card className="mt-3 p-6 text-fg-2">
        <p className="font-medium text-fg">Available from {milestone}.</p>
        <p className="mt-1 text-xs">
          This page shows only real engine data, and the engine component that produces it is not built yet. No sample
          figures are shown here on purpose. For a labelled walkthrough of the event flow, open Traces & Events and
          switch to the demo dataset.
        </p>
      </Card>
    </div>
  );
}
