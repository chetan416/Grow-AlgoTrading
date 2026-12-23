import { useRiskStatus } from "../api/hooks";
import { DataStateBoundary } from "../components/DataStateBoundary";
import { Empty, SideBadge, SimulatedBanner, SourceNotice, Td, Th } from "../components/paper";
import { ResumeControl } from "../components/ResumeControl";
import { Card, CardHeader, KV, Pill, type Tone } from "../components/ui/primitives";
import { inr, istDateTime, pct } from "../lib/format";

const LOCKOUT_TONE: Record<string, Tone> = { UNLOCKED: "pos", REDUCE_ONLY: "warn", HALTED: "neg", UNKNOWN: "neutral" };
const LOCKOUT_TEXT: Record<string, string> = {
  UNLOCKED: "New entries and exits allowed",
  REDUCE_ONLY: "No new entries; exits still allowed",
  HALTED: "Trading halted",
  UNKNOWN: "No paper record yet",
};

/** E: the paper account's risk state, as the deterministic risk engine computes it (M9). */
export function RiskPage() {
  const q = useRiskStatus();
  return (
    <div className="space-y-3 p-4">
      <h1 className="text-lg font-semibold">E · Risk</h1>
      <SimulatedBanner />
      <DataStateBoundary query={q} label="Risk status">
        {({ data: r }) =>
          !r.source.available ? (
            <SourceNotice source={r.source} />
          ) : (
            <>
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                <Card className="lg:col-span-2">
                  <CardHeader
                    title="Lockout"
                    sub={LOCKOUT_TEXT[r.lockout]}
                    right={<Pill tone={LOCKOUT_TONE[r.lockout] ?? "neutral"}>{r.lockout.replace("_", " ")}</Pill>}
                  />
                  {r.causes.length === 0 ? (
                    <Empty>No lockout is active.</Empty>
                  ) : (
                    <ul className="divide-y divide-line">
                      {r.causes.map((c) => (
                        <li key={c.cause} className="px-4 py-2 text-[13px]">
                          <div className="flex items-center gap-2">
                            <Pill tone="neg">{c.cause.replace("_", " ")}</Pill>
                            <span className="text-xs text-fg-3">
                              since {istDateTime(c.since)}
                              {c.session ? ` · for session ${c.session}` : ""} · by {c.actor}
                            </span>
                          </div>
                          <p className="mt-1 text-fg-2">{c.detail}</p>
                          <p className="mt-0.5 text-xs text-fg-3">Clears: {c.clears}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                  {r.exits_allowed === false ? (
                    <p className="border-t border-line px-4 py-2 text-xs font-semibold text-neg">
                      Exits are blocked too, until positions are reconciled.
                    </p>
                  ) : null}
                  {r.causes.length > 0 ? <ResumeControl /> : null}
                </Card>
                <Card>
                  <CardHeader title="Drawdown" sub="From risk's own close marks, not the portfolio's" />
                  <div className="px-4 py-2">
                    <KV k="Peak equity" v={inr(r.peak_equity)} />
                    <KV k="Last mark" v={inr(r.last_mark)} />
                    <KV k="Marked at close of" v={r.last_mark_session ?? "—"} />
                    <KV k="Drawdown" v={pct(r.drawdown)} />
                  </div>
                </Card>
              </div>

              <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
                <Card>
                  <CardHeader title="Decisions" sub="Every order intent is decided before it can be sent" />
                  <div className="px-4 py-2">
                    <KV k="Approved" v={r.approved} />
                    <KV k="Rejected" v={r.rejected} />
                  </div>
                  {Object.keys(r.rejections_by_rule).length > 0 ? (
                    <>
                      <div className="border-t border-line px-4 pt-2 text-xs text-fg-3">Rejections by rule</div>
                      <div className="px-4 pb-2">
                        {Object.entries(r.rejections_by_rule).map(([rule, n]) => (
                          <KV key={rule} k={<span className="num">{rule}</span>} v={n} />
                        ))}
                      </div>
                    </>
                  ) : null}
                </Card>
                <Card className="xl:col-span-2">
                  <CardHeader title="Recent decisions" sub="Newest first" />
                  {r.decisions.length === 0 ? (
                    <Empty>No decisions yet.</Empty>
                  ) : (
                    <div className="max-h-96 overflow-auto">
                      <table className="w-full text-left text-[13px]">
                        <thead className="sticky top-0 bg-surface text-xs text-fg-2">
                          <tr className="border-b border-line">
                            <Th>Decided</Th>
                            <Th>Session</Th>
                            <Th>Side</Th>
                            <Th>Symbol</Th>
                            <Th>Strategy</Th>
                            <Th>Verdict</Th>
                            <Th>Failed rules</Th>
                          </tr>
                        </thead>
                        <tbody>
                          {r.decisions.map((d) => (
                            <tr key={d.decision_id} className="border-b border-line last:border-0">
                              <Td className="text-xs text-fg-2">{istDateTime(d.decided_at)}</Td>
                              <Td className="num">{d.session}</Td>
                              <Td>
                                <SideBadge side={d.side} />
                              </Td>
                              <Td className="font-medium">{d.symbol}</Td>
                              <Td className="text-fg-2">{d.strategy_id}</Td>
                              <Td>
                                <Pill tone={d.verdict === "APPROVED" ? "pos" : "neg"}>{d.verdict}</Pill>
                              </Td>
                              <Td className="num text-xs text-fg-2">{d.failed_rules.join(", ") || "—"}</Td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </Card>
              </div>

              <Card>
                <CardHeader title="Risk event log" sub="Append-only: lockouts entered and cleared, equity marks, peak resets" />
                {r.events.length === 0 ? (
                  <Empty>No risk events yet.</Empty>
                ) : (
                  <div className="max-h-80 overflow-auto">
                    <table className="w-full text-left text-[13px]">
                      <thead className="sticky top-0 bg-surface text-xs text-fg-2">
                        <tr className="border-b border-line">
                          <Th>At</Th>
                          <Th>Event</Th>
                          <Th>Cause</Th>
                          <Th>Session</Th>
                          <Th right>Value</Th>
                          <Th>By</Th>
                          <Th>Detail</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {r.events.map((e, i) => (
                          <tr key={i} className="border-b border-line last:border-0">
                            <Td className="text-xs text-fg-2">{istDateTime(e.at)}</Td>
                            <Td>
                              <Pill tone={e.kind === "ENTER" ? "neg" : e.kind === "CLEAR" ? "pos" : "neutral"}>{e.kind.replace("_", " ")}</Pill>
                            </Td>
                            <Td className="num text-xs">{e.cause ?? "—"}</Td>
                            <Td className="num">{e.session ?? "—"}</Td>
                            <Td right>{e.value === null ? "—" : inr(e.value)}</Td>
                            <Td className="text-xs text-fg-2">{e.actor}</Td>
                            <Td className="max-w-96 truncate text-xs text-fg-2">{e.detail}</Td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            </>
          )
        }
      </DataStateBoundary>
    </div>
  );
}
