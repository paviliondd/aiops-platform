"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { t } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Ago, Empty, ErrorNote, useLoad, useRun } from "../shared";

type Settings = { mode: string; known_after: number; spike_z: number; spike_min: number; new_min: number; grace_minutes: number };
type Detection = { id: string; pattern_id: string; cluster_id: string; namespace: string; workload: string; verdict: string; mode: string; recent: number; usual: number | null; score: number | null; sightings: number; peak: number; last_at: string; template: string };
type Data = { settings: Settings; detections: Detection[]; patterns: { total: number; sampled: number; known: number } };
const FIELDS: [Exclude<keyof Settings, "mode">, string, number, number, number][] = [["new_min", "Lines before a new error is reported", 1, 1000, 1], ["known_after", "Times seen before an error counts as usual", 5, 100000, 1],
  ["spike_min", "Lines in 10 minutes before a jump is reported", 2, 10000, 1], ["spike_z", "How far above usual, in deviations", 1.5, 20, 0.5], ["grace_minutes", "Minutes to only learn from a new workload", 0, 10080, 5]];

function Learning({ me }: { me: Me }) {
  const { data, error, reload } = useLoad<Data>("/api/agent", 60), { busy, error: failed, run } = useRun(), [draft, setDraft] = useState<Settings | null>(null);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const v = draft ?? data.settings, admin = atLeast(me.role, "admin");
  const save = (next: Settings) => run("save", async () => { await postJson("/api/agent/settings", next); setDraft(null); await reload(); });
  return <>
    <header className="ops-heading"><div><h1>{t("Error detection")}</h1><p>{t("Learns which errors are usual for each service, then reports new ones and sudden jumps.")}</p></div></header>
    <ErrorNote text={error || failed} />
    <section className="ops-panel"><h2>{t("Mode")}</h2><div className="ui-modes">{["training", "shadow", "detect"].map(m => <label key={m} className={v.mode === m ? "active" : ""}><input type="radio" name="mode" disabled={!admin || !!busy} checked={v.mode === m} onChange={() => save({ ...data.settings, mode: m })} /><strong>{t(`mode:${m}`)}</strong><span>{t(`mode-help:${m}`)}</span></label>)}</div>
      <p className="ops-subtle">{t("{known} of {n} error patterns are usual by now.", { known: data.patterns.known, n: data.patterns.sampled })}</p></section>
    <section className="ops-panel"><h2>{data.settings.mode === "detect" ? t("Reported recently") : t("Would have been reported")}</h2>
      {data.detections.map(d => <div className="ui-line ui-line-top" key={d.id}><div><strong>{d.workload.split("/")[1]}</strong> <small>{d.namespace} · {t(`verdict:${d.verdict}`)} · <Ago at={d.last_at} /></small>
        <a className="ui-row" href={`/logs?pattern=${d.pattern_id}`}><code>{d.template}</code></a>
        <small>{d.verdict === "spike" ? t("{n} lines in 10 minutes, usually {usual}", { n: d.peak, usual: d.usual ?? 0 }) : t("{n} lines in 10 minutes, never seen before", { n: d.peak })}</small></div>
        {atLeast(me.role, "operator") && d.verdict === "new" && <button className="ui-button" disabled={!!busy} onClick={() => run(d.id, async () => { await postJson(`/api/error-logs/${d.pattern_id}/learning`, { decision: "known" }); await reload(); })}>{t("This is usual")}</button>}</div>)}
      {!data.detections.length && <Empty title={t("Nothing unusual so far.")}>{data.settings.mode === "training" ? t("Training mode only learns.") : t("New errors and jumps appear here within a minute.")}</Empty>}</section>
    {admin && <details className="ops-panel"><summary><strong>{t("Sensitivity")}</strong></summary><form className="ui-form" onSubmit={e => { e.preventDefault(); void save(v); }}>
      {FIELDS.map(([key, label, min, max, step]) => <label key={key}>{t(label)}<input type="number" required min={min} max={max} step={step} value={v[key]} onChange={e => setDraft({ ...v, [key]: Number(e.target.value) })} /></label>)}
      <button className="ops-button" disabled={!!busy || !draft}>{t("Save")}</button></form></details>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Learning me={me} />}</Gate></main>; }
