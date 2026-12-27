"use client";
import { useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { getLang, t } from "../../lib/i18n";
import Gate from "../Gate";
import { ErrorNote, useLoad, useRun } from "../shared";

type Channel = { type: string; enabled: boolean; configured: boolean; needs: string[]; role: "chat" | "platform" | "phone" };
type Channels = { enabled: boolean; items: Channel[]; templates: Record<string, string>; fields: string[]; default: string };
type Queue = { enabled: boolean; counts: Record<string, number>; max_attempts: number };
type Report = { enabled: boolean; hour: number; timezone: string; days: number; language: string };
type Source = { source: string; path: string; configured: boolean };

function Template({ channel, data, onSaved }: { channel: Channel; data: Channels; onSaved: () => void }) {
  const [text, setText] = useState(data.templates[channel.type] ?? ""), [preview, setPreview] = useState(""), { busy, error, run } = useRun();
  return <details><summary>{t("Message text")}{data.templates[channel.type] ? ` · ${t("customized")}` : ""}</summary>
    <form className="ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson(`/api/channels/${channel.type}/template`, { text }))) onSaved(); }}>
      <label>{t("Leave empty for the standard text. Available fields:")} <span>{data.fields.map(f => <button type="button" className="ui-link ui-field" key={f} onClick={() => setText(v => `${v}{${f}}`)}>{`{${f}}`}</button>)}</span>
        <textarea rows={5} maxLength={2000} className="ui-code" value={text} placeholder={data.default} onChange={e => setText(e.target.value)} /></label>
      <ErrorNote text={error} /><div className="ui-actions"><button className="ui-button" disabled={!!busy}>{t("Save")}</button><button type="button" className="ui-button" disabled={!!busy} onClick={() => run("preview", async () => setPreview((await postJson<{ text: string }>(`/api/channels/${channel.type}/preview`, { text })).text))}>{t("Preview")}</button></div>
      {preview && <pre className="ops-code">{preview}</pre>}</form></details>;
}

function ChannelRow({ channel, data, onSaved }: { channel: Channel; data: Channels; onSaved: () => void }) {
  const { busy, error, run } = useRun(), [result, setResult] = useState("");
  return <div className="ui-channel"><div className="ui-line"><div><strong>{t(`channel:${channel.type}`)}</strong> <small>{t(`channel-role:${channel.role}`)}</small>{channel.needs.length > 0 && <p><small>{t("Missing on the server")}: <code>{channel.needs.join(", ")}</code></small></p>}</div>
    {channel.role === "chat" && <button className="ui-button" disabled={!!busy || !data.enabled || !channel.configured} onClick={() => run("test", async () => setResult((await postJson<{ status: string }>(`/api/channels/${channel.type}/test`, {})).status))}>{busy ? t("Sending…") : t("Send a test")}</button>}</div>
    {result && <p role="status">{t(`delivery:${result}`)}</p>}<ErrorNote text={error} /><Template channel={channel} data={data} onSaved={onSaved} /></div>;
}

function ReportForm({ start, enabled }: { start: Report; enabled: boolean }) {
  const [v, setV] = useState(start), [text, setText] = useState(""), [note, setNote] = useState(""), { busy, error, run } = useRun();
  return <form className="ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson("/api/reports/schedule", v))) setNote(t("Saved.")); }}>
    <label className="ui-check"><input type="checkbox" checked={v.enabled} onChange={e => setV({ ...v, enabled: e.target.checked })} />{t("Send a summary report to the chat channels")}</label>
    <div className="ui-pair"><label>{t("How often")}<select value={v.days} onChange={e => setV({ ...v, days: Number(e.target.value) })}><option value={1}>{t("Every day")}</option><option value={7}>{t("Every Monday")}</option></select></label>
      <label>{t("At")}<select value={v.hour} onChange={e => setV({ ...v, hour: Number(e.target.value) })}>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}</select></label>
      <label>{t("Time zone")}<input required value={v.timezone} onChange={e => setV({ ...v, timezone: e.target.value })} /></label><label>{t("Language")}<select value={v.language} onChange={e => setV({ ...v, language: e.target.value })}><option value="vi">Tiếng Việt</option><option value="en">English</option></select></label></div>
    <ErrorNote text={error} />{note && <p role="status">{note}</p>}
    <div className="ui-actions"><button className="ops-button" disabled={!!busy}>{t("Save")}</button>
      <button type="button" className="ui-button" disabled={!!busy} onClick={() => run("preview", async () => setText((await getJson<{ text: string }>(`/api/reports/preview?days=${v.days}&language=${v.language}`)).text))}>{t("Preview")}</button>
      <button type="button" className="ui-button" disabled={!!busy || !enabled} onClick={() => run("send", async () => { const r = await postJson<{ results: { channel: string; status: string }[] }>("/api/reports/send", { days: v.days, language: v.language }); setNote(r.results.map(x => `${t(`channel:${x.channel}`)}: ${t(`delivery:${x.status}`)}`).join(" · ") || t("No chat channel is on.")); })}>{t("Send now")}</button></div>
    {text && <pre className="ops-code">{text}</pre>}</form>;
}

