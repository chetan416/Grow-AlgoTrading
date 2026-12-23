import { Fragment, useState } from "react";
import type { PaperOrdersResponseNS } from "../api/generated/types";
import { usePaperIntents } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { Empty, IntentStatusBadge, SideBadge, SimulatedBanner, SourceNotice, Td, Th } from "../components/paper";
import { Button, Card, CardHeader, Pill } from "../components/ui/primitives";
import { inr, istDateTime, shortId } from "../lib/format";

type Order = PaperOrdersResponseNS.PaperOrderView;

/** F: paper order intents, from proposal at the close through risk to the simulated fill (M10). */
export function OrdersPage() {
  const q = usePaperIntents();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">F · Orders</h1>
      <SimulatedBanner />
      <p className="text-xs text-fg-2">
        Each order is proposed at a session close, decided by the risk engine the next morning, sent to the paper broker
        before 09:15 IST, and filled (or not) from that day's open. Read-only: orders cannot be placed from here.
      </p>
      <DataStateBoundary query={q} label="Paper orders">
        {({ data: o }) =>
          !o.source.available ? (
            <SourceNotice source={o.source} />
          ) : (
            <Card>
              <CardHeader
                title="Order intents"
                sub={`Newest first · ${o.items.length} of ${o.total} shown`}
                right={
                  <div className="flex flex-wrap gap-1">
                    {Object.entries(o.counts).map(([status, n]) => (
                      <Pill key={status} tone="neutral">
                        {status.replaceAll("_", " ")} {n}
                      </Pill>
                    ))}
                  </div>
                }
              />
              {o.items.length === 0 ? <Empty>No orders proposed yet.</Empty> : <OrderTable items={o.items} />}
            </Card>
          )
        }
      </DataStateBoundary>
    </div>
  );
}

function OrderTable({ items }: { items: Order[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <table className="w-full text-left text-[13px]">
      <thead className="text-xs text-fg-2">
        <tr className="border-b border-line">
          <Th>For session</Th>
          <Th>Side</Th>
          <Th>Symbol</Th>
          <Th>Strategy</Th>
          <Th right>Qty</Th>
          <Th right>Ref. price</Th>
          <Th>Status</Th>
          <Th>Risk</Th>
          <Th>Simulated fill</Th>
          <Th> </Th>
        </tr>
      </thead>
      <tbody>
        {items.map((x) => {
          const fill = x.fills.find((f) => f.quantity > 0);
          const expanded = open === x.intent_id;
          return (
            <Fragment key={x.intent_id}>
              <tr className="border-b border-line">
                <Td className="num">{x.session}</Td>
                <Td>
                  <SideBadge side={x.side} />
                </Td>
                <Td className="font-medium">{x.symbol}</Td>
                <Td className="text-fg-2">
                  {x.strategy_id} <span className="text-fg-3">{x.strategy_version}</span>
                </Td>
                <Td right>{x.quantity.toLocaleString("en-IN")}</Td>
                <Td right>{inr(x.reference_price, true)}</Td>
                <Td>
                  <IntentStatusBadge status={x.status} />
                </Td>
                <Td>
                  {x.risk_verdict === null ? (
                    <span className="text-xs text-fg-3">Not decided</span>
                  ) : x.risk_verdict === "APPROVED" ? (
                    <Pill tone="pos">Approved</Pill>
                  ) : (
                    <span title={x.failed_rules.join(", ")}>
                      <Pill tone="neg">Rejected</Pill>{" "}
                      <span className="num text-xs text-fg-2">{x.failed_rules.join(", ")}</span>
                    </span>
                  )}
                </Td>
                <Td className="num text-xs">
                  {fill ? `${fill.quantity.toLocaleString("en-IN")} @ ${inr(fill.price, true)} · costs ${inr(fill.costs, true)}` : x.fills[0] ? <span className="text-fg-2">{x.fills[0].status}</span> : "—"}
                </Td>
                <Td>
                  <Button variant="ghost" aria-expanded={expanded} aria-label={`History of ${x.side} ${x.symbol} for ${x.session}`} onClick={() => setOpen(expanded ? null : x.intent_id)}>
                    {expanded ? "Hide" : "History"}
                  </Button>
                </Td>
              </tr>
              {expanded ? (
                <tr className="border-b border-line bg-canvas/40">
                  <td colSpan={10} className="px-6 py-2 text-xs">
                    <div className="mb-1 text-fg-3">
                      Intent <span className="num">{shortId(x.intent_id)}</span> · signal {x.signal_date}
                      {x.limit_price !== null ? ` · limit ${inr(x.limit_price, true)}` : ""}
                      {x.exit_reasons.length ? ` · exit: ${x.exit_reasons.join(", ")}` : ""}
                      {x.risk_decision_id ? ` · risk decision ${shortId(x.risk_decision_id)}` : ""}
                    </div>
                    <ol className="space-y-0.5">
                      {x.history.map((h, i) => (
                        <li key={i} className="flex gap-3">
                          <span className="w-44 shrink-0 text-fg-3">{istDateTime(h.at)}</span>
                          <IntentStatusBadge status={h.status} />
                          <span className="text-fg-2">{h.detail}</span>
                        </li>
                      ))}
                    </ol>
                    {x.fills.length > 0 ? (
                      <div className="mt-1 text-fg-2">
                        {x.fills.map((f) => (
                          <div key={f.session} className="num">
                            {f.session}: {f.status} · {f.quantity} @ {inr(f.price, true)} · slippage {f.slippage_bps} bps · costs {inr(f.costs, true)}
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </td>
                </tr>
              ) : null}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}
