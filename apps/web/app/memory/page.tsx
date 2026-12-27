"use client";
import { useState } from "react";
import { apiRequest, postJson } from "../../lib/auth";
import { incidentHref } from "../../lib/scope-link";
import { t, when } from "../../lib/i18n";
import { ENOUGH, type Lesson, type Lessons, type Rate } from "../../lib/lessons";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, useLoad, useRun } from "../shared";

function Measure({ title, rate, help }: { title: string; rate: Rate; help: string }) {
  return <div><small>{title}</small><strong>{rate.rate === null ? "—" : rate.measured < ENOUGH ? `${rate.right}/${rate.measured}` : `${Math.round(rate.rate * 100)}%`}</strong>
    <small>{rate.rate === null ? t("No data yet") : rate.measured < ENOUGH ? t("Too few cases to judge") : t("{right} of {n} cases", { right: rate.right, n: rate.measured })}</small><p className="ops-subtle">{help}</p></div>;
}

function Settings({ data, onSaved }: { data: Lessons; onSaved: () => void }) {
  const { busy, error, run } = useRun(), [note, setNote] = useState("");
  const save = (change: Partial<Lessons["settings"]>) => run("settings", async () => { await postJson("/api/memory/settings", { ...data.settings, ...change }); onSaved(); });
  const download = () => run("export", async () => {
    setNote("");
    const answer = await apiRequest("/api/memory/training-set");
    if (!answer.ok) throw new Error(t("Could not create the file."));
    const text = await answer.text(), count = text.split("\n").filter(Boolean).length;
    if (!count) { setNote(t("There is nothing to export yet. Confirm some causes in your own words first.")); return; }
    const url = URL.createObjectURL(new Blob([text], { type: "application/x-ndjson" })), a = document.createElement("a");
    a.href = url; a.download = "aiops-training-set.jsonl"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNote(t("{n} examples exported. Read the file before you use it: it contains masked logs of your systems.", { n: count }));
  });
  return <section className="ops-panel"><h2>{t("How lessons are used")}</h2>
    <label className="ui-check"><input type="checkbox" checked={data.settings.use_in_ai} disabled={!!busy} onChange={e => save({ use_in_ai: e.target.checked })} />{t("Give the closest lessons to the AI as hints")}</label>
    <label className="ui-check"><input type="checkbox" checked={data.settings.reuse_known} disabled={!!busy} onChange={e => save({ reuse_known: e.target.checked })} />{t("Skip the automatic AI analysis when the same problem was already explained")}</label>
    <h3>{t("Train your own model")}</h3>
    <p className="ops-copy">{t("Export confirmed lessons as chat examples to fine-tune a small open model that you run yourself. Text written by an AI is left out. A few hundred lessons are a sensible start.")}</p>
    <button className="ui-button" disabled={!!busy} onClick={download}>{busy === "export" ? t("Preparing…") : t("Export training file")}</button>
    {note && <p role="status">{note}</p>}<ErrorNote text={error} /></section>;
}

