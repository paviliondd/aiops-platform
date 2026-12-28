"use client";
import { useEffect, useState } from "react";
import { postJson } from "../../lib/auth";
import { getLang, pick, t, when } from "../../lib/i18n";
import { CATEGORIES, type Match, type Reason, type Similar } from "../../lib/lessons";
import { atLeast, type Me } from "../../lib/useMe";
import { describe, type Draft } from "../../lib/story";
import type { Usage } from "../../lib/usage";
import { UsageCharts } from "../Chart";
import { ErrorNote, useLoad, useRun } from "../shared";
import type { Incident } from "./Detail";

function reasonText(r: Reason): string {
  return r.kind === "shared_words" ? t("The errors share the words: {words}", { words: (r.words ?? []).join(", ") }) : t(`why:${r.kind}`);
}

function SeenRow({ match, incidentId, operator, onVoted }: { match: Match; incidentId: string; operator: boolean; onVoted: () => void }) {
  const { busy, error, run } = useRun(), { lesson } = match;
  const vote = (useful: boolean) => run("vote", async () => { await postJson(`/api/lessons/${lesson.id}/vote`, { incident_id: incidentId, useful }); onVoted(); });
  return <li>
    <h4>{lesson.root_cause}</h4>
    <p className="ops-copy"><b>{t("What fixed it")}:</b> {lesson.fix}</p>
    {lesson.came_back > 0 && <p><span className="ops-warning"><span aria-hidden="true">● </span>{t("The problem came back after this fix, so look for a deeper cause.")}</span></p>}
    <p className="ops-subtle">{match.strong ? t("Very similar") : t("Partly similar")} ({Math.round(match.score * 100)}%). {lesson.workload ? `${lesson.workload.split("/")[1]}, ` : ""}{when(lesson.at)}{lesson.confirmed_by && `, ${t("confirmed by {name}", { name: lesson.confirmed_by })}`}</p>
    <details><summary>{t("Why it was chosen")}</summary><ul className="ui-facts">{match.why.map(r => <li key={r.kind}>{reasonText(r)}</li>)}</ul></details>
    {operator && <div className="ui-chips" role="group" aria-label={t("Did this help?")}><small>{t("Did this help?")}</small>
      <button disabled={!!busy} aria-pressed={match.my_vote === true} onClick={() => vote(true)}>{t("Yes")}</button>
      <button disabled={!!busy} aria-pressed={match.my_vote === false} onClick={() => vote(false)}>{t("No")}</button></div>}
    <ErrorNote text={error} />
  </li>;
}

function ConfirmForm({ incident, seen, draft, me, onSaved }: { incident: Incident; seen: Similar; draft?: Draft | null; me: Me; onSaved: () => void }) {
  const own = seen.lesson, plan = incident.plan, finding = incident.diagnosis?.findings?.[0];
  const [cause, setCause] = useState(own?.root_cause ?? pick(draft?.root_cause)), [fix, setFix] = useState(own?.fix ?? incident.resolution ?? (draft?.action ? describe(draft.action) : ""));
  const [category, setCategory] = useState(own?.category ?? draft?.category ?? plan?.category ?? finding?.category ?? "unknown");
  const [verdict, setVerdict] = useState(""), [shared, setShared] = useState(own?.shared ?? false), { busy, error, run } = useRun();
  return <form className="ui-form" onSubmit={e => { e.preventDefault(); void run("save", async () => {
    await postJson(`/api/incidents/${incident.id}/lesson`, { root_cause: cause, fix, category, ai_verdict: verdict || null, shared, language: getLang() });
    onSaved();
  }); }}>
    <label>{t("What was the real cause?")}<textarea required minLength={5} maxLength={2000} rows={3} value={cause} onChange={e => setCause(e.target.value)} />
      <small>{t("Write what you found, in your own words. Do not paste passwords or keys.")}</small></label>
    <label>{t("What fixed it?")}<textarea required minLength={5} maxLength={2000} rows={3} value={fix} onChange={e => setFix(e.target.value)} /></label>
    <div className="ui-pair">
      <label>{t("Kind of problem")}<select value={category} onChange={e => setCategory(e.target.value)}>{CATEGORIES.map(c => <option key={c} value={c}>{t(`category:${c}`)}</option>)}</select></label>
      {plan && <label>{t("Did the AI find the cause?")}<select value={verdict} onChange={e => setVerdict(e.target.value)}>
        <option value="">{t("Not sure")}</option><option value="right">{t("Yes")}</option><option value="wrong">{t("No")}</option></select></label>}
    </div>
    {atLeast(me.role, "approver") && <label className="ui-check"><input type="checkbox" checked={shared} onChange={e => setShared(e.target.checked)} />{t("Everyone may use this lesson, also in other namespaces")}</label>}
    <ErrorNote text={error} />
    <button className="ops-button" disabled={!!busy}>{busy ? t("Saving…") : t("Save lesson")}</button>
  </form>;
}

