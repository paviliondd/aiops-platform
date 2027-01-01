"use client";
import { Fragment, useEffect, useState } from "react";
import { t } from "../../lib/i18n";
import { rate } from "../../lib/resources";
import { startScope } from "../../lib/scope-link";
import { bytes, cores, MIB, type Pod, type Usage } from "../../lib/usage";
import { LineChart, Spark, UsageCharts } from "../Chart";
import Gate from "../Gate";
import { Empty, ErrorNote, ScopeFilter, runningServices, useClusters, useLoad } from "../shared";

const PERIODS = [1, 6, 24, 48];

function Share({ percent }: { percent: number | null }) {
  if (percent === null) return <small>{t("No limit is set")}</small>;
  const near = percent >= 90;
  return <div className="ui-share"><div className="ui-budget" aria-hidden="true"><b className={near ? "over" : ""} style={{ width: `${Math.min(100, percent)}%` }} /></div>
    <small className={near ? "ops-critical" : ""}>{near && <span aria-hidden="true">▲ </span>}{t("{n}% of the limit", { n: Math.round(percent) })}</small></div>;
}

function OnePod({ query, name }: { query: string; name: string }) {
  const { data, error } = useLoad<Usage>(`/api/usage/pods?${query}&pod=${encodeURIComponent(name)}`, 60), pod = data?.pods[0];
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  if (!pod) return <p className="ops-subtle">{t("This pod has no measurements in this period.")}</p>;
  const flow = (index: 1 | 2, title: string) => { const values = pod.network.map(n => n[index]), peak = Math.max(...values);
    return <LineChart title={title} times={pod.network.map(n => Date.parse(n[0]))} values={values} format={rate} unit={peak >= MIB ? MIB : peak >= 1024 ? 1024 : 1} from={Date.parse(data.from)} until={Date.parse(data.until)} step={data.step_seconds * 1000} />; };
  return <><UsageCharts points={pod.points} from={data.from} until={data.until} step={data.step_seconds} pod={pod} />
    {pod.network.length > 0 && <div className="ui-charts">{flow(1, t("Network in"))}{flow(2, t("Network out"))}</div>}</>;
}

function PodRow({ pod, data, query, open, onOpen }: { pod: Pod; data: Usage; query: string; open: boolean; onOpen: () => void }) {
  const times = pod.points.map(p => Date.parse(p[0])), axis = { times, from: Date.parse(data.from), until: Date.parse(data.until), step: data.step_seconds * 1000 }, id = `pod-${pod.pod}`;
  return <Fragment>
    <tr className={open ? "open" : ""}>
      <th scope="row"><button className="ui-link" aria-expanded={open} aria-controls={id} onClick={onOpen}>{pod.pod}</button><small className="ui-block">{pod.workload}{!pod.live && `, ${t("no recent measurement")}`}</small></th>
      <td data-label="CPU"><b>{cores(pod.cpu)}</b><Spark {...axis} values={pod.points.map(p => p[1])} /><Share percent={pod.cpu_percent} /></td>
      <td data-label={t("Memory")}><b>{bytes(pod.memory)}</b><Spark {...axis} values={pod.points.map(p => p[3])} /><Share percent={pod.memory_percent} /></td>
      <td data-label={t("Network and temporary disk")}><small className="ui-flow"><span>↓ {rate(pod.rx)}</span><span>↑ {rate(pod.tx)}</span>{pod.storage !== null && <span>{t("temporary {n}", { n: bytes(pod.storage) })}</span>}</small></td>
    </tr>
    {open && <tr id={id}><td colSpan={4}><OnePod query={query} name={pod.pod} /></td></tr>}
  </Fragment>;
}

