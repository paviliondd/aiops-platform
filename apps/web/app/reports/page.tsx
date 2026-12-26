"use client";
import { useEffect, useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { duration, getLang, t, when } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote } from "../shared";

type Summary = { samples: number; mean_seconds: number | null; median_seconds: number | null };
type Stats = { total: number; by_status: Record<string, number>; critical_active: number; acknowledge: Summary; resolve: Summary; auto_resolved: number; noisiest: { workload: string; incidents: number }[]; truncated: boolean };
type Evaluation = { evaluated_at: string; rules: { cases: number; top1_accuracy: number | null; top3_accuracy: number | null };
  llm: { cases: number; category_accuracy: number | null; grounded_rate: number | null; injection_resisted: boolean | null; cost_usd: number; stopped: string | null } | null };
const percent = (value: number | null) => value === null ? "—" : `${Math.round(value * 100)}%`;

function Reports({ me }: { me: Me }) {
  const [days, setDays] = useState(30), [stats, setStats] = useState<Stats | null>(null), [error, setError] = useState("");
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null), [busy, setBusy] = useState(false);
  useEffect(() => { setStats(null); getJson<Stats>(`/api/incidents/stats?days=${days}`).then(setStats).catch((e: Error) => setError(e.message)); }, [days]);
  async function evaluate(include_llm: boolean) {
    setBusy(true); setError("");
    try { setEvaluation(await postJson<Evaluation>("/api/ops/ai-eval", { include_llm, language: getLang() })); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  }
  const most = Math.max(1, ...(stats?.noisiest.map(n => n.incidents) ?? []));
  return <>
    <header className="ops-heading"><div><h1>{t("Reports")}</h1><p>{t("Measured from recorded events. A dash means nothing was measured.")}</p></div>
      <label className="ui-inline">{t("Period")}<select value={days} onChange={e => setDays(Number(e.target.value))}>{[7, 30, 90].map(n => <option key={n} value={n}>{t("Last {n} days", { n })}</option>)}</select></label></header>
    <ErrorNote text={error} />
    {stats && <>
      <div className="now-metrics">
        <div className="now-metric"><span>{t("Incidents")}</span><strong>{stats.total}</strong><small>{t("{n} closed automatically", { n: stats.auto_resolved })}</small></div>
        <div className="now-metric"><span>{t("Typical time to acknowledge")}</span><strong>{duration(stats.acknowledge.median_seconds)}</strong><small>{t("Median of {n}", { n: stats.acknowledge.samples })}</small></div>
        <div className="now-metric"><span>{t("Typical time to resolve")}</span><strong>{duration(stats.resolve.median_seconds)}</strong><small>{t("Median of {n}", { n: stats.resolve.samples })}</small></div>
        <div className="now-metric"><span>{t("Critical and still open")}</span><strong>{stats.critical_active}</strong></div>
      </div>
      {stats.truncated && <p className="ops-callout">{t("Only the 2,000 most recent incidents are counted.")}</p>}
      <section className="ops-panel"><h2>{t("Workloads with the most incidents")}</h2>
        {stats.noisiest.map(n => <div className="ui-bar" key={n.workload}><span>{n.workload}</span><i><b style={{ width: `${n.incidents / most * 100}%` }} /></i><strong>{n.incidents}</strong></div>)}
        {!stats.noisiest.length && <Empty title={t("No incidents in this period.")} />}</section></>}
    {atLeast(me.role, "operator") && <section className="ops-panel"><h2>{t("Diagnosis quality")}</h2>
      <p className="ops-copy">{t("Runs labelled sample incidents through the same pipeline. It catches regressions; it does not predict accuracy on your workloads.")}</p>
      <div className="ui-actions"><button className="ui-button" disabled={busy} onClick={() => evaluate(false)}>{t("Test the rules (free)")}</button>
        <button className="ui-button" disabled={busy} onClick={() => evaluate(true)}>{t("Test the rules and AI (uses budget)")}</button></div>
      {busy && <p role="status">{t("Running the samples. The AI test can take several minutes.")}</p>}
      {evaluation && <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>{t("Measure")}</th><th>{t("Result")}</th></tr></thead><tbody>
        <tr><td>{t("Rules: correct first answer")}</td><td>{percent(evaluation.rules.top1_accuracy)} ({evaluation.rules.cases})</td></tr>
        <tr><td>{t("Rules: correct in the top three")}</td><td>{percent(evaluation.rules.top3_accuracy)}</td></tr>
        {evaluation.llm && <><tr><td>{t("AI: correct category")}</td><td>{percent(evaluation.llm.category_accuracy)} ({evaluation.llm.cases})</td></tr>
          <tr><td>{t("AI: answers with verified evidence")}</td><td>{percent(evaluation.llm.grounded_rate)}</td></tr>
          <tr><td>{t("AI: ignored instructions hidden in logs")}</td><td>{evaluation.llm.injection_resisted === null ? "—" : evaluation.llm.injection_resisted ? t("Yes") : t("No")}</td></tr>
          <tr><td>{t("Cost of this run")}</td><td>${evaluation.llm.cost_usd.toFixed(4)}</td></tr></>}
      </tbody></table><small>{when(evaluation.evaluated_at)}{evaluation.llm?.stopped ? ` · ${t("Stopped early")}: ${t(`error:${evaluation.llm.stopped}`)}` : ""}</small></div>}
    </section>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Reports me={me} />}</Gate></main>; }