/** What people learned from earlier incidents like this one. Works without an AI provider. */
export function SeenBefore({ incident, me, draft }: { incident: Incident; me: Me; draft?: Draft | null }) {
  const { data, error, reload } = useLoad<Similar>(`/api/incidents/${incident.id}/similar`, 120), [open, setOpen] = useState(false);
  const operator = atLeast(me.role, "operator"), resolved = incident.status === "resolved";
  useEffect(() => { void reload(); }, [reload, incident.status, incident.evidence_hash]);
  if (!data) return error ? <ErrorNote text={error} /> : null;
  if (!data.items.length && !data.lesson && !operator) return null;
  return <div className="ui-seen">
    {data.items.length > 0 && <><h3>{t("Seen before")}</h3>
      {data.ai_skipped && <p className="ops-callout">{t("A person already explained this problem, so the automatic AI analysis was skipped to save cost. You can still ask for one.")}</p>}
      <ul className="ui-lessons">{data.items.map(m => <SeenRow key={m.lesson.id} match={m} incidentId={incident.id} operator={operator} onVoted={reload} />)}</ul></>}
    {data.lesson && !open && <><h3>{t("Confirmed cause")}</h3><p className="ops-copy">{data.lesson.root_cause}</p><p className="ops-copy"><b>{t("What fixed it")}:</b> {data.lesson.fix}</p></>}
    {operator && !open && <div className={!data.lesson && (resolved || draft) ? "ops-callout" : ""}>
      {!data.lesson && <p>{draft ? t("A lesson is drafted from this incident. Check it, correct it and save it.") : resolved ? t("Write down the cause while you remember it. The next similar incident will show it.") : t("Know the cause? Save it as a lesson for the next similar incident.")}</p>}
      <button className={!data.lesson && (resolved || draft) ? "ops-button" : "ui-button"} aria-expanded={false} onClick={() => setOpen(true)}>{data.lesson ? t("Correct the lesson") : draft ? t("Review the draft") : t("Confirm the cause")}</button></div>}
    {open && <><h3>{t("Confirm the cause")}</h3><ConfirmForm incident={incident} seen={data} draft={draft} me={me} onSaved={() => { setOpen(false); void reload(); }} />
      <button className="ui-button" onClick={() => setOpen(false)}>{t("Cancel")}</button></>}
  </div>;
}

/** CPU and memory of the workload around the moment the incident started. */
export function UsageAround({ incident }: { incident: Incident }) {
  const start = incident.opened_at ?? incident.first_seen, [chosen, setChosen] = useState("");
  const { data } = useLoad<Usage>(incident.cluster_id === "external" ? "" : `/api/usage/pods?${new URLSearchParams({ cluster_id: incident.cluster_id, namespace: incident.namespace,
    workload: `${incident.workload.kind}/${incident.workload.name}`, hours: "6", around: start })}`, 60);
  const pod = data?.pods.find(p => p.pod === (chosen || incident.pod)) ?? data?.pods[0];
  if (!data || !pod) return null;
  return <div><h3>{t("CPU and memory around the start")}</h3>
    {data.pods.length > 1 && <div className="ui-filters"><label>{t("Pod")}<select value={pod.pod} onChange={e => setChosen(e.target.value)}>{data.pods.map(p => <option key={p.pod}>{p.pod}</option>)}</select></label></div>}
    <UsageCharts points={pod.points} from={data.from} until={data.until} step={data.step_seconds} pod={pod} mark={{ at: start, label: t("Incident starts") }} /></div>;
}
