"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { locale, t, when } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, useLoad, useRun } from "../shared";

type Duty = { username: string; start: string; end: string; override?: boolean; replaces?: string };
type Override = { id: string; username: string; start: string; end: string };
type Schedule = { id: string; name: string; timezone: string; members: string[]; shift_days: number; handover: string; start_date: string; overrides: Override[] };
type Shown = Schedule & { now: Duty; upcoming: Duty[] };
type Step = { after_minutes: number; kind: "schedule" | "user" | "platform"; target: string };
type Policy = { enabled: boolean; severities: string[]; steps: Step[]; assign: boolean };
type Details = { telegram_chat_id: string; email: string; phone: string };
type Contact = { username: string; kinds: string[]; details: Details | null };
type Data = { accounts: string[] | null; schedules: Shown[]; policy: Policy; contacts: Contact[]; delivery: { enabled: boolean; telegram: boolean; email: boolean; phone: boolean; platforms: string[] } };

const day = (iso: string) => new Date(iso).toLocaleString(locale(), { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** One person: picked from the accounts when AIOps keeps them, typed when another system does. */
function Person({ accounts, value, onChange }: { accounts: string[] | null; value: string; onChange: (name: string) => void }) {
  if (!accounts) return <input required maxLength={64} value={value} placeholder={t("Username")} onChange={e => onChange(e.target.value)} />;
  return <select required value={value} onChange={e => onChange(e.target.value)}><option value="">—</option>{value && !accounts.includes(value) && <option value={value}>{value}</option>}{accounts.map(a => <option key={a}>{a}</option>)}</select>;
}

/** The people of a schedule in turn order. */
function Turns({ accounts, people, onChange }: { accounts: string[]; people: string[]; onChange: (people: string[]) => void }) {
  const left = accounts.filter(a => !people.includes(a));
  return <><fieldset className="choices"><legend>{t("Who takes turns, in this order")}</legend>
    {people.map((name, i) => <div className="ui-line" key={name}><div><b>{i + 1}. {name}</b>{!accounts.includes(name) && <p className="ui-warn">{t("This account does not exist or is turned off.")}</p>}</div>
      <div className="ui-actions">{i > 0 && <button type="button" className="ui-link" aria-label={t("Move {name} up", { name })} onClick={() => onChange([...people.slice(0, i - 1), name, people[i - 1], ...people.slice(i + 1)])}>{t("Move up")}</button>}
        <button type="button" className="ui-link" aria-label={t("Remove {name}", { name })} onClick={() => onChange(people.filter(p => p !== name))}>{t("Remove")}</button></div></div>)}</fieldset>
    {left.length > 0 && <label>{t("Add a person")}<select value="" onChange={e => { if (e.target.value) onChange([...people, e.target.value]); }}><option value="">—</option>{left.map(a => <option key={a}>{a}</option>)}</select></label>}</>;
}

function ScheduleForm({ accounts, start, onDone }: { accounts: string[] | null; start: Schedule | null; onDone: (saved: boolean) => void }) {
  const { busy, error, run } = useRun();
  const [v, setV] = useState(start ? { ...start, people: start.members.join("\n") } : { id: "", name: "", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC", people: "", shift_days: 7, handover: "09:00", start_date: new Date().toISOString().slice(0, 10), overrides: [] as Override[], members: [] as string[] });
  const id = start?.id ?? (v.name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48).replace(/-+$/, "") || "schedule");
  return <form className="ops-panel ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); const { people, ...rest } = v;
    if (await run("save", () => postJson("/api/oncall/schedules", { id, name: rest.name, timezone: rest.timezone, shift_days: rest.shift_days, handover: rest.handover, start_date: rest.start_date, overrides: rest.overrides, members: people.split(/[\s,]+/).filter(Boolean) }))) onDone(true); }}>
    <h2>{start ? t("Change schedule") : t("New schedule")}</h2>
    <label>{t("Name")}<input required maxLength={80} value={v.name} onChange={e => setV({ ...v, name: e.target.value })} /></label>
    {accounts ? <Turns accounts={accounts} people={v.people.split(/[\s,]+/).filter(Boolean)} onChange={people => setV({ ...v, people: people.join("\n") })} />
      : <label>{t("Usernames in turn order, one per line")}<textarea required rows={4} value={v.people} onChange={e => setV({ ...v, people: e.target.value })} /></label>}
    <div className="ui-pair"><label>{t("Shift length")}<select value={v.shift_days} onChange={e => setV({ ...v, shift_days: Number(e.target.value) })}><option value={1}>{t("1 day")}</option><option value={7}>{t("1 week")}</option><option value={14}>{t("2 weeks")}</option></select></label>
      <label>{t("Hand-over time")}<input type="time" required value={v.handover} onChange={e => setV({ ...v, handover: e.target.value })} /></label>
      <label>{t("First shift starts")}<input type="date" required value={v.start_date} onChange={e => setV({ ...v, start_date: e.target.value })} /></label>
      <label>{t("Time zone")}<input required list="zones" value={v.timezone} onChange={e => setV({ ...v, timezone: e.target.value })} /><datalist id="zones">{["Asia/Ho_Chi_Minh", "Asia/Singapore", "Asia/Tokyo", "Europe/London", "Europe/Berlin", "America/New_York", "UTC"].map(z => <option key={z} value={z} />)}</datalist></label></div>
    <ErrorNote text={error} /><div className="ui-actions"><button className="ops-button" disabled={!!busy || !v.people.trim()}>{t("Save")}</button><button type="button" className="ui-button" onClick={() => onDone(false)}>{t("Cancel")}</button></div></form>;
}

function Swap({ accounts, schedule, onSaved }: { accounts: string[] | null; schedule: Shown; onSaved: () => void }) {
  const { busy, error, run } = useRun(), [who, setWho] = useState(""), [from, setFrom] = useState(""), [to, setTo] = useState("");
  return <details><summary>{t("Someone covers a shift")}</summary><form className="ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson(`/api/oncall/schedules/${schedule.id}/overrides`, { username: who.trim(), start: new Date(from).toISOString(), end: new Date(to).toISOString() }))) { setWho(""); onSaved(); } }}>
    <div className="ui-pair"><label>{t("Username")}<Person accounts={accounts} value={who} onChange={setWho} /></label><label>{t("From")}<input type="datetime-local" required value={from} onChange={e => setFrom(e.target.value)} /></label><label>{t("To")}<input type="datetime-local" required value={to} onChange={e => setTo(e.target.value)} /></label></div>
    <ErrorNote text={error} /><button className="ui-button" disabled={!!busy}>{t("Save")}</button></form></details>;
}

function PolicyForm({ data, onSaved }: { data: Data; onSaved: () => void }) {
  const { busy, error, run } = useRun(), [v, setV] = useState(data.policy);
  const step = (i: number, part: Partial<Step>) => setV({ ...v, steps: v.steps.map((s, n) => n === i ? { ...s, ...part } : s) });
  const first = (kind: Step["kind"]) => kind === "schedule" ? data.schedules[0]?.id ?? "" : kind === "platform" ? data.delivery.platforms[0] ?? "pagerduty" : "";
  return <form className="ui-form ui-form-wide" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson("/api/oncall/policy", v))) onSaved(); }}>
    <label className="ui-check"><input type="checkbox" checked={v.enabled} onChange={e => setV({ ...v, enabled: e.target.checked })} />{t("Page people about new incidents")}</label>
    <label>{t("For")}<select value={v.severities.join(",")} onChange={e => setV({ ...v, severities: e.target.value.split(",") })}><option value="critical">{t("critical incidents only")}</option><option value="critical,warning">{t("critical incidents and warnings")}</option></select></label>
    {v.steps.map((s, i) => <div className="ui-step" key={i}><b>{i + 1}</b><label>{t("After (minutes)")}<input type="number" min={0} max={1440} value={s.after_minutes} onChange={e => step(i, { after_minutes: Number(e.target.value) })} /></label>
      <label>{t("Notify")}<select value={s.kind} onChange={e => { const kind = e.target.value as Step["kind"]; step(i, { kind, target: first(kind) }); }}><option value="schedule">{t("whoever is on call")}</option><option value="user">{t("one person")}</option><option value="platform">{t("another on-call tool")}</option></select></label>
      <label>{t("Who")}{s.kind === "schedule" ? <select required value={s.target} onChange={e => step(i, { target: e.target.value })}><option value="">—</option>{data.schedules.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
        : s.kind === "platform" ? <select value={s.target} onChange={e => step(i, { target: e.target.value })}>{["pagerduty", "incidentio", "servicenow"].map(p => <option key={p} value={p}>{t(`channel:${p}`)}{data.delivery.platforms.includes(p) ? "" : ` (${t("not configured")})`}</option>)}</select>
        : <Person accounts={data.accounts} value={s.target} onChange={target => step(i, { target })} />}</label>
      <button type="button" className="ui-link" onClick={() => setV({ ...v, steps: v.steps.filter((_, n) => n !== i) })}>{t("Remove")}</button></div>)}
    <button type="button" className="ui-button" disabled={v.steps.length >= 10} onClick={() => setV({ ...v, steps: [...v.steps, { after_minutes: v.steps.length ? v.steps[v.steps.length - 1].after_minutes + 10 : 0, kind: data.schedules.length ? "schedule" : "user", target: data.schedules[0]?.id ?? "" }] })}>{t("Add a step")}</button>
    <label className="ui-check"><input type="checkbox" checked={v.assign} onChange={e => setV({ ...v, assign: e.target.checked })} />{t("Assign the incident to the first person paged")}</label>
    <p className="ops-subtle">{t("Paging stops as soon as someone takes or resolves the incident.")}</p>
    <ErrorNote text={error} /><button className="ops-button" disabled={!!busy}>{t("Save")}</button></form>;
}