function Alerts() {
  const { data, error, reload } = useLoad<Channels>("/api/channels", 120), { data: queue } = useLoad<Queue>("/api/notifications/outbox", 30);
  const { data: report } = useLoad<Report>("/api/reports/schedule", 3600), { data: sources } = useLoad<{ items: Source[] }>("/api/integrations/webhook", 3600);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const active = data.items.filter(c => c.enabled), more = data.items.filter(c => !c.enabled), origin = typeof window === "undefined" ? "" : window.location.origin;
  return <>
    <header className="ops-heading"><div><h1>{t("Alerts & channels")}</h1><p>{t("Where alerts go, what they say, and which systems can send alerts in.")}</p></div></header>
    <ErrorNote text={error} />
    <section className="ops-panel"><h2>{t("Channels in use")}</h2>
      {active.map(c => <ChannelRow key={c.type} channel={c} data={data} onSaved={reload} />)}
      {!active.length && <p className="ops-callout">{t("No channel yet. Run ./install.sh notify on the server to add one.")}</p>}
      <details><summary>{t("{n} more channels available", { n: more.length })}</summary><ul className="ui-facts">{more.map(c => <li key={c.type}><b>{t(`channel:${c.type}`)}</b> <code>./install.sh notify --channel {c.type}</code></li>)}</ul></details>
      <p className="ops-subtle">{t("Alerts carry incident facts only, never log text. Credentials stay on the server.")} <a href="/oncall">{t("Choose who gets paged")}</a></p></section>
    {queue && <section className="ops-panel"><h2>{t("Delivery queue")}</h2><div className="ui-counts">{["pending", "sending", "sent", "failed", "unknown", "canceled"].map(s => <div key={s}><strong>{queue.counts[s] ?? 0}</strong><small>{t(`delivery:${s}`)}</small></div>)}</div>
      <p className="ops-subtle">{t("Sent means the provider accepted the message.")} <a href="/audit">{t("Open audit log ↗")}</a></p></section>}
    <section className="ops-panel"><h2>{t("Summary report")}</h2>{report && <ReportForm key={getLang()} start={report} enabled={data.enabled} />}</section>
    <section className="ops-panel"><h2>{t("Receive alerts from other systems")}</h2>
      {sources && !sources.items.some(s => s.configured) && <p className="ops-callout">{t("Run ./install.sh webhook on the server to create the access token.")}</p>}
      <ul className="ui-facts">{sources?.items.map(s => <li key={s.source}><b>{t(`source-name:${s.source}`)}</b> <code>{origin}{s.path}</code>{!s.configured && <small> · {t("not configured")}</small>}</li>)}<li><b>Alertmanager</b> <code>{origin}/api/integrations/alertmanager/webhook</code></li></ul>
      <p className="ops-subtle">{t("Alerts that name a watched namespace and workload join its incident. Others are kept under the external scope.")}</p></section>
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="admin">{() => <Alerts />}</Gate></main>; }
