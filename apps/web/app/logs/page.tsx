"use client";
import { useEffect, useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { getLang, t, when } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { AiPlan, RuleDiagnosis, type Diagnosis, type Plan } from "../incidents/Analysis";
import { Ago, Empty, ErrorNote, ScopeFilter, Severity, Trend, useClusters, useLoad, usePolling, useRun } from "../shared";

type Analysis = { at: string; diagnosis: Diagnosis; plan: Plan | null; model: string | null; error: string | null };
type Pattern = { id: string; cluster_id: string; namespace: string; workload: string; container: string; pod: string; severity: string; template: string; sample: string;
  total: number; first_seen: string; last_seen: string; muted: boolean; analysis: Analysis | null; series: { at: string; count: number }[] };
type Page = { items: Pattern[]; total: number; hours: number; next_offset: number | null; retention_days: number; collection_enabled: boolean };
const RANGES = [[1, "Last hour"], [24, "Last 24 hours"], [168, "Last 7 days"], [720, "Last 30 days"]] as const;

type Baseline = { status: "known" | "learning"; decided_by_person: boolean; buckets: number; overall: { mean: number } | null; hour: { mean: number } | null };
const usual = (value: number) => value < 0.1 ? t("almost none") : value.toLocaleString(undefined, { maximumFractionDigits: 1 });

function Learned({ id, operator }: { id: string; operator: boolean }) {
  const { data, error, reload } = useLoad<Baseline>(`/api/error-logs/${id}/baseline`, 300), { busy, error: failed, run } = useRun();
  if (!data) return <ErrorNote text={error} />;
  const now = data.hour ?? data.overall, decide = (decision: string) => run(decision, async () => { await postJson(`/api/error-logs/${id}/learning`, { decision }); await reload(); });
  return <div className="ui-learned"><p><b>{data.status === "known" ? t("Usual error") : t("New error, still being learned")}</b>{data.decided_by_person && ` (${t("decided by a person")})`}. {now ? t("Usually {n} lines per 10 minutes at this hour.", { n: usual(now.mean) }) : t("Not enough history to say what is usual.")}</p>
    {operator && <div className="ui-actions">{data.status !== "known" && <button className="ui-button" disabled={!!busy} onClick={() => decide("known")}>{t("This is usual")}</button>}
      {data.status === "known" && <button className="ui-button" disabled={!!busy} onClick={() => decide("watch")}>{t("Treat as new")}</button>}{data.decided_by_person && <button className="ui-button" disabled={!!busy} onClick={() => decide("auto")}>{t("Let it learn")}</button>}</div>}
    <ErrorNote text={failed} /></div>;
}

function Item({ row, hours, me, open, onChange }: { row: Pattern; hours: number; me: Me; open: boolean; onChange: (row: Pattern | null) => void }) {
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [shown, setShown] = useState(open);
  async function run(name: string, task: () => Promise<void>) {
    setBusy(name); setError("");
    try { await task(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy("");
  }
  return <details className="ops-panel ui-pattern" open={open || undefined} onToggle={e => { if (e.currentTarget.open) setShown(true); }}>
    <summary>
      <div className="ui-row-top"><Severity value={row.severity} /><strong>{row.workload}</strong><small>{row.namespace} · {row.container}</small><small><Ago at={row.last_seen} /></small></div>
      <code>{row.sample}</code>
      <div className="ui-pattern-count"><b>{t("{n} times", { n: row.total.toLocaleString() })}</b><Trend series={row.series} hours={hours} /></div>
    </summary>
    <dl className="ui-kv"><div><dt>{t("First seen")}</dt><dd>{when(row.first_seen)}</dd></div><div><dt>{t("Last seen")}</dt><dd>{when(row.last_seen)}</dd></div><div><dt>Pod</dt><dd>{row.pod}</dd></div></dl>
    {shown && <Learned id={row.id} operator={atLeast(me.role, "operator")} />}
    <h4>{t("Sample line")}</h4><pre className="ops-code">{row.sample}</pre>
    {atLeast(me.role, "operator") && <div className="ui-actions">
      <button className="ops-button" disabled={!!busy} onClick={() => run("analyze", async () => onChange({ ...row, analysis: await postJson<Analysis>(`/api/error-logs/${row.id}/analyze`, { language: getLang() }) }))}>
        {busy === "analyze" ? t("Analyzing…") : row.analysis ? t("Analyze again") : t("Find the cause")}</button>
      <button className="ui-button" disabled={!!busy} onClick={() => run("mute", async () => { await postJson(`/api/error-logs/${row.id}/mute`, { muted: !row.muted }); onChange(null); })}>
        {row.muted ? t("Unmute") : t("Mute this pattern")}</button>
      <small>{t("Muted patterns stay stored but never open an incident.")}</small></div>}
    <ErrorNote text={error} />
    {row.analysis && <div className="ui-sections">
      {row.analysis.error && <p className="ops-callout">{t("AI did not answer, so this is the rule-based result.")} {t(`error:${row.analysis.error}`)}</p>}
      {row.analysis.plan && <AiPlan plan={row.analysis.plan} />}
      <RuleDiagnosis diagnosis={row.analysis.diagnosis} secondary={!!row.analysis.plan} />
      <p className="ops-subtle">{when(row.analysis.at)}{row.analysis.model ? ` · ${row.analysis.model}` : ""}</p></div>}
  </details>;
}

function Logs({ me }: { me: Me }) {
  const { clusters } = useClusters();
  const [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState(""), [workload, setWorkload] = useState(""), [severity, setSeverity] = useState("");
  const [hours, setHours] = useState(24), [muted, setMuted] = useState(false), [draft, setDraft] = useState(""), [q, setQ] = useState(""), [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Page | null>(null), [single, setSingle] = useState<Pattern | null>(null), [error, setError] = useState(""), [ready, setReady] = useState(false), [reload, setReload] = useState(0);
  useEffect(() => {
    const p = new URLSearchParams(window.location.search), id = p.get("pattern");
    setNamespace(p.get("namespace") ?? ""); setWorkload(p.get("workload") ?? ""); setReady(true);
    if (id && /^[0-9a-f-]{8,64}$/.test(id)) getJson<Pattern>(`/api/error-logs/${id}`).then(setSingle).catch((e: Error) => setError(e.message));
  }, []);
  const params = new URLSearchParams({ hours: String(hours), offset: String(offset), limit: "30" });
  Object.entries({ cluster_id: cluster, namespace, workload, severity, q, muted: muted ? "true" : "" }).forEach(([k, v]) => { if (v) params.set(k, v); });
  usePolling(() => {
    if (ready) getJson<Page>(`/api/error-logs?${params}`).then(r => { setPage(r); setError(""); }).catch((e: Error) => setError(e.message));
  }, 60, `${ready}${params}${reload}`);
  function narrow(change: () => void) { change(); setOffset(0); }
  const changed = (id: string) => (row: Pattern | null) => {
    if (!row) return setReload(n => n + 1);
    if (single?.id === id) setSingle(row);
    setPage(p => p && { ...p, items: p.items.map(i => i.id === id ? { ...i, analysis: row.analysis } : i) });
  };
  return <>
    <header className="ops-heading"><div><h1>{t("Error logs")}</h1><p>{t("Similar lines are grouped, counted and kept for {n} days.", { n: page?.retention_days ?? 30 })}</p></div></header>
    <form className="ui-filters" onSubmit={e => { e.preventDefault(); narrow(() => setQ(draft.trim())); }}>
      <label className="ui-grow">{t("Search")}<input type="search" maxLength={200} placeholder={t("Text in the log line or workload")} value={draft} onChange={e => { setDraft(e.target.value); if (!e.target.value) setQ(""); }} /></label>
      <ScopeFilter external clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => narrow(() => { setCluster(c); setNamespace(n); setWorkload(""); })} />
      <label>{t("Severity")}<select value={severity} onChange={e => narrow(() => setSeverity(e.target.value))}><option value="">{t("All")}</option><option value="fatal">{t("severity:fatal")}</option><option value="error">{t("severity:error")}</option></select></label>
      <label>{t("Period")}<select value={hours} onChange={e => narrow(() => setHours(Number(e.target.value)))}>{RANGES.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select></label>
      <label className="ui-check"><input type="checkbox" checked={muted} onChange={e => narrow(() => setMuted(e.target.checked))} />{t("Show muted")}</label>
      <button className="ui-button">{t("Search")}</button>
    </form>
    {workload && <p className="ops-subtle">{t("Only {name}", { name: workload })} <button className="ui-link" onClick={() => narrow(() => setWorkload(""))}>{t("Clear")}</button></p>}
    <ErrorNote text={error} />
    {page && !page.collection_enabled && <p className="ops-callout">{t("Log scanning is turned off on the server.")}</p>}
    {single && <Item key={`single-${single.id}`} row={single} hours={24} me={me} open onChange={changed(single.id)} />}
    {!page ? <p role="status">{t("Loading…")}</p> : <>
      <p className="ops-subtle">{t("{n} patterns", { n: page.total })}</p>
      {page.items.filter(i => i.id !== single?.id).map(row => <Item key={row.id} row={row} hours={hours} me={me} open={false} onChange={changed(row.id)} />)}
      {!page.items.length && <section className="ops-panel"><Empty title={t("No error logs match.")}>{t("Only lines that look like errors are stored. View full logs in Pods & logs.")}</Empty></section>}
      {(offset > 0 || page.next_offset !== null) && <div className="history-pagination">
        <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 30))}>← {t("Previous")}</button>
        <button disabled={page.next_offset === null} onClick={() => setOffset(page.next_offset ?? 0)}>{t("Next")} →</button></div>}
    </>}
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Logs me={me} />}</Gate></main>; }
