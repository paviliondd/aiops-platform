"use client";
import { useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { pick as pickText, t, when, type Localized } from "../../lib/i18n";
import { describe, type Action } from "../../lib/story";
import { atLeast, Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, place, useLoad, useRun } from "../shared";

type Incident = { id: string; namespace: string; workload: { kind: string; name: string }; signals: string[]; diagnosis?: { findings?: { title: Localized }[] } | null };
type Runbook = { id: string; source_execution: string; action?: Action; expires_at: string; enabled?: boolean; success_count?: number; failure_count?: number; requires_new_proposal_and_approval?: boolean };
type Approval = { id: string; status: string; executed_at: string | null; actions: Action[]; binding?: { route?: string } };

const title = (r: Runbook) => r.action ? describe(r.action) : r.id;

function Suggestions({ me }: { me: Me }) {
  const { data: incidents, error: listError } = useLoad<{ items: Incident[] }>("/api/incidents?status=open&limit=50", 60);
  const [incident, setIncident] = useState(""), [items, setItems] = useState<Runbook[] | null>(null), [created, setCreated] = useState(false);
  const { busy, error, run } = useRun();
  const pick = (id: string) => { setIncident(id); setItems(null); setCreated(false); if (id) void run("find", async () => setItems((await getJson<{ items: Runbook[] }>(`/api/runbooks/suggestions/${encodeURIComponent(id)}`)).items)); };
  return <section className="ops-panel"><h2>{t("Has this been fixed before?")}</h2>
    <form className="ui-form" onSubmit={e => e.preventDefault()}><label>{t("Incident")}<select value={incident} onChange={e => pick(e.target.value)}><option value="">{t("Choose an open incident")}</option>
      {incidents?.items.map(i => <option key={i.id} value={i.id}>{i.workload.name}, {place(i.namespace)}: {pickText(i.diagnosis?.findings?.[0]?.title) || i.signals.join(", ")}</option>)}</select></label></form>
    <ErrorNote text={listError || error} />{busy && <p role="status">{t("Working…")}</p>}
    {items && !items.length && <Empty title={t("No saved fix matches this incident.")}>{t("A fix is only suggested when the workload, the settings and the error lines are the same.")}</Empty>}
    {items?.map(r => <div className="ui-line" key={r.id}><div><strong>{title(r)}</strong><small>{t("Worked {n} times, failed {m} times. Kept until {time}.", { n: r.success_count ?? 0, m: r.failure_count ?? 0, time: when(r.expires_at) })}</small></div>
      {r.requires_new_proposal_and_approval && atLeast(me.role, "operator") && <button className="ui-button" disabled={!!busy} onClick={() => run("reuse", () => postJson(`/api/runbooks/${encodeURIComponent(r.id)}/reuse`, { incident_id: incident })).then(setCreated)}>{t("Ask for approval")}</button>}</div>)}
    {created && <p role="status">{t("Request created.")} <a href="/approvals">{t("Open Approvals")}</a></p>}
  </section>;
}

function Manage() {
  const { data } = useLoad<{ items: Approval[] }>("/api/approvals", 60);
  const [source, setSource] = useState(""), [days, setDays] = useState(30), [id, setId] = useState(""), [saved, setSaved] = useState<Runbook | null>(null), [created, setCreated] = useState(false);
  const { busy, error, run } = useRun();
  const done = (data?.items ?? []).filter(a => a.status === "executed" && a.actions.length === 1 && ["scale", "patch_resource", "rollout_undo", "rollout_restart"].includes(a.actions[0]?.type));
  const ask = (operation: string, source_execution: string, runbook_id: string | null) => { setCreated(false); void run(operation, () => postJson("/api/runbooks/proposals", { source_execution, operation, runbook_id, ttl_days: days })).then(setCreated); };
  return <section className="ops-panel"><h2>{t("Keep a fix that worked")}</h2>
    <p className="ops-copy">{t("Only a change that ran and stayed healthy can be kept. Saving it needs approval too.")}</p>
    <form className="ui-form" onSubmit={e => { e.preventDefault(); ask("save", source, null); }}>
      <label>{t("Change")}<select required value={source} onChange={e => setSource(e.target.value)}><option value="">{done.length ? t("Choose a change") : t("No change has run yet")}</option>{done.map(a => <option key={a.id} value={a.id}>{describe(a.actions[0])}, {when(a.executed_at)}</option>)}</select></label>
      <label>{t("Days to keep it (1 to 90)")}<input type="number" min={1} max={90} value={days} onChange={e => setDays(Number(e.target.value))} /></label>
      <div className="ui-actions"><button className="ops-button" disabled={!!busy || !source}>{t("Ask for approval")}</button></div>
    </form>
    <details><summary>{t("Renew, turn off or delete a saved fix")}</summary>
      <form className="ui-filters" onSubmit={e => { e.preventDefault(); void run("read", async () => setSaved(await getJson<Runbook>(`/api/runbooks/${encodeURIComponent(id.trim())}`))); }}>
        <label>{t("Runbook ID")}<input required value={id} onChange={e => { setId(e.target.value); setSaved(null); }} /></label><button className="ui-button" disabled={!!busy}>{t("Find")}</button></form>
      {saved && <div className="ui-line"><div><strong>{title(saved)}</strong><small>{t("Kept until {time}", { time: when(saved.expires_at) })}</small></div><div className="ui-actions">
        {([["renew", "Renew"], ["disable", "Disable"], ["delete", "Delete"]] as const).map(([operation, label]) => <button key={operation} className="ui-button" disabled={!!busy} onClick={() => ask(operation, saved.source_execution, saved.id)}>{t(label)}</button>)}
        {source && <button className="ui-button" disabled={!!busy} onClick={() => ask("replace", source, saved.id)}>{t("Replace with the chosen change")}</button>}</div></div>}
    </details>
    <ErrorNote text={error} />{created && <p role="status">{t("Request created.")} <a href="/approvals">{t("Open Approvals")}</a></p>}
  </section>;
}

export default function Page() {
  return <main className="ops-workspace"><Gate min="viewer">{me => <>
    <header className="ops-heading"><div><h1>{t("Runbooks")}</h1><p>{t("Fixes that worked before, ready to be proposed again for the same problem.")}</p></div></header>
    <Suggestions me={me} />{atLeast(me.role, "admin") && <Manage />}</>}</Gate></main>;
}
