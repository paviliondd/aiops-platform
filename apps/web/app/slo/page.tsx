"use client";
import { useEffect, useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { duration, t, when } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, State, runningServices, useClusters, useLoad, useRun } from "../shared";

type Spec = { id: string; name: string; cluster_id: string; namespace: string; kind: string; workload: string; source: "prometheus" | "readiness"; query: string; target: number; window_days: number; alerting: boolean };
type Result = { state: string; checked_at: string; success: number | null; budget_used: number | null; burn_1h: number | null; full_outage_minutes: number; error?: string; firing: { long: string; burn_long: number } | null };
type Row = { spec: Spec; status: Result | null; history: { at: string; budget_used: number }[] };
type Proposal = Omit<Spec, "alerting"> & { basis: { metric: string; requests_24h?: number; success_24h?: number; replicas?: number } };

function Budget({ row }: { row: Row }) {
  const used = row.status?.budget_used ?? null;
  return <div className="ui-budget" role="img" aria-label={used === null ? t("Not measured yet") : t("{n}% of the error budget used", { n: used })}>
    <b className={used !== null && used >= 100 ? "over" : ""} style={{ width: `${Math.min(100, used ?? 0)}%` }} /></div>;
}

function History({ points }: { points: Row["history"] }) {
  const [hover, setHover] = useState<number | null>(null);
  if (points.length < 2) return <p className="ops-subtle">{t("The history appears after a few hours.")}</p>;
  const top = Math.max(100, ...points.map(p => p.budget_used)), first = Date.parse(points[0].at), span = Date.parse(points[points.length - 1].at) - first || 1;
  const x = (i: number) => (Date.parse(points[i].at) - first) / span * 600, y = (v: number) => 100 - v / top * 96, at = hover ?? points.length - 1;
  return <figure className="ui-history"><figcaption>{t("Error budget used")}: <b>{points[at].budget_used}%</b> <small>{when(points[at].at)}</small></figcaption>
    <svg viewBox="0 0 600 104" preserveAspectRatio="none" role="img" aria-label={t("Error budget used over time")} onMouseLeave={() => setHover(null)}
      onMouseMove={e => { const r = e.currentTarget.getBoundingClientRect(), want = (e.clientX - r.left) / r.width * 600; setHover(points.reduce((best, _, i) => Math.abs(x(i) - want) < Math.abs(x(best) - want) ? i : best, 0)); }}>
      <line x1="0" x2="600" y1={y(100)} y2={y(100)} className="limit" /><polyline points={points.map((p, i) => `${x(i)},${y(p.budget_used)}`).join(" ")} />
      {hover !== null && <line x1={x(at)} x2={x(at)} y1="0" y2="104" className="cursor" />}</svg>
    <small>{t("The dashed line is the whole budget.")}</small></figure>;
}

