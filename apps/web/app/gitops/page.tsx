"use client";
import { useEffect, useState } from "react";
import { postJson } from "../../lib/auth";
import { t } from "../../lib/i18n";
import Gate from "../Gate";
import { Empty, ErrorNote, place, useLoad, useRun } from "../shared";

type Target = { id: string; cluster_id: string; kind: string; namespace: string; name: string };
type Incident = { id: string; namespace: string; workload: { kind: string; name: string }; signals: string[] };

function GitOps() {
  const { data, error: listError } = useLoad<{ items: Target[] }>("/api/gitops/targets", 300);
  const { data: incidents } = useLoad<{ items: Incident[] }>("/api/incidents?status=open&limit=50", 60);
  const [chosen, setChosen] = useState(""), [incident, setIncident] = useState(""), [replicas, setReplicas] = useState(2), [created, setCreated] = useState(false);
  const { busy, error, run } = useRun();
  useEffect(() => { const hash = location.hash.slice(1); if (/^[a-f0-9-]{36}$/.test(hash)) setIncident(hash); }, []);
  const target = data?.items.find(x => x.id === chosen), rows = incidents?.items ?? [];
  return <>
    <header className="ops-heading"><div><h1>{t("Changes through Git")}</h1><p>{t("AIOps opens a pull request instead of changing the cluster. Your GitOps tool applies it after the merge.")}</p></div></header>
    <ErrorNote text={listError} />
    {data && !data.items.length && <section className="ops-panel"><Empty title={t("No repository is connected yet.")}>{t("An administrator adds the repository, branch, manifest path and credentials on the server.")}</Empty></section>}
    {!!data?.items.length && <section className="ops-panel"><h2>{t("Propose a new replica count")}</h2><form className="ui-form" onSubmit={e => {
      e.preventDefault(); if (!target) return; setCreated(false);
      void run("send", () => postJson(`/api/gitops/targets/${target.id}/proposals`, { incident_id: incident, action: { type: "scale", kind: target.kind, namespace: target.namespace, name: target.name, replicas } })).then(setCreated);
    }}>
      <label>{t("Workload")}<select required value={chosen} onChange={e => setChosen(e.target.value)}><option value="">{t("Select a target")}</option>{data.items.map(x => <option key={x.id} value={x.id}>{x.name}, {x.namespace} ({x.cluster_id})</option>)}</select></label>
      <label>{t("Incident")}<select required value={incident} onChange={e => setIncident(e.target.value)}><option value="">{t("Choose an open incident")}</option>
        {incident && !rows.some(i => i.id === incident) && <option value={incident}>{incident.slice(0, 8)}</option>}{rows.map(i => <option key={i.id} value={i.id}>{i.workload.name}, {place(i.namespace)}: {i.signals.join(", ")}</option>)}</select></label>
      <label>{t("Replica count")}<input type="number" min={0} max={100} value={replicas} onChange={e => setReplicas(Number(e.target.value))} /></label>
      <div className="ui-actions"><button className="ops-button" disabled={!!busy}>{busy ? t("Working…") : t("Ask for approval")}</button></div></form>
      <ErrorNote text={error} />{created && <p role="status">{t("Request created.")} <a href="/approvals">{t("Open Approvals")}</a></p>}
      <p className="ops-subtle">{t("After approval, the change is committed to its own branch and a pull request is opened. If the result is unknown, check the repository before trying again.")}</p></section>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="operator">{() => <GitOps />}</Gate></main>; }