function LessonRow({ lesson: l, me, onChanged }: { lesson: Lesson; me: Me; onChanged: () => void }) {
  const { busy, error, run } = useRun(), [asking, setAsking] = useState(false), own = l.namespace !== null;
  const state = (change: object) => run("state", async () => { await postJson(`/api/lessons/${l.id}/state`, { enabled: l.enabled, shared: l.shared, ...change }); onChanged(); });
  return <li className={l.enabled ? "" : "ui-off"}>
    <h3>{l.root_cause}</h3>
    <p className="ops-copy"><b>{t("What fixed it")}:</b> {l.fix}</p>
    <p className="ops-subtle">{t(`category:${l.category}`)}. {l.workload ? `${l.workload.split("/")[1]} (${l.namespace}), ` : `${t("from another namespace")}, `}{when(l.at)}{l.confirmed_by && `, ${t("confirmed by {name}", { name: l.confirmed_by })}`}{l.shared && `, ${t("shared with everyone")}`}{!l.enabled && `, ${t("turned off")}`}</p>
    {l.came_back > 0 && <p><span className="ops-warning"><span aria-hidden="true">● </span>{t("The problem came back after this fix, so look for a deeper cause.")}</span></p>}
    {l.helped + l.not_helped > 0 && <p className="ops-subtle">{t("Helped {yes} times, did not help {no} times", { yes: l.helped, no: l.not_helped })}</p>}
    <div className="ui-actions">
      {own && l.incident_id && <a href={incidentHref({ cluster: l.cluster_id!, namespace: l.namespace! }, l.incident_id)}>{t("Open the incident")}</a>}
      {own && atLeast(me.role, "approver") && <><button className="ui-button" disabled={!!busy} onClick={() => state({ enabled: !l.enabled })}>{l.enabled ? t("Turn off") : t("Turn on")}</button>
        <button className="ui-button" disabled={!!busy} onClick={() => state({ shared: !l.shared })}>{l.shared ? t("Stop sharing") : t("Share with everyone")}</button></>}
      {own && atLeast(me.role, "admin") && (asking ? <><button className="ui-button" disabled={!!busy} onClick={() => run("delete", async () => { await postJson(`/api/lessons/${l.id}/delete`); onChanged(); })}>{t("Yes, delete it")}</button>
        <button className="ui-button" onClick={() => setAsking(false)}>{t("Cancel")}</button></> : <button className="ui-button" onClick={() => setAsking(true)}>{t("Delete")}</button>)}
    </div><ErrorNote text={error} /></li>;
}

function View({ me }: { me: Me }) {
  const [typed, setTyped] = useState(""), [query, setQuery] = useState("");
  const { data, error, reload } = useLoad<Lessons>(`/api/lessons?${new URLSearchParams({ q: query, limit: "100" })}`, 120);
  return <>
    <header className="ops-heading"><div><h1>{t("Lessons learned")}</h1><p>{t("Causes and fixes that people confirmed. Similar incidents show them, and the AI uses them as hints.")}</p></div></header>
    <ErrorNote text={error} />
    {!data ? !error && <p role="status">{t("Loading…")}</p> : <>
      {data.total > 0 && <section className="ops-panel"><h2>{t("How often was each source right?")}</h2>
        <div className="ui-counts ui-measures">
          <Measure title={t("Built-in rules")} rate={data.quality.rules} help={t("The rule named the same kind of problem as the confirmed cause.")} />
          <Measure title={t("AI analysis")} rate={data.quality.ai} help={t("A person said the AI found the cause.")} />
          <Measure title={t("Lessons")} rate={data.quality.memory} help={t("The closest older lesson had the same kind of problem. It was found for {covered} of {n} incidents.", { covered: data.quality.memory.covered, n: data.quality.memory.replayed })} />
          <Measure title={t("Feedback")} rate={data.quality.votes} help={t("People said a suggested lesson helped.")} />
        </div></section>}
      <section className="ops-panel"><div className="ops-panel-title"><h2>{t("Lessons")}</h2><span>{data.matched}</span></div>
        {data.total > 0 && <form className="ui-filters" onSubmit={e => { e.preventDefault(); setQuery(typed); }}><label className="ui-grow">{t("Search")}<input type="search" name="q" autoComplete="off" maxLength={200} value={typed}
          onChange={e => { setTyped(e.target.value); if (!e.target.value) setQuery(""); }} /></label><button className="ui-button">{t("Search")}</button></form>}
        {data.total === 0 ? <Empty title={t("No lessons yet")}>{t("Open an incident you have solved and choose “Confirm the cause”. The next similar incident will show it.")} <a href="/incidents">{t("Open incidents")}</a></Empty>
          : !data.items.length ? <Empty title={t("Nothing matches these filters.")} /> : <ul className="ui-lessons">{data.items.map(l => <LessonRow key={l.id} lesson={l} me={me} onChanged={reload} />)}</ul>}
        {data.matched > data.items.length && <p className="ops-subtle">{t("Showing the newest {n}. Search to find older ones.", { n: data.items.length })}</p>}
      </section>
      {atLeast(me.role, "admin") && <Settings data={data} onSaved={reload} />}
    </>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <View me={me} />}</Gate></main>; }
