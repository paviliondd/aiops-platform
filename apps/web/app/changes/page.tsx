"use client";
import { useState } from "react";
import { t, when } from "../../lib/i18n";
import Gate from "../Gate";
import { ChangeRow, changeText, Empty, ErrorNote, ScopeFilter, useClusters, useLoad, type Change } from "../shared";

type Problem = { id: string; namespace: string; workload: string; severity: string; status: string; at: string; resolved_at: string | null };
type Feed = { items: Change[]; incidents: Problem[]; since: string; truncated: boolean };
const RANGES = [[6, "Last 6 hours"], [24, "Last 24 hours"], [72, "Last 3 days"], [168, "Last 7 days"], [720, "Last 30 days"]] as const;

/** Two lanes on one time axis: what people changed, and what broke. */
function Axis({ feed }: { feed: Feed }) {
  const start = Date.parse(feed.since), end = Date.now(), at = (iso: string) => `${Math.min(100, Math.max(0, (Date.parse(iso) - start) / (end - start) * 100))}%`;
  return <div className="ui-axis">
    <div className="ui-lane"><span>{t("Changes")}</span><div>{feed.items.map(c => <i key={c.id} className={c.automatic ? "auto" : ""} style={{ left: at(c.at) }} title={`${when(c.at)}\n${c.workload}\n${changeText(c)}`} />)}</div></div>
    <div className="ui-lane ui-lane-bad"><span>{t("Incidents")}</span><div>{feed.incidents.map(i => <a key={i.id} href={`/incidents?incident=${i.id}`} aria-label={`${i.workload} ${when(i.at)}`} title={`${when(i.at)}\n${i.workload}`}
      style={{ left: `min(${at(i.at)}, calc(100% - 10px))`, width: `max(10px, calc(${at(i.resolved_at ?? new Date().toISOString())} - ${at(i.at)}))` }} />)}</div></div>
    <div className="ui-lane-time"><small>{when(feed.since)}</small><small>{t("now")}</small></div>
  </div>;
}

function Changes() {
  const { clusters } = useClusters();
  const [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState(""), [hours, setHours] = useState(24), [auto, setAuto] = useState(false);
  const params = new URLSearchParams({ hours: String(hours) });
  if (cluster) params.set("cluster_id", cluster);
  if (namespace) params.set("namespace", namespace);
  const { data, error } = useLoad<Feed>(`/api/changes?${params}`, 60);
  const items = data?.items.filter(c => auto || !c.automatic) ?? [];
  return <>
    <header className="ops-heading"><div><h1>{t("Change timeline")}</h1><p>{t("New versions, scaling and configuration, next to the incidents of the same period.")}</p></div></header>
    <div className="ui-filters"><ScopeFilter clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => { setCluster(c); setNamespace(n); }} />
      <label>{t("Period")}<select value={hours} onChange={e => setHours(Number(e.target.value))}>{RANGES.map(([v, label]) => <option key={v} value={v}>{t(label)}</option>)}</select></label>
      <label className="ui-check"><input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} />{t("Show autoscaling")}</label></div>
    <ErrorNote text={error} />
    {!data ? !error && <p role="status">{t("Loading…")}</p> : <>
      <section className="ops-panel"><Axis feed={{ ...data, items }} /></section>
      <section className="ops-panel"><h2>{t("{n} changes", { n: items.length })}</h2>
        {items.length ? <ul className="ui-changes">{items.map(c => <ChangeRow key={c.id} change={c} />)}</ul> : <Empty title={t("No change was recorded.")}>{t("Recording starts when the collector first sees a workload.")}</Empty>}
        {data.truncated && <p className="ops-subtle">{t("Only the newest changes are shown. Choose a shorter period or one namespace.")}</p>}</section></>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Changes />}</Gate></main>; }