const BLANK = { name: "", cluster_id: "", namespace: "", kind: "Service", workload: "", source: "prometheus" as const, query: "", target: 99.5, window_days: 30 };
function Editor({ start, prometheus, onDone }: { start: Partial<Spec>; prometheus: string[]; onDone: (saved: boolean) => void }) {
  const { clusters } = useClusters(), { busy, error, run } = useRun();
  const [v, setV] = useState({ ...BLANK, alerting: true, ...start });
  const set = (part: Partial<typeof v>) => setV({ ...v, ...part });
  const id = start.id ?? `${v.namespace}-${v.workload}-${v.source === "readiness" ? "readiness" : "availability"}`.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80).replace(/-+$/, "");
  const cluster = clusters.find(c => c.id === v.cluster_id), [running, setRunning] = useState<{ cluster_id: string; namespace: string; kind: string; name: string }[]>([]);
  useEffect(() => { void runningServices().then(setRunning); }, []);
  const names = running.filter(r => r.cluster_id === v.cluster_id && r.namespace === v.namespace && (v.kind === "Service" || r.kind === v.kind)).map(r => r.name);
  return <form className="ops-panel ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson("/api/slos", { ...v, id, query: v.source === "readiness" ? "" : v.query }))) onDone(true); }}>
    <h2>{start.id ? t("Change SLO") : t("New SLO")}</h2>
    <label>{t("Name")}<input required maxLength={120} value={v.name} onChange={e => set({ name: e.target.value })} /></label>
    <div className="ui-pair"><label>{t("Cluster")}<select required disabled={!!start.id} value={v.cluster_id} onChange={e => set({ cluster_id: e.target.value, namespace: "" })}><option value="">{t("Select a cluster")}</option>{clusters.map(c => <option key={c.id} value={c.id}>{c.display_name}</option>)}</select></label>
      <label>{t("Namespace")}<select required disabled={!!start.id} value={v.namespace} onChange={e => set({ namespace: e.target.value })}><option value="">{t("Select a namespace")}</option>{cluster?.namespaces.map(n => <option key={n}>{n}</option>)}</select></label></div>
    <div className="ui-pair"><label>{t("How it is measured")}<select disabled={!!start.id} value={v.source} onChange={e => set(e.target.value === "readiness" ? { source: "readiness", kind: "Deployment" } : { source: "prometheus", kind: "Service" })}>
        <option value="prometheus">{t("Failed requests, from Prometheus")}</option><option value="readiness">{t("Ready pods, checked every minute")}</option></select></label>
      <label>{t("Kind")}<select disabled={!!start.id} value={v.kind} onChange={e => set({ kind: e.target.value })}>{["Service", "Deployment", "StatefulSet", "DaemonSet"].filter(k => v.source === "prometheus" || k !== "Service").map(k => <option key={k}>{k}</option>)}</select></label>
      <label>{t("Workload name")}<input required list="slo-names" disabled={!!start.id} maxLength={253} value={v.workload} onChange={e => set({ workload: e.target.value })} /><datalist id="slo-names">{[...new Set(names)].map(n => <option key={n} value={n} />)}</datalist></label></div>
    {v.source === "prometheus" && <label>{t("Query for the share of failures, from 0 to 1")}<textarea required rows={4} className="ui-code" maxLength={2000} value={v.query} onChange={e => set({ query: e.target.value })} /><small>{t("Write {window} where the time range goes. Example: sum(rate(errors_total[{window}])) / sum(rate(requests_total[{window}]))", { window: "{window}" })}</small>
      {v.cluster_id && !prometheus.includes(v.cluster_id) && <small className="ui-warn">{t("This cluster has no Prometheus configured, so this cannot be measured.")}</small>}</label>}
    <div className="ui-pair"><label>{t("Target, %")}<input type="number" required min={50} max={99.999} step={0.001} value={v.target} onChange={e => set({ target: Number(e.target.value) })} /></label>
      <label>{t("Over")}<select value={v.window_days} onChange={e => set({ window_days: Number(e.target.value) })}>{[7, 14, 28, 30].map(n => <option key={n} value={n}>{t("{n} days", { n })}</option>)}</select></label></div>
    <p className="ops-subtle">{t("This allows a full outage of {time} in {n} days.", { time: duration(v.window_days * 864 * (100 - v.target)), n: v.window_days })}</p>
    <label className="ui-check"><input type="checkbox" checked={v.alerting} onChange={e => set({ alerting: e.target.checked })} />{t("Open an incident when the budget is used too fast")}</label>
    <ErrorNote text={error} />
    <div className="ui-actions"><button className="ops-button" disabled={!!busy || !id}>{busy ? t("Checking…") : t("Save")}</button><button type="button" className="ui-button" onClick={() => onDone(false)}>{t("Cancel")}</button></div>
  </form>;
}

