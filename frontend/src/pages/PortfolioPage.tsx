import { usePaperPortfolio } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { Empty, Pnl, SimulatedBanner, SourceNotice, Td, Th } from "../components/paper";
import { Card, CardHeader, KV, Pill } from "../components/ui/primitives";
import { inr, istDateTime, pct, signedInr } from "../lib/format";

const HISTORY_SHOWN = 30;

/** G: the paper portfolio from its session-close snapshots (M10). Simulated only. */
export function PortfolioPage() {
  const q = usePaperPortfolio();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">G · Portfolio</h1>
      <SimulatedBanner />
      <DataStateBoundary query={q} label="Paper portfolio">
        {({ data: p }) =>
          !p.source.available ? (
            <SourceNotice source={p.source} />
          ) : (
            <>
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                <Card>
                  <CardHeader
                    title="Paper account"
                    sub={p.latest ? `At the close of ${p.latest.session}` : "No session closed yet"}
                    right={<Pill tone="warn">Paper</Pill>}
                  />
                  <div className="px-4 py-2">
                    <KV k="Paper capital" v={inr(p.capital_inr)} />
                    <KV k="Started" v={p.start ?? "—"} />
                    <KV k="Equity" v={inr(p.latest?.equity)} />
                    <KV k="Cash" v={inr(p.latest?.cash)} />
                    <KV k="Invested" v={inr(p.latest?.exposure)} />
                  </div>
                </Card>
                <Card>
                  <CardHeader title="Returns since start" sub="Net is after every modelled cost; gross adds the costs back" />
                  <div className="px-4 py-2">
                    <KV k="Net return" v={<Pnl v={p.net_return}>{pct(p.net_return, true)}</Pnl>} />
                    <KV k="Gross return" v={<Pnl v={p.gross_return}>{pct(p.gross_return, true)}</Pnl>} />
                    <KV k="Costs paid" v={inr(p.latest?.costs_cum)} />
                    <KV k="Sessions closed" v={p.history.length} />
                  </div>
                  <p className="px-4 pb-3 text-[11px] text-fg-3">
                    A short paper run says little about a strategy: read returns together with the number of trades.
                  </p>
                </Card>
                <Card>
                  <CardHeader title="Paper jobs" sub="Scheduled runs, idle in between (ADR-0014)" />
                  <div className="px-4 py-2">
                    <KV k="Last evening run" v={p.last_evening ?? "None yet"} />
                    <KV k="Completed at" v={istDateTime(p.last_evening_at)} />
                  </div>
                  {p.recent_steps.length > 0 ? (
                    <ul className="max-h-28 overflow-auto px-4 pb-3 text-[11.5px] text-fg-2">
                      {p.recent_steps.map((s) => (
                        <li key={`${s.session}-${s.step}`} className="num truncate" title={s.detail}>
                          {s.session} · {s.step}
                          {s.detail ? ` · ${s.detail}` : ""}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </Card>
              </div>

              <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
                <Card>
                  <CardHeader title="Open positions" sub="Shares held at the last close" right={<Pill tone="neutral">{p.positions.length}</Pill>} />
                  {p.positions.length === 0 ? (
                    <Empty>No open positions.</Empty>
                  ) : (
                    <table className="w-full text-left text-[13px]">
                      <thead className="text-xs text-fg-2">
                        <tr className="border-b border-line">
                          <Th>Symbol</Th>
                          <Th>Strategy</Th>
                          <Th right>Shares</Th>
                          <Th>Bought</Th>
                          <Th right>Entry price</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {p.positions.map((x) => (
                          <tr key={x.symbol} className="border-b border-line last:border-0">
                            <Td className="font-medium">{x.symbol}</Td>
                            <Td className="text-fg-2">{x.strategy_id ?? "—"}</Td>
                            <Td right>{x.shares.toLocaleString("en-IN")}</Td>
                            <Td className="num text-fg-2">{x.entry_session ?? "—"}</Td>
                            <Td right>{inr(x.entry_price, true)}</Td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </Card>
                <Card>
                  <CardHeader title="P&L by strategy" sub="To date, open positions marked at the last close" />
                  {p.strategies.length === 0 ? (
                    <Empty>No strategy has traded yet.</Empty>
                  ) : (
                    <table className="w-full text-left text-[13px]">
                      <thead className="text-xs text-fg-2">
                        <tr className="border-b border-line">
                          <Th>Strategy</Th>
                          <Th right>Gross P&L</Th>
                          <Th right>Costs</Th>
                          <Th right>Net P&L</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {p.strategies.map((s) => (
                          <tr key={s.strategy_id} className="border-b border-line last:border-0">
                            <Td className="font-medium">{s.strategy_id}</Td>
                            <Td right>
                              <Pnl v={s.gross_pnl}>{signedInr(s.gross_pnl)}</Pnl>
                            </Td>
                            <Td right>{inr(s.costs)}</Td>
                            <Td right>
                              <Pnl v={s.net_pnl}>{signedInr(s.net_pnl)}</Pnl>
                            </Td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </Card>
              </div>

              <Card>
                <CardHeader
                  title="Session closes"
                  sub={`Newest first${p.history.length > HISTORY_SHOWN ? `, last ${HISTORY_SHOWN} of ${p.history.length}` : ""}`}
                />
                {p.history.length === 0 ? (
                  <Empty>No session has closed yet.</Empty>
                ) : (
                  <table className="w-full text-left text-[13px]">
                    <thead className="text-xs text-fg-2">
                      <tr className="border-b border-line">
                        <Th>Session</Th>
                        <Th right>Equity</Th>
                        <Th right>Change</Th>
                        <Th right>Cash</Th>
                        <Th right>Invested</Th>
                        <Th right>Costs to date</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {p.history
                        .map((h, i) => ({ h, change: i > 0 ? h.equity - (p.history[i - 1]?.equity ?? h.equity) : null }))
                        .slice(-HISTORY_SHOWN)
                        .reverse()
                        .map(({ h, change }) => (
                          <tr key={h.session} className="border-b border-line last:border-0">
                            <Td className="num">{h.session}</Td>
                            <Td right>{inr(h.equity)}</Td>
                            <Td right>
                              <Pnl v={change}>{change === null ? "—" : signedInr(change)}</Pnl>
                            </Td>
                            <Td right>{inr(h.cash)}</Td>
                            <Td right>{inr(h.exposure)}</Td>
                            <Td right>{inr(h.costs_cum)}</Td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                )}
              </Card>
            </>
          )
        }
      </DataStateBoundary>
    </div>
  );
}