function ContactForm({ contact, delivery, onSaved }: { contact: Contact; delivery: Data["delivery"]; onSaved: () => void }) {
  const { busy, error, run } = useRun(), [v, setV] = useState<Details>({ telegram_chat_id: contact.details?.telegram_chat_id ?? "", email: contact.details?.email ?? "", phone: contact.details?.phone ?? "" }), [result, setResult] = useState("");
  return <form className="ui-form" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson(`/api/oncall/contacts/${encodeURIComponent(contact.username)}`, v))) { setResult(t("Saved.")); onSaved(); } }}>
    <label>Telegram chat ID<input inputMode="numeric" pattern="-?[0-9]{1,20}" value={v.telegram_chat_id} onChange={e => setV({ ...v, telegram_chat_id: e.target.value.trim() })} /><small>{delivery.telegram ? t("Start a chat with the alert bot first, or it cannot write to you.") : t("The server has no Telegram bot yet.")}</small></label>
    <label>Email<input type="email" value={v.email} onChange={e => setV({ ...v, email: e.target.value.trim() })} />{!delivery.email && <small>{t("The server has no email account yet.")}</small>}</label>
    <label>{t("Phone, with country code")}<input type="tel" pattern="\+[1-9][0-9]{7,14}" placeholder="+84…" value={v.phone} onChange={e => setV({ ...v, phone: e.target.value.trim() })} />{!delivery.phone && <small>{t("Calls need a Twilio account on the server.")}</small>}</label>
    <ErrorNote text={error} />{result && <p role="status">{result}</p>}
    <div className="ui-actions"><button className="ops-button" disabled={!!busy}>{t("Save")}</button><button type="button" className="ui-button" disabled={!!busy || !delivery.enabled} onClick={() => run("test", async () => { const r = await postJson<{ results: { kind: string; status: string }[] }>(`/api/oncall/contacts/${encodeURIComponent(contact.username)}/test`, {}); setResult(r.results.map(x => `${t(`contact:${x.kind}`)}: ${t(`delivery:${x.status}`)}`).join(", ") || t("Nothing to test yet.")); })}>{t("Send me a test")}</button></div></form>;
}

