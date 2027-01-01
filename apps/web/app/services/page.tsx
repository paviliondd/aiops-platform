"use client";
import { useEffect, useMemo, useState } from "react";
import { t } from "../../lib/i18n";
import Gate from "../Gate";
import { Ago, ChangeRow, Empty, ErrorNote, ScopeFilter, State, place, useClusters, useLoad, type Change } from "../shared";
import Topology from "./Topology";

type Service = { cluster_id: string; namespace: string; kind: string; name: string; state: string; reasons: string[]; replicas: number | null; ready: number | null; restarts: number; images: string[];
  chart: string | null; incidents: { id: string; severity: string; status: string; since: string }[]; errors: { lines: number; patterns: number; learning: number }; tracked: boolean };
type Detail = Service & { changes: Change[]; patterns: { id: string; sample: string; total: number; last_seen: string; learning: string }[];
  slos: { id: string; name: string; target: number; status: { state: string; budget_used: number | null } | null }[] };
const STATES = ["degraded", "critical", "warning", "unknown", "normal"];
const keyOf = (s: Service) => `${s.cluster_id}|${s.namespace}|${s.kind}/${s.name}`;

function Panel({ id }: { id: string }) {
  const [cluster_id, namespace, workload] = id.split("|");
  const { data, error } = useLoad<Detail>(`/api/services/detail?${new URLSearchParams({ cluster_id, namespace, workload })}`, 30);
  if (!data) return <section className="ops-panel">{error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>}</section>;
  return <section className="ops-panel ui-detail ui-sections" aria-live="polite">
    <State value={data.state} /><h2>{data.name}</h2><p className="ops-subtle">{data.kind}, {data.cluster_id} / {place(data.namespace)}{data.chart ? `, ${data.chart}` : ""}</p>
    {data.reasons.length > 0 && <ul className="ui-facts">{data.reasons.map(r => <li key={r}>{t(`reason:${r}`)}</li>)}</ul>}
    <dl className="ui-kv">
      <div><dt>{t("Ready pods")}</dt><dd>{data.replicas === null ? "—" : `${data.ready ?? 0} / ${data.replicas}`}</dd></div>
      <div><dt>{t("Restarts")}</dt><dd>{data.restarts}</dd></div>
      <div><dt>{t("Error lines, 30 minutes")}</dt><dd>{data.errors.lines}</dd></div></dl>
    {data.incidents.map(i => <p key={i.id}><a href={`/incidents?incident=${i.id}`}>{t("Open incident")}</a> <small>{t(`severity:${i.severity}`)}, <Ago at={i.since} /></small></p>)}
    {data.slos.map(s => <p key={s.id}><a href="/slo">SLO {s.name}</a> <small>{s.target}%, {t("{n}% of the error budget used", { n: s.status?.budget_used ?? "—" })}</small></p>)}
    <div><h3>{t("Changes, last 7 days")}</h3>{data.changes.length ? <ul className="ui-changes">{data.changes.map(c => <ChangeRow key={c.id} change={c} />)}</ul> : <p className="ops-subtle">{t("No change was recorded.")}</p>}</div>
    <div><h3>{t("Error logs, last 24 hours")}</h3>{data.patterns.length ? data.patterns.map(p => <a className="ui-row" key={p.id} href={`/logs?pattern=${p.id}`}><code>{p.sample}</code><small>{t("{n} times", { n: p.total })}, <Ago at={p.last_seen} />{p.learning === "learning" ? `, ${t("new, still being learned")}` : ""}</small></a>) : <p className="ops-subtle">{t("No error logs in the last 24 hours.")}</p>}</div>
    {data.images.length > 0 && <div><h3>{t("Images")}</h3>{data.images.map(i => <code key={i} className="ui-block">{i}</code>)}</div>}
  </section>;
}

function Services() {
  const { clusters } = useClusters();
  const { data, error } = useLoad<{ items: Service[]; total: number; updated_at: string | null }>("/api/services", 30);
  const [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState(""), [state, setState] = useState(""), [open, setOpen] = useState(""), [view, setView] = useState("map");
  useEffect(() => { const s = new URLSearchParams(window.location.search).get("state"); if (s && STATES.includes(s)) setState(s); }, []);
  const scoped = useMemo(() => (data?.items ?? []).filter(s => (!cluster || s.cluster_id === cluster) && (!namespace || s.namespace === namespace)), [data, cluster, namespace]);
  const shown = scoped.filter(s => !state || s.state === state);
  const spaces = [...new Set(shown.map(s => `${s.cluster_id}|${s.namespace}`))];
  const mapCluster = cluster || (clusters.length === 1 ? clusters[0].id : "");
  return <>
    <header className="ops-heading"><div><h1>{t("Services")}</h1><p>{t("Every service by its current state. Updated")} <Ago at={data?.updated_at} />.</p></div></header>
    <div className="ui-filters"><ScopeFilter clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => { setCluster(c); setNamespace(n); setOpen(""); }} />
      <div className="ops-tabs" role="group" aria-label={t("View")}>{[["map", "States"], ["topology", "Connections"]].map(([k, label]) => <button key={k} className={view === k ? "active" : ""} aria-pressed={view === k} onClick={() => setView(k)}>{t(label)}</button>)}</div></div>
    <ErrorNote text={error} />
    {!data ? !error && <p role="status">{t("Loading…")}</p> : view === "topology" ? (mapCluster && namespace ? <Topology cluster={mapCluster} namespace={namespace} onOpen={(kind, name) => { setOpen(`${mapCluster}|${namespace}|${kind}/${name}`); setView("map"); }} />
      : <section className="ops-panel"><Empty title={t("Select a namespace to see its connections.")} /></section>) : <>
      <div className="ui-chips" role="group" aria-label={t("Filter by state")}>{STATES.map(s => <button key={s} aria-pressed={state === s} onClick={() => setState(state === s ? "" : s)}><State value={s} /> <b>{scoped.filter(r => r.state === s).length}</b></button>)}</div>
      {!data.items.length && <section className="ops-panel"><Empty title={t("No services yet.")}>{t("The first inventory appears about a minute after the collector starts.")}</Empty></section>}
      <div className={open ? "ui-split ui-split-even" : ""}>
        <div>{spaces.map(space => <section className="ops-panel" key={space}><h2>{place(space.split("|")[1])} <small>{space.split("|")[0]}</small></h2>
          <div className="ui-tiles">{shown.filter(s => `${s.cluster_id}|${s.namespace}` === space).map(s => <button key={keyOf(s)} className={`ui-tile ui-tile-${s.state}`} aria-pressed={open === keyOf(s)} onClick={() => setOpen(open === keyOf(s) ? "" : keyOf(s))}>
            <strong>{s.name}</strong><State value={s.state} /><small>{s.replicas === null ? s.kind : t("{ready} of {total} pods ready", { ready: s.ready ?? 0, total: s.replicas })}{s.errors.lines ? `, ${t("{n} error lines", { n: s.errors.lines })}` : ""}</small></button>)}</div></section>)}</div>
        {open && <Panel key={open} id={open} />}
      </div></>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Services />}</Gate></main>; }
