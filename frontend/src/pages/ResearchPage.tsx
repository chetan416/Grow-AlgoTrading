import { useResearchTrials } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { Empty, Pnl, Td, Th } from "../components/paper";
import { Card, CardHeader, Pill } from "../components/ui/primitives";
import { inr, istDateTime, pct } from "../lib/format";

/** J: every recorded backtest run (M8 trial registry). Simulated, and never edited. */
export function ResearchPage() {
  const q = useResearchTrials();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">J · Research</h1>
      <div role="note" className="rounded border border-neutral/60 bg-neutral/10 px-3 py-1.5 text-xs font-semibold text-fg-2">
        BACKTEST — simulated runs on historical data. A good backtest is not evidence of future profit.
      </div>
      <DataStateBoundary query={q} label="Backtest trials">
        {({ data: t }) => (
          <>
            {t.holdout_claims.length > 0 ? (
              <Card>
                <CardHeader title="Holdout used" sub="The holdout period can be run once per evaluation set" />
                <ul className="px-4 py-2 text-[13px]">
                  {t.holdout_claims.map((c) => (
                    <li key={c.evaluation_set} className="num text-fg-2">
                      {c.evaluation_set} · {istDateTime(c.claimed_at)} · code {c.code_version}
                    </li>
                  ))}
                </ul>
              </Card>
            ) : null}
            <Card>
              <CardHeader
                title="Trial registry"
                sub={
                  <>
                    Every run is recorded before its result is seen, failed ones included, so the trial count stays honest.{" "}
                    <span className="num">{t.path}</span>
                  </>
                }
                right={<Pill tone="neutral">{t.total} runs</Pill>}
              />
              {!t.available ? (
                <Empty>No backtest has been recorded yet.</Empty>
              ) : t.items.length === 0 ? (
                <Empty>The registry exists but holds no runs.</Empty>
              ) : (
                <div className="overflow-auto">
                  <table className="w-full text-left text-[13px]">
                    <thead className="text-xs text-fg-2">
                      <tr className="border-b border-line">
                        <Th>#</Th>
                        <Th>Recorded</Th>
                        <Th>Strategies</Th>
                        <Th>Segment</Th>
                        <Th>Period</Th>
                        <Th right>Net return</Th>
                        <Th right>Gross return</Th>
                        <Th right>Sharpe (net)</Th>
                        <Th right>Max DD (net)</Th>
                        <Th right>Trades</Th>
                        <Th right>Costs</Th>
                        <Th>Code</Th>
                        <Th>Note</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {t.items.map((x) => (
                        <tr key={x.trial_id} className="border-b border-line last:border-0" title={`dataset ${x.dataset_fingerprint} · costs ${x.cost_version}`}>
                          <Td className="num text-fg-3">{x.trial_id}</Td>
                          <Td className="text-xs text-fg-2">{istDateTime(x.recorded_at)}</Td>
                          <Td className="font-medium">{x.strategies.join(" + ")}</Td>
                          <Td>
                            <Pill tone={x.segment === "holdout" ? "warn" : "neutral"}>{x.segment}</Pill>
                          </Td>
                          <Td className="num text-xs">
                            {x.first_date} → {x.last_date}
                          </Td>
                          <Td right>
                            <Pnl v={x.net_total_return}>{pct(x.net_total_return, true)}</Pnl>
                          </Td>
                          <Td right>
                            <Pnl v={x.gross_total_return}>{pct(x.gross_total_return, true)}</Pnl>
                          </Td>
                          <Td right>{x.net_sharpe === null ? "—" : x.net_sharpe.toFixed(2)}</Td>
                          <Td right>{pct(x.net_max_drawdown)}</Td>
                          <Td right>{x.trades ?? "—"}</Td>
                          <Td right>{inr(x.costs_paid)}</Td>
                          <Td className="num text-xs text-fg-3">{x.code_version.slice(0, 10)}</Td>
                          <Td className="max-w-72 truncate text-xs text-fg-2">{x.note || "—"}</Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </>
        )}
      </DataStateBoundary>
    </div>
  );
}
