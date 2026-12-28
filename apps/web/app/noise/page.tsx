"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { t, when } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Ago, Empty, ErrorNote, ScopeFilter, Severity, useClusters, useLoad, useRun } from "../shared";

type Item = { id: string; cluster_id: string; namespace: string; workload: string; severity: string; signals: string[]; incident_id: string; total: number; sent: number; held: number; last_at: string; decision: "hold" | "send" | null; decided_by: string | null };
type Silence = { id: string; cluster_id: string; namespace: string; workload: string; reason: string; created_by: string; from: string; until: string; active: boolean };
type Data = { settings: { group: boolean; enabled: boolean; max_per_day: number }; silences: Silence[]; items: Item[] };
const PERIODS = [[60, "1 hour"], [240, "4 hours"], [1440, "1 day"], [10080, "7 days"]] as const;

function NewSilence({ onSaved }: { onSaved: () => void }) {
  const { clusters } = useClusters(), { busy, error, run } = useRun();
  const [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState(""), [workload, setWorkload] = useState(""), [reason, setReason] = useState(""), [start, setStart] = useState(""), [minutes, setMinutes] = useState(60);
  const only = cluster || (clusters.length === 1 ? clusters[0].id : "");
  return <form className="ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); const from = start ? new Date(start) : new Date();
    if (await run("save", () => postJson("/api/silences", { cluster_id: only, namespace, workload, reason, start: from.toISOString(), end: new Date(from.getTime() + minutes * 60000).toISOString() }))) { setReason(""); setWorkload(""); onSaved(); } }}>
    <div className="ui-pair"><ScopeFilter clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => { setCluster(c); setNamespace(n); }} /><label>{t("Service name")}<input maxLength={253} disabled={!namespace} value={workload} placeholder={t("all")} onChange={e => setWorkload(e.target.value)} /></label></div>
    <div className="ui-pair"><label>{t("Starts")}<input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} /><small>{t("Empty means now.")}</small></label><label>{t("Lasts")}<select value={minutes} onChange={e => setMinutes(Number(e.target.value))}>{PERIODS.map(([v, l]) => <option key={v} value={v}>{t(l)}</option>)}</select></label></div>
    <label>{t("Reason")}<input required minLength={3} maxLength={300} value={reason} placeholder={t("For example: database upgrade")} onChange={e => setReason(e.target.value)} /></label>
    <ErrorNote text={error} /><button className="ops-button" disabled={!!busy || !only}>{t("Mute alerts")}</button></form>;
}

function Noise({ me }: { me: Me }) {
  const { data, error, reload } = useLoad<Data>("/api/noise", 60), { busy, error: failed, run } = useRun(), operator = atLeast(me.role, "operator"), [limit, setLimit] = useState<number | null>(null);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const settings = (next: Data["settings"]) => run("settings", async () => { await postJson("/api/noise/settings", next); setLimit(null); await reload(); });
  const decide = (item: Item, decision: Item["decision"]) => run(item.id, async () => { await postJson(`/api/noise/items/${item.id}`, { decision }); await reload(); });
  return <>
    <header className="ops-heading"><div><h1>{t("Alert noise")}</h1><p>{t("Holds back repeated and planned alerts. Every incident is still recorded.")}</p></div></header>
    <ErrorNote text={error || failed} />
    <section className="ops-panel"><h2>{t("Muted during maintenance")}</h2>
      {data.silences.map(s => <div className="ui-line" key={s.id}><div><strong>{[s.namespace || s.cluster_id, s.workload].filter(Boolean).join(" / ")}</strong> <small>{s.active ? t("active") : t("planned")} · {when(s.from)} → {when(s.until)}</small><p>{s.reason} <small>· {s.created_by}</small></p></div>
        {operator && <button className="ui-button" disabled={!!busy} onClick={() => run(s.id, async () => { await postJson(`/api/silences/${s.id}/end`, {}); await reload(); })}>{t("End now")}</button>}</div>)}
      {!data.silences.length && <p className="ops-subtle">{t("Nothing is muted.")}</p>}
      {operator && <details><summary>{t("Mute alerts for a while")}</summary><NewSilence onSaved={reload} /></details>}</section>
    <section className="ops-panel"><h2>{t("One message per problem")}</h2>
      <p>{t("When a service fails because another one is down, only the first cause sends a message. If it is still failing five minutes after the cause is fixed, it sends its own.")}</p>
      {atLeast(me.role, "admin") && <label className="ui-check"><input type="checkbox" checked={data.settings.group} disabled={!!busy} onChange={e => settings({ ...data.settings, group: e.target.checked })} />{t("One message per problem")}</label>}</section>
    <section className="ops-panel"><h2>{t("Repeated warnings")}</h2>
      <p>{data.settings.enabled ? t("After {n} messages in 24 hours, the same warning is held back. Critical alerts always go out.", { n: data.settings.max_per_day }) : t("Off: every repeat is sent. Repeats are counted below so you can judge them first.")}</p>
      {atLeast(me.role, "admin") && <div className="ui-actions"><button className="ui-button" disabled={!!busy} onClick={() => settings({ ...data.settings, enabled: !data.settings.enabled })}>{data.settings.enabled ? t("Turn off") : t("Turn on")}</button>
        <label className="ui-inline">{t("Messages per day")}<input type="number" min={1} max={50} value={limit ?? data.settings.max_per_day} onChange={e => setLimit(Number(e.target.value))} /></label>
        {limit !== null && limit !== data.settings.max_per_day && <button className="ui-button" disabled={!!busy} onClick={() => settings({ ...data.settings, max_per_day: limit })}>{t("Save")}</button>}</div>}
      {data.items.map(i => <div className="ui-line ui-line-top" key={i.id}><div><Severity value={i.severity} /> <strong>{i.workload.split("/")[1]}</strong> <small>{i.namespace} · {i.signals.join(", ")}</small>
        <p>{t("{n} times, {sent} sent, {held} held", { n: i.total, sent: i.sent, held: i.held })} · <a href={`/incidents?incident=${i.incident_id}`}><Ago at={i.last_at} /></a>{i.decision && <small> · {t(`noise:${i.decision}`)} ({i.decided_by})</small>}</p></div>
        {operator && <div className="ui-actions">{i.decision !== "hold" && i.severity !== "critical" && <button className="ui-button" disabled={!!busy} onClick={() => decide(i, "hold")}>{t("This is noise")}</button>}{i.decision !== "send" && <button className="ui-button" disabled={!!busy} onClick={() => decide(i, "send")}>{t("Always send")}</button>}{i.decision && <button className="ui-button" disabled={!!busy} onClick={() => decide(i, null)}>{t("Automatic")}</button>}</div>}</div>)}
      {!data.items.length && <Empty title={t("No alert has repeated.")} />}</section>
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Noise me={me} />}</Gate></main>; }