function OnCall({ me }: { me: Me }) {
  const { data, error, reload } = useLoad<Data>("/api/oncall", 60), { busy, error: failed, run } = useRun(), admin = atLeast(me.role, "admin"), [edit, setEdit] = useState<Schedule | "new" | null>(null);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const mine = data.contacts.find(c => c.username === me.username), duty = new Set(data.schedules.flatMap(s => s.members));
  const unreachable = data.contacts.filter(c => duty.has(c.username) && !c.kinds.length).map(c => c.username);
  return <>
    <header className="ops-heading"><div><h1>{data.schedules.length ? t("On call now: {names}", { names: [...new Set(data.schedules.map(s => s.now.username))].join(", ") }) : t("On-call")}</h1><p>{t("Who gets paged, and who is next when nobody answers.")}</p></div>
      {admin && <button className="ops-button" onClick={() => setEdit("new")}>{t("New schedule")}</button>}</header>
    <ErrorNote text={error || failed} />
    {!data.delivery.enabled && <p className="ops-callout">{t("No channel is on, so nobody can be paged.")} <a href="/connections">{t("Connect one")}</a></p>}
    {unreachable.length > 0 && <p className="ops-callout">{t("No contact details for: {names}. They cannot be paged.", { names: unreachable.join(", ") })}</p>}
    {edit && <ScheduleForm accounts={data.accounts} key={edit === "new" ? "new" : edit.id} start={edit === "new" ? null : edit} onDone={saved => { setEdit(null); if (saved) void reload(); }} />}
    {data.schedules.map(s => <section className="ops-panel" key={s.id}><h2>{s.name}</h2>
      <p><strong>{s.now.username}</strong> {t("until {time}", { time: day(s.now.end) })}{s.now.override && <small>, {t("covering for {name}", { name: s.now.replaces ?? "" })}</small>}</p>
      <ol className="ui-shifts">{s.upcoming.map((u, i) => <li key={u.start} aria-current={i === 0 ? "true" : undefined}><b>{u.username}</b><small>{day(u.start)}</small></li>)}</ol>
      {s.overrides.filter(o => Date.parse(o.end) > Date.now()).map(o => <div className="ui-line" key={o.id}><small>{t("{name} covers from {from} to {to}", { name: o.username, from: when(o.start), to: when(o.end) })}</small>{atLeast(me.role, "operator") && <button className="ui-link" disabled={!!busy} onClick={() => run("remove", async () => { await postJson(`/api/oncall/schedules/${s.id}/overrides/${o.id}/delete`, {}); await reload(); })}>{t("Remove")}</button>}</div>)}
      <p className="ops-subtle">{t("Hand-over at {time}, {zone}", { time: s.handover, zone: s.timezone })}</p>
      {atLeast(me.role, "operator") && <Swap accounts={data.accounts} schedule={s} onSaved={reload} />}
      {admin && <div className="ui-actions"><button className="ui-button" onClick={() => setEdit(s)}>{t("Change")}</button><button className="ui-button" disabled={!!busy} onClick={() => { if (window.confirm(t("Delete the schedule {name}?", { name: s.name }))) void run("delete", async () => { await postJson(`/api/oncall/schedules/${s.id}/delete`, {}); await reload(); }); }}>{t("Delete")}</button></div>}</section>)}
    {!data.schedules.length && !edit && <section className="ops-panel"><Empty title={t("No schedule yet.")}>{admin ? t("Create one, then choose who is paged first.") : t("An administrator can create one.")}</Empty></section>}
    <section className="ops-panel"><h2>{t("Escalation")}</h2>{admin ? <PolicyForm key={JSON.stringify([data.policy, data.schedules.map(s => s.id)])} data={data} onSaved={reload} />
      : !data.policy.enabled ? <p className="ops-subtle">{t("Paging is off.")}</p> : <ol className="ui-steps">{data.policy.steps.map((s, i) => <li key={i}>{t("After {n} min", { n: s.after_minutes })}: {s.kind === "schedule" ? data.schedules.find(x => x.id === s.target)?.name ?? s.target : s.kind === "platform" ? t(`channel:${s.target}`) : s.target}</li>)}</ol>}</section>
    {mine && <section className="ops-panel"><h2>{t("How to reach me")}</h2><p className="ops-subtle">{t("Only you and administrators can see these details.")}</p><ContactForm key={JSON.stringify(mine)} contact={mine} delivery={data.delivery} onSaved={reload} /></section>}
    {admin && data.contacts.filter(c => c.username !== me.username).map(c => <details className="ops-panel" key={c.username}><summary className="ui-summary"><strong>{c.username}</strong> <small>{c.kinds.length ? c.kinds.map(k => t(`contact:${k}`)).join(", ") : t("no contact details")}</small></summary><ContactForm key={JSON.stringify(c)} contact={c} delivery={data.delivery} onSaved={reload} /></details>)}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <OnCall me={me} />}</Gate></main>; }
