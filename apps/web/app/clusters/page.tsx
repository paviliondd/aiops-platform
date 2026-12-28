"use client";
import { useEffect, useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { t } from "../../lib/i18n";
import { atLeast, Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, ScopeFilter, runningServices, useClusters, useLoad, useRun } from "../shared";
import { startScope, visibleScope } from "../../lib/scope-link";

type ContainerState = { ready: boolean; restartCount: number; state?: { waiting?: { reason?: string }; terminated?: { reason?: string } } };
type Pod = { metadata: { name: string }; spec: { containers: { name: string; image: string }[] }; status: { phase?: string; containerStatuses?: ContainerState[] } };

const restarts = (p: Pod) => p.status.containerStatuses?.reduce((n, c) => n + c.restartCount, 0) ?? 0;
const healthy = (p: Pod) => p.status.phase === "Succeeded" || (!!p.status.containerStatuses?.length && p.status.containerStatuses.every(c => c.ready));
function condition(p: Pod): string {
  const reasons = (p.status.containerStatuses ?? []).filter(c => !c.ready).map(c => c.state?.waiting?.reason ?? c.state?.terminated?.reason).filter(Boolean);
  return [...new Set(reasons)].join(", ") || (healthy(p) ? t("Ready") : p.status.phase === "Running" ? t("Not ready") : p.status.phase ?? t("Unknown"));
}

function Logs({ cluster, namespace, pod }: { cluster: string; namespace: string; pod: Pod }) {
  const names = pod.spec.containers.map(c => c.name);
  const [container, setContainer] = useState(names[0]), [previous, setPrevious] = useState(false);
  const { data, error, reload } = useLoad<{ text: string }>(`/api/clusters/${cluster}/logs?${new URLSearchParams({ namespace, pod: pod.metadata.name, container, previous: String(previous) })}`, 3600);
  return <section className="ops-panel">
    <header className="detail-head"><h2>{pod.metadata.name}</h2><p>{t("{state}, restarted {n} times", { state: condition(pod), n: restarts(pod) })}</p></header>
    <div className="ui-filters">
      {names.length > 1 && <label>{t("Container")}<select value={container} onChange={e => setContainer(e.target.value)}>{names.map(n => <option key={n}>{n}</option>)}</select></label>}
      <label>{t("Which run")}<select value={String(previous)} onChange={e => setPrevious(e.target.value === "true")}><option value="false">{t("The current run")}</option><option value="true">{t("The run before the last restart")}</option></select></label>
      <button className="ui-button" onClick={() => void reload()}>{t("Read again")}</button>
    </div>
    <ErrorNote text={error} />
    {data ? data.text ? <pre className="ops-code log-text" tabIndex={0}>{data.text}</pre> : <Empty title={t("This container has not written any log.")} /> : !error && <p role="status">{t("Loading…")}</p>}
    <p className="ops-subtle">{t("The last 200 lines, up to 24 KB. Secrets are hidden.")}</p>
  </section>;
}

function ChangeForm({ cluster, namespace, allowed }: { cluster: string; namespace: string; allowed: boolean }) {
  const [type, setType] = useState("scale"), [name, setName] = useState(""), [number, setNumber] = useState(2), [created, setCreated] = useState(false);
  const { busy, error, run } = useRun();
  const extra = type === "scale" ? { replicas: number } : type === "rollout_undo" ? { to_revision: number } : {};
  return <details className="ops-panel"><summary>{t("Change a Deployment by hand")}</summary>
    {!allowed ? <p className="ops-copy">{t("Changes are off for this cluster. Turn them on with ./install.sh fixes on.")}</p> : <form className="ui-filters" onSubmit={e => {
      e.preventDefault(); setCreated(false);
      void run("send", () => postJson(`/api/clusters/${cluster}/proposals`, { action: { type, kind: "Deployment", namespace, name: name.trim(), ...extra } })).then(setCreated);
    }}>
      <label>{t("Change type")}<select value={type} onChange={e => setType(e.target.value)}><option value="scale">{t("Scale Deployment")}</option><option value="rollout_restart">{t("Restart Deployment")}</option><option value="rollout_undo">{t("Undo Deployment revision")}</option></select></label>
      <label>{t("Deployment name")}<input required value={name} onChange={e => setName(e.target.value)} /></label>
      {type !== "rollout_restart" && <label>{type === "scale" ? t("Replica count") : t("Target revision")}<input type="number" min={type === "scale" ? 0 : 1} max={type === "scale" ? 100 : 100000} value={number} onChange={e => setNumber(Number(e.target.value))} /></label>}
      <button className="ui-button" disabled={!!busy}>{busy ? t("Working…") : t("Ask for approval")}</button>
    </form>}
    <ErrorNote text={error} />{created && <p role="status">{t("Request created.")} <a href="/approvals">{t("Open Approvals")}</a></p>}
  </details>;
}

function Pods({ me }: { me: Me }) {
  const { clusters, error: listError } = useClusters();
  const [scope, setScope] = useState({ cluster: "", namespace: "" }), [picked, setPicked] = useState(""), [collected, setCollected] = useState(false);
  const { busy, error: collectError, run } = useRun();
  useEffect(() => {
    // Start on the namespace from the link, or on one where something runs, so the page does not open empty.
    if (scope.cluster || !clusters.length) return;
    const linked = visibleScope(location.search, clusters); let alive = true;
    if (linked) { setScope(linked); setPicked(new URLSearchParams(location.search).get("pod") ?? ""); return; }
    void runningServices().then(services => { if (alive) setScope(startScope(clusters, services, new URLSearchParams(location.search).get("cluster") ?? undefined)); });
    return () => { alive = false; };
  }, [clusters, scope.cluster]);
  const { cluster, namespace } = scope, ready = cluster && namespace;
  const { data, error, reload } = useLoad<{ items: Pod[] }>(ready ? `/api/clusters/${cluster}/pods?namespace=${encodeURIComponent(namespace)}` : "", 30);
  const pods = [...data?.items ?? []].sort((a, b) => Number(healthy(a)) - Number(healthy(b)) || a.metadata.name.localeCompare(b.metadata.name));
  const pod = pods.find(p => p.metadata.name === picked) ?? pods[0];
  return <>
    <header className="ops-heading"><div><h1>{t("Pods and logs")}</h1><p>{t("Pods that are not ready come first. Pick one to read its log.")}</p></div>
      {atLeast(me.role, "operator") && ready && <button className="ui-button" disabled={!!busy} onClick={() => { setCollected(false); void run("collect", () => postJson(`/api/clusters/${cluster}/collect?namespace=${encodeURIComponent(namespace)}`, {})).then(done => { setCollected(done); void reload(); }); }}>{busy ? t("Working…") : t("Check for problems now")}</button>}</header>
    <div className="ui-filters"><ScopeFilter clusters={clusters} cluster={cluster} namespace={namespace} required onChange={(c, n) => { setScope({ cluster: c, namespace: n || (clusters.find(x => x.id === c)?.namespaces[0] ?? "") }); setPicked(""); setCollected(false); }} /></div>
    <ErrorNote text={listError || error || collectError} />
    {collected && <p role="status">{t("Checked. New problems are listed under Incidents.")} <a href="/incidents">{t("Open Incidents")}</a></p>}
    {ready && !data && !error && <p role="status">{t("Loading…")}</p>}
    {data && !pods.length && <Empty title={t("This namespace has no pods.")} />}
    {pod && <div className="ui-split"><div className="ui-list ui-list-short" role="group" aria-label={t("Pods")}>{pods.map(p => <button key={p.metadata.name} className="ui-row" aria-pressed={p === pod} onClick={() => setPicked(p.metadata.name)}>
      <span className="ui-row-top"><strong>{p.metadata.name}</strong></span>
      <span className={healthy(p) ? "coverage-ok" : "coverage-missing"}>{condition(p)}</span>{restarts(p) > 0 && <small>{t("Restarted {n} times", { n: restarts(p) })}</small>}</button>)}</div>
      <Logs key={`${cluster}/${namespace}/${pod.metadata.name}`} cluster={cluster} namespace={namespace} pod={pod} /></div>}
    {atLeast(me.role, "operator") && ready && <ChangeForm cluster={cluster} namespace={namespace} allowed={!!clusters.find(c => c.id === cluster)?.execution_configured} />}
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Pods me={me} />}</Gate></main>; }
