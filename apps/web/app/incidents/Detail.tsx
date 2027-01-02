"use client";
import { useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { duration, getLang, t, when } from "../../lib/i18n";
import { incidentHref } from "../../lib/scope-link";
import { atLeast, type Me } from "../../lib/useMe";
import { Ago, place, ChangeRow, ErrorNote, Severity, Status, useLoad, usePolling, type Change } from "../shared";
import { AiPlan, AskAi, Checks, RuleDiagnosis, type Diagnosis, type Plan } from "./Analysis";
import { lookText, type Look, type Story } from "../../lib/story";
import { StoryTrack } from "../Track";
import IncidentChange from "./IncidentChange";
import { SeenBefore, UsageAround } from "./Seen";

type Entry = { id: string; at: string; kind: string; actor?: string; assignee?: string | null; previous?: string; state?: string; name?: string };
type Note = { at: string; actor: string; text: string };
export type Incident = {
  id: string; cluster_id: string; namespace: string; pod: string; workload: { kind: string; name: string }; severity: string; status: string; signals: string[];
  first_seen: string; opened_at?: string; last_seen: string; occurrences: number; reopened_count: number; assignee: string | null; previous_incident?: string | null; superseded_by?: string | null; acknowledged_by: string | null; resolved_by: string | null; resolution: string | null;
  escalated_at: string | null; analysis_status: string; analysis_error?: string | null; evidence_hash: string; evidence: unknown; plan: Plan | null; diagnosis: Diagnosis | null;
  observation: { state: string; checked_at: string | null }; timeline: Entry[]; timeline_omitted: number; notes: Note[];
  durations: { time_to_acknowledge_seconds: number | null; time_to_resolve_seconds: number | null };
};
type Attempt = { id: string; at: string; actor: string; status: string; error?: string; model?: string; input_tokens?: number; output_tokens?: number; cost_usd?: number; duration_ms: number; evidence_hash: string; plan?: Plan };

const TABS = ["Diagnosis", "Evidence", "Timeline & notes", "AI history"];

function entryText(e: Entry): string {
  if (e.kind === "observation_changed") return `${t(`observation:${e.previous ?? "unknown"}`)} → ${t(`observation:${e.state ?? "unknown"}`)}`;
  return `${t(`event:${e.kind}`)}${e.kind === "assigned" ? `: ${e.assignee ?? t("nobody")}` : e.kind === "alert_added" ? `: ${e.name ?? ""}` : ""}${e.actor ? `, ${e.actor}` : ""}`;
}

function EvidenceView({ evidence }: { evidence: unknown }) {
  const data = (evidence && typeof evidence === "object" ? evidence : {}) as Record<string, unknown>;
  const logs = (data.logs ?? {}) as Record<string, string>, events = (Array.isArray(data.events) ? data.events : []) as { reason?: string; message?: string }[];
  const rest = Object.entries(data).filter(([k, v]) => k !== "logs" && k !== "events" && v !== null && JSON.stringify(v) !== "[]" && JSON.stringify(v) !== "{}");
  return <>
    <p className="ops-subtle">{t("Secrets and personal data are masked before storage.")}</p>
    {events.length > 0 && <><h4>{t("Kubernetes events")}</h4><ul className="ui-facts">{events.map((e, i) => <li key={i}><b>{e.reason}</b> {e.message}</li>)}</ul></>}
    {Object.entries(logs).map(([name, text]) => <div key={name}><h4>{t("Log of {name}", { name: name.replace(":previous", "") })}{name.endsWith(":previous") ? ` (${t("before the last restart")})` : ""}</h4>
      <pre className="ops-code">{text || t("Empty")}</pre></div>)}
    {rest.map(([k, v]) => <details key={k}><summary>{t(`source:${k}`)}</summary><pre className="ops-code">{JSON.stringify(v, null, 2)}</pre></details>)}
  </>;
}

function LookFacts({ looks }: { looks: Look[] }) {
  return <section><h3>{t("What was checked")}</h3><dl className="look-facts">{looks.map(l => <div key={l.look} className={`look-${l.result}`}>
    <dt>{t(`look-name:${l.look}`)}</dt><dd>{l.fact === "line_explains" ? <code>{lookText(l)}</code> : lookText(l)}</dd></div>)}</dl></section>;
}

type Suspect = Change & { relation: string; via: string | null; confidence: "likely" | "possible" | "weak" };
function Suspects({ id }: { id: string }) {
  const { data } = useLoad<{ items: Suspect[] }>(`/api/incidents/${id}/suspects`, 120);
  if (!data?.items.length) return null;
  return <div><h3>{t("Changed shortly before")}</h3><p className="ops-subtle">{t("Ranked by how each change relates to this workload, then by time. A lead, not proof.")}</p><ul className="ui-changes">{data.items.map(c => <ChangeRow key={c.id} change={c}
    lead={c.minutes_before === undefined ? undefined : c.minutes_before > 0 ? t("{n} min before", { n: c.minutes_before }) : t("at the same time")}>
    <p className={`suspect suspect-${c.confidence}`}><b>{t(`confidence:${c.confidence}`)}</b> {t(`relation:${c.relation}`, { via: c.via ?? "" })}</p></ChangeRow>)}</ul></div>;
}

type Failed = { id: string; at: string; entry: string; broke_in: string; operation: string; message: string; path: string[]; link: string | null };
function FailedRequests({ id }: { id: string }) {
  const { data } = useLoad<{ state: string; items: Failed[]; broke_in: { service: string; operation: string; count: number }[] }>(`/api/incidents/${id}/traces`, 300);
  if (!data || data.state === "not_configured") return null;
  return <section><h3>{t("Failed requests")}</h3>{data.state !== "ready" ? <p className="ops-subtle">{t(`why:${data.state}`)}</p> : !data.items.length ? <p className="ops-subtle">{t("No failed request was recorded around this time.")}</p> : <>
    <p>{t("Most requests broke in {service}, at {operation}.", data.broke_in[0])}</p><ul className="trace-list">{data.items.slice(0, 5).map(r => <li key={r.id}><small><Ago at={r.at} /></small><div>
      <ol className="trace-path" aria-label={t("The way of the request")}>{r.path.map((s, i) => <li key={i} className={i === r.path.length - 1 ? "broke" : undefined}>{s}</li>)}</ol>
      <p>{r.entry}{r.message && <>: <code>{r.message}</code></>}</p>{r.link && <a className="ops-link" href={r.link} target="_blank" rel="noreferrer">{t("Open the trace")}</a>}</div></li>)}</ul></>}</section>;
}

export default function Detail({ id, me, onChanged, onBack, onOpen }: { id: string; me: Me; onChanged: () => void; onBack: () => void; onOpen: (id: string) => void }) {
  const [row, setRow] = useState<Incident | null>(null), [tab, setTab] = useState(TABS[0]), [error, setError] = useState(""), [busy, setBusy] = useState("");
  const [text, setText] = useState(""), [resolving, setResolving] = useState(false), [attempts, setAttempts] = useState<Attempt[] | null>(null);
  const operator = atLeast(me.role, "operator");
  usePolling(() => { getJson<Incident>(`/api/incidents/${encodeURIComponent(id)}`).then(setRow).catch((e: Error) => setError(e.message)); }, 15, id);

  const { data: story, reload: reloadStory } = useLoad<Story>(`/api/incidents/${encodeURIComponent(id)}/story`, 20);

  async function run(name: string, task: () => Promise<void>) {
    setBusy(name); setError("");
    try { await task(); onChanged(); void reloadStory(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy("");
  }
  const change = (action: string, extra: object = {}) => run(action, async () => {
    setRow(await postJson<Incident>(`/api/incidents/${id}/lifecycle`, { action, ...extra }));
    setText(""); setResolving(false);
  });
  const analyze = () => run("analyze", async () => {
    setRow(await postJson<Incident>(`/api/incidents/${id}/analyze`, { force: row?.analysis_status === "complete", language: getLang() }));
    setAttempts(null);
  });
  const openTab = (name: string) => {
    setTab(name);
    if (name === "AI history") getJson<{ items: Attempt[] }>(`/api/incidents/${id}/analyses`).then(r => setAttempts(r.items)).catch((e: Error) => setError(e.message));
  };
  const exportReport = () => run("export", async () => {
    const { markdown } = await getJson<{ markdown: string }>(`/api/incidents/${id}/postmortem?language=${getLang()}`);
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown;charset=utf-8" })), a = document.createElement("a");
    a.href = url; a.download = `incident-${id}.md`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  if (!row) return <section className="ops-panel">{error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>}</section>;
  const analyzing = row.analysis_status === "running" || busy === "analyze", resolved = row.status === "resolved";
  return <section className="ops-panel ui-detail" aria-labelledby="incident-title">
    <button className="ui-back" onClick={onBack}>{t("Back to the list")}</button>
    <header className="detail-head">
      <h2 id="incident-title">{row.workload.name}</h2>
      <Severity value={row.severity} /><Status value={row.status} />{row.escalated_at && !resolved && <span className="ops-critical">{t("Escalated")}</span>}
      <p>{t("{kind} in {place}, cluster {cluster}.", { kind: row.workload.kind, place: place(row.namespace), cluster: row.cluster_id })} {t(`observation:${row.observation.state}`)}.{" "}
        {resolved ? t("Fixed after {time}.", { time: duration(row.durations.time_to_resolve_seconds) }) : row.assignee ? t("{name} is on it", { name: row.assignee }) + "." : t("Nobody has taken it yet") + "."}</p>
    </header>
    {story && <StoryTrack story={story} since={row.opened_at ?? row.first_seen} signals={row.signals} onOpen={onOpen} />}
    {operator && <div className="ui-actions">
      {row.status === "open" && <button className="ops-button" disabled={!!busy} onClick={() => change("acknowledge")}>{t("I'll take it")}</button>}
      {!resolved && row.status !== "open" && row.assignee !== me.username && <button className="ui-button" disabled={!!busy} onClick={() => change("assign", { assignee: me.username })}>{t("Assign to me")}</button>}
      {!resolved && <button className="ui-button" disabled={!!busy} aria-expanded={resolving} onClick={() => setResolving(!resolving)}>{t("Mark resolved")}</button>}
      {resolved && !row.superseded_by && <button className="ui-button" disabled={!!busy} onClick={() => change("reopen")}>{t("Reopen")}</button>}
      <button className="ui-button" disabled={analyzing || !!busy} onClick={analyze}>{analyzing ? t("AI is analyzing…") : row.plan ? t("Analyze again") : t("Analyze with AI")}</button>
      <button className="ui-button" disabled={!!busy} onClick={exportReport}>{t("Export report")}</button>
    </div>}
    {resolving && <form className="ui-form" onSubmit={e => { e.preventDefault(); void change("resolve", { text }); }}>
      <label>{t("What fixed it?")}<textarea required maxLength={2000} rows={3} value={text} onChange={e => setText(e.target.value)} /><small>{t("The next person who meets this incident will read it.")}</small></label>
      <button className="ops-button" disabled={!!busy || !text.trim()}>{t("Resolve incident")}</button></form>}
    <ErrorNote text={error} />
    {row.superseded_by && <p className="ops-callout">{t("This workload has had another problem since.")} <button type="button" className="ui-button" onClick={() => onOpen(row.superseded_by!)}>{t("Open the newer incident")}</button></p>}
    {row.previous_incident && <p className="ops-subtle">{t("This workload had another problem before, now closed.")} <button type="button" className="ui-button" onClick={() => onOpen(row.previous_incident!)}>{t("Open the earlier incident")}</button></p>}
    {resolved && row.resolution && <p className="ops-callout"><b>{t("Resolution")}:</b> {row.resolution}, {row.resolved_by}</p>}
    {resolved && !row.resolution && <p className="ops-callout">{t("Closed automatically after the workload stayed healthy.")}</p>}
    <div className="ops-tabs ops-detail-tabs" role="group" aria-label={t("Incident views")}>{TABS.map(name =>
      <button key={name} className={tab === name ? "active" : ""} aria-pressed={tab === name} onClick={() => openTab(name)}>{t(name)}</button>)}</div>

    {tab === "Diagnosis" && <div className="ui-sections">
      {story?.related.origin && <section className="change"><h3>{t("Fix {name} first", { name: story.related.origin.name })}</h3>
        <p>{t(`follows:${story.related.origin.how}`, { name: story.related.origin.name, via: story.related.origin.via ?? "" })} {t("No separate message is sent for this incident while {name} is open.", { name: story.related.origin.name })}</p>
        <button className="ui-button" onClick={() => onOpen(story.related.origin!.id)}>{t("Open {name}", { name: story.related.origin.name })}</button></section>}
      {analyzing && <p className="ops-callout" role="status">{t("AI is reading the evidence. This usually takes under a minute.")}</p>}
      {!analyzing && row.analysis_status === "failed" && <p className="ops-callout">{t("The last AI analysis failed.")} {row.analysis_error && t(`error:${row.analysis_error}`)}</p>}
      {row.plan && <AiPlan plan={row.plan} evidence={row.evidence} />}
      <RuleDiagnosis diagnosis={row.diagnosis} secondary={!!row.plan && !row.plan.rejected} />
      {operator && !resolved && !story?.related.origin && <IncidentChange key={row.id + row.analysis_status} incident={row} requested={!!story?.change} onProposed={() => { void reloadStory(); }} />}
      <SeenBefore key={`seen-${row.id}-${!!story?.lesson_draft}`} incident={row} me={me} draft={story?.lesson_draft} />
      {story && <LookFacts looks={story.looks} />}
      <Suspects id={row.id} />
      <FailedRequests key={`traces-${row.id}`} id={row.id} />
      <UsageAround key={`usage-${row.id}`} incident={row} />
      <Checks diagnosis={row.diagnosis} />
      {operator && <AskAi incidentId={row.id} />}
      <p className="ops-subtle"><a href={`/logs?${new URLSearchParams({ namespace: row.namespace, workload: `${row.workload.kind}/${row.workload.name}` })}`}>{t("Stored error logs of this workload")}</a></p>
    </div>}
    {tab === "Evidence" && <EvidenceView evidence={row.evidence} />}
    {tab === "Timeline & notes" && <>
      {operator && <form className="ui-form" onSubmit={e => { e.preventDefault(); void change("note", { text }); }}>
        <label>{t("Add a note")}<textarea required maxLength={2000} rows={2} value={text} onChange={e => setText(e.target.value)} /></label>
        <button className="ui-button" disabled={!!busy || !text.trim()}>{t("Save note")}</button></form>}
      <ol className="explorer-timeline">{[...row.timeline.filter(e => e.kind !== "note_added").map(e => ({ at: e.at, key: e.id, text: entryText(e), note: "" })),
        ...(row.notes ?? []).map(n => ({ at: n.at, key: n.at + n.actor, text: n.actor, note: n.text }))].sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
        .map(e => <li key={e.key}><small>{when(e.at)}</small><h3>{e.text}</h3>{e.note && <p className="ops-copy incident-rca-text">{e.note}</p>}</li>)}</ol>
      {row.timeline_omitted > 0 && <p className="ops-subtle">{t("{n} intermediate events are not shown.", { n: row.timeline_omitted })}</p>}
    </>}
    {tab === "AI history" && (attempts === null ? <p role="status">{t("Loading…")}</p> : !attempts.length ? <p className="ops-copy">{t("AI has not analyzed this incident yet.")}</p>
      : attempts.map(a => <details key={a.id} className="ui-attempt"><summary>{when(a.at)}, {a.status === "complete" ? t("Complete") : t("Failed")}, {a.model ?? "—"}</summary>
        <p className="ops-subtle">{a.actor}, {duration(a.duration_ms / 1000)}, {a.input_tokens ?? 0} / {a.output_tokens ?? 0} token, ${(a.cost_usd ?? 0).toFixed(4)}, {t("Evidence")} {a.evidence_hash.slice(0, 12)}</p>
        {a.error && <p>{t(`error:${a.error}`)}</p>}{a.plan && <AiPlan plan={a.plan} />}</details>))}
    <p className="ops-subtle"><a href={incidentHref({ cluster: row.cluster_id, namespace: row.namespace }, row.id)}>{t("Link to this incident")}</a></p>
  </section>;
}