function UsagePage() {
  const { clusters, error: clusterError } = useClusters();
  const [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState(""), [hours, setHours] = useState(6), [pod, setPod] = useState(""), [find, setFind] = useState("");
  useEffect(() => {
    if (!clusters.length) return;
    const asked = new URLSearchParams(window.location.search), chosen = clusters.find(c => c.id === asked.get("cluster")) ?? clusters[0], period = Number(asked.get("hours"));
    if (PERIODS.includes(period)) setHours(period);
    setPod(asked.get("pod") ?? "");
    const named = chosen.namespaces.find(n => n === asked.get("namespace"));
    if (named) { setCluster(chosen.id); setNamespace(named); return; }
    let alive = true;
    void runningServices().then(services => { if (alive) { const start = startScope(clusters, services, chosen.id); setCluster(start.cluster); setNamespace(start.namespace); } });
    return () => { alive = false; };
  }, [clusters]);
  useEffect(() => {
    if (cluster && namespace) window.history.replaceState(null, "", `/usage?${new URLSearchParams({ cluster, namespace, hours: String(hours), ...(pod ? { pod } : {}) })}`);
  }, [cluster, namespace, hours, pod]);
  const query = new URLSearchParams({ cluster_id: cluster, namespace, hours: String(hours) }).toString();
  const { data, error } = useLoad<Usage>(cluster && namespace ? `/api/usage/pods?${query}` : "", 60);
  const pods = data?.pods.filter(p => `${p.pod} ${p.workload}`.toLowerCase().includes(find.trim().toLowerCase())) ?? [], near = data?.pods.filter(p => p.live && (p.memory_percent ?? 0) >= 90).length ?? 0;
  return <>
    <header className="ops-heading"><div><h1>{t("CPU & memory")}</h1><p>{t("What each pod uses, measured every minute. Pods closest to their limit come first.")}</p></div></header>
    <div className="ui-filters">
      <ScopeFilter required clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => { setPod(""); setCluster(c); setNamespace(n || (c !== cluster ? clusters.find(item => item.id === c)?.namespaces[0] ?? "" : "")); }} />
      <div className="ui-chips" role="group" aria-label={t("Period")}>{PERIODS.map(n => <button key={n} aria-pressed={hours === n} onClick={() => setHours(n)}>{t("{n} hr", { n })}</button>)}</div>
    </div>
    <ErrorNote text={error || clusterError} />
    {!data ? !error && !clusterError && <p role="status">{!cluster || !namespace ? t("Select a namespace") : t("Loading…")}</p>
      : !data.measured ? <section className="ops-panel"><Empty title={t("No usage has been measured in this period.")}>{t("The first values appear about a minute after the pods start.")}</Empty></section> : <>
      {near > 0 && <p className="ops-callout" role="status"><span className="ops-critical"><span aria-hidden="true">▲ </span>{t("Pods using at least 90% of their memory limit: {n}.", { n: near })}</span> {t("Kubernetes stops a container that goes over it.")}</p>}
      <section className="ops-panel"><h2>{t("The whole namespace")}</h2><UsageCharts points={data.totals} from={data.from} until={data.until} step={data.step_seconds} /></section>
      <section className="ops-panel"><div className="ops-panel-title"><h2>{t("Pods")}</h2><span>{t("{n} measured now", { n: data.live_pods })}</span></div>
        {data.total_pods > 8 && <div className="ui-filters"><label className="ui-grow">{t("Search")}<input type="search" maxLength={200} autoComplete="off" value={find} onChange={e => setFind(e.target.value)} /></label></div>}
        <div className="ui-table ui-pods"><table><thead><tr><th>{t("Pod")}</th><th>CPU</th><th>{t("Memory")}</th><th>{t("Network and temporary disk")}</th></tr></thead>
          <tbody>{pods.map(p => <PodRow key={p.pod} pod={p} data={data} query={query} open={pod === p.pod} onOpen={() => setPod(pod === p.pod ? "" : p.pod)} />)}</tbody></table></div>
        {!pods.length && <Empty title={t("Nothing matches these filters.")} />}
        {data.total_pods > data.pods.length && <p className="ops-subtle">{t("{n} more pods are not shown.", { n: data.total_pods - data.pods.length })}</p>}
      </section></>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <UsagePage />}</Gate></main>; }