function Slos({ me }: { me: Me }) {
  const { clusters } = useClusters(), operator = atLeast(me.role, "operator"), { busy, error: failed, run } = useRun();
  const { data, error, reload } = useLoad<{ items: Row[]; prometheus: string[]; rules: { long: string; short: string; burn: number; severity: string }[] }>("/api/slos", 60);
  const [edit, setEdit] = useState<Partial<Spec> | null>(null), [found, setFound] = useState<{ items: Proposal[]; metrics: string } | null>(null);
  const suggest = () => run("suggest", async () => {
    const all = await Promise.all(clusters.map(c => getJson<{ items: Proposal[]; metrics: string }>(`/api/slos/proposals?cluster_id=${encodeURIComponent(c.id)}`)));
    setFound({ items: all.flatMap(a => a.items), metrics: all.find(a => a.metrics !== "available")?.metrics ?? "available" });
  });
  const adopt = ({ basis: _, ...spec }: Proposal) => run(spec.id, async () => { await postJson("/api/slos", spec); setFound(f => f && { ...f, items: f.items.filter(i => i.id !== spec.id) }); await reload(); });
  return <>
    <header className="ops-heading"><div><h1>{t("SLOs")}</h1><p>{t("How reliable each service must be, and how much failure is still allowed.")}</p></div>
      {operator && <div className="ui-actions"><button className="ops-button" disabled={!!busy || !clusters.length} onClick={suggest}>{busy === "suggest" ? t("Measuring…") : t("Suggest SLOs")}</button><button className="ui-button" onClick={() => setEdit({})}>{t("New SLO")}</button></div>}</header>
    <ErrorNote text={error || failed} />
    {edit && data && <Editor key={edit.id ?? "new"} start={edit} prometheus={data.prometheus} onDone={saved => { setEdit(null); if (saved) void reload(); }} />}
    {found && <section className="ops-panel"><h2>{t("Suggestions")}</h2>
      {found.metrics !== "available" && <p className="ops-callout">{t(`error:${found.metrics}`)} {t("Suggestions use pod readiness until request metrics are available.")}</p>}
      {found.items.map(p => <div className="ui-line" key={p.id}><div><strong>{p.name}</strong> <small>{p.namespace}, {p.basis.metric === "readiness" ? t("Ready pods, checked every minute") : t("{ok}% of {n} requests succeeded in 24 hours", { ok: p.basis.success_24h ?? "—", n: (p.basis.requests_24h ?? 0).toLocaleString() })}</small></div>
        <span>{p.target}%</span><button className="ui-button" disabled={!!busy} onClick={() => adopt(p)}>{t("Use this")}</button></div>)}
      {!found.items.length && <Empty title={t("Nothing new to suggest.")} />}</section>}
    {!data ? !error && <p role="status">{t("Loading…")}</p> : data.items.map(row => <details className="ops-panel ui-slo" key={row.spec.id}>
      <summary><div><State value={row.status?.state ?? "unknown"} /> <strong>{row.spec.name}</strong> <small>{row.spec.namespace}, {t("target {n}%", { n: row.spec.target })}</small></div>
        <div><Budget row={row} /><small>{row.status?.budget_used == null ? t("Not measured yet") : t("{n}% of the error budget used", { n: row.status.budget_used })}</small></div></summary>
      <dl className="ui-kv"><div><dt>{t("Success, {n} days", { n: row.spec.window_days })}</dt><dd>{row.status?.success == null ? "—" : `${row.status.success}%`}</dd></div>
        <div><dt>{t("Speed in the last hour")}</dt><dd>{row.status?.burn_1h == null ? "—" : `${row.status.burn_1h}×`}</dd></div>
        <div><dt>{t("Allowed full outage")}</dt><dd>{duration((row.status?.full_outage_minutes ?? 0) * 60)}</dd></div><div><dt>{t("Checked")}</dt><dd>{when(row.status?.checked_at)}</dd></div></dl>
      {row.status?.error && <p className="ops-callout">{t(`error:${row.status.error}`)}</p>}
      {row.status?.firing && <p className="ops-callout">{t("The budget is being used {n} times too fast over {period}.", { n: row.status.firing.burn_long, period: row.status.firing.long })}</p>}
      <History points={row.history} />
      {row.spec.query && <pre className="ops-code">{row.spec.query}</pre>}
      {operator && <div className="ui-actions"><button className="ui-button" onClick={() => { setEdit(row.spec); window.scrollTo({ top: 0 }); }}>{t("Change")}</button>
        <button className="ui-button" disabled={!!busy} onClick={() => { if (window.confirm(t("Delete the SLO {name}? Its history is deleted too.", { name: row.spec.name }))) void run("delete", async () => { await postJson(`/api/slos/${row.spec.id}/delete`, {}); await reload(); }); }}>{t("Delete")}</button></div>}
    </details>)}
    {data && !data.items.length && !found && !edit && <section className="ops-panel"><Empty title={t("No SLO yet.")}>{t("Suggest SLOs reads what your services already achieve and proposes targets. Nothing is saved until you accept one.")}</Empty></section>}
    {data && data.items.length > 0 && <p className="ops-subtle">{t("Alert rules")}: {data.rules.map(r => `${r.long} + ${r.short} ≥ ${r.burn}× (${t(`severity:${r.severity}`).toLowerCase()})`).join(", ")}</p>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Slos me={me} />}</Gate></main>; }
