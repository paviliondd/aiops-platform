"use client";
import { useEffect, useState } from "react";
import { apiFetch, errorText, postJson } from "../../lib/auth";
import { fromAws, known, invalidText } from "../../lib/connections";
import { t } from "../../lib/i18n";
import AwsGuide, { secret, type AwsFilled } from "../AwsGuide";
import Copy from "../Copy";
import Dialog from "../Dialog";
import Gate from "../Gate";
import { Icon } from "../icons";
import { Ago, Empty, ErrorNote, useLoad, useRun } from "../shared";

type Field = { name: string; secret: boolean; required: boolean; type: string; options: string[]; default: string; example: string };
type Kind = { id: string; group: string; many: boolean; testable: boolean; guide: "" | "read" | "deploy"; fields: Field[] };
type Item = { key: string; kind: string; group: string; name: string; enabled: boolean; readable: boolean; values: Record<string, string>; secrets: string[]; updated_by: string; updated_at: string; test: { at: string; code: string } | null };
type Data = { items: Item[]; declared: { kind: string; name: string; group: string }[]; kinds: Kind[]; clusters: { id: string; display_name: string }[]; ready: boolean };
const GROUPS = ["notify", "metrics", "logs", "traces", "ai", "cloud", "receive"];

/** Where the other systems send their alerts. The general token serves several of them, each with an address of its own. */
function Addresses({ kind }: { kind: string }) {
  const { data } = useLoad<{ items: { source: string; path: string }[] }>(kind === "intake" ? "/api/integrations/webhook" : "", 3600), origin = window.location.origin;
  const paths = kind === "intake" ? data?.items.map(s => s.path) ?? [] : [kind === "sentry" ? "/api/integrations/webhook/sentry" : "/api/integrations/alertmanager/webhook"];
  return <Copy title={t("Address for the other system")} text={paths.map(p => origin + p).join("\n")}><p className="ops-subtle">{t("Copy the secret into the other system now. AIOps does not show it again.")}</p></Copy>;
}

function Editor({ kind, item, data, onSaved }: { kind: Kind; item?: Item; data: Data; onSaved: () => void }) {
  const start = Object.fromEntries(kind.fields.map(f => [f.name, item?.values[f.name] ?? (item ? "" : f.type === "cluster" && data.clusters.length === 1 ? data.clusters[0].id : f.default)]));
  const [values, setValues] = useState<Record<string, string>>(start), [name, setName] = useState(item?.name ?? ""), [wrong, setWrong] = useState(""), [error, setError] = useState(""), [busy, setBusy] = useState(false), [guide, setGuide] = useState(false), [shown, setShown] = useState("");
  const optional = kind.fields.filter(f => !f.required), main = kind.fields.filter(f => f.required), named = kind.many && kind.id !== "prometheus";
  async function save() {
    setBusy(true); setError(""); setWrong("");
    const given = known(kind.fields, Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim())));
    try {
      const r = await apiFetch("/api/connections", "POST", { kind: kind.id, name, values: given, enabled: item?.enabled ?? true });
      if (r.status === 201) {
        const key = (r.body as Item).key;
        if (kind.testable) await apiFetch(`/api/connections/${encodeURIComponent(key)}/test`, "POST", {});
        return onSaved();
      }
      const detail = (r.body as { detail?: { field?: string; code?: string } })?.detail, field = kind.fields.find(f => f.name === detail?.field);
      setWrong(detail?.field ?? "");
      setError(detail?.code === "connection_field_invalid" && field ? invalidText(t(`field:${field.name}`), field.example, given[field.name] ?? "") : errorText(r.status, r.body));
    } catch { setError(t("Could not reach the API.")); }
    setBusy(false);
  }
  const fill = (from: AwsFilled) => { setValues(v => ({ ...v, ...fromAws(kind.fields, from) })); if (!name) setName(kind.guide === "deploy" ? "main" : `aws-${from.account_id.slice(-4)}`); setGuide(false); };
  const input = (f: Field) => <label key={f.name} data-wrong={wrong === f.name || undefined}>{t(`field:${f.name}`)}{!f.required && <span className="optional"> {t("optional")}</span>}
    {f.type === "cluster" ? <select required value={values[f.name]} disabled={!!item} onChange={e => setValues({ ...values, [f.name]: e.target.value })}><option value="">{t("Select a cluster")}</option>{data.clusters.map(c => <option key={c.id} value={c.id}>{c.display_name}</option>)}</select>
      : f.type === "choice" ? <select value={values[f.name]} onChange={e => setValues({ ...values, [f.name]: e.target.value })}><option value="">{t("Standard")}</option>{f.options.map(o => <option key={o}>{o}</option>)}</select>
        : <span className="with-button"><input type={f.secret && shown !== f.name ? "password" : "text"} autoComplete={f.secret ? "new-password" : "off"} spellCheck={false} aria-invalid={wrong === f.name} required={f.required && !(f.secret && item?.secrets.includes(f.name))}
          placeholder={f.secret && item?.secrets.includes(f.name) ? t("Saved. Leave empty to keep it.") : f.example} value={values[f.name]} onChange={e => setValues({ ...values, [f.name]: e.target.value })} />
          {kind.group === "receive" && <button type="button" className="ui-button" onClick={() => { setValues({ ...values, [f.name]: secret(40) }); setShown(f.name); }}>{t("Generate")}</button>}</span>}</label>;
  if (guide && kind.guide) return <><p className="ops-copy">{t(`kind-help:${kind.id}`)}</p><AwsGuide purpose={kind.guide} onDone={fill} /></>;
  return <form className="ui-form" onSubmit={e => { e.preventDefault(); void save(); }}>
    <p>{t(`kind-help:${kind.id}`)}</p>
    {kind.guide && !item && <div className="ops-callout"><p>{t("No role in AWS yet? AIOps writes the policies for you and shows where each one goes.")}</p><button type="button" className="ui-button" onClick={() => setGuide(true)}>{t("Show me the steps in AWS")}</button></div>}
    {named && <label data-wrong={wrong === "name" || undefined}>{t("Name")}<input required disabled={!!item} pattern="[a-z0-9]([a-z0-9\-]{0,30}[a-z0-9])?" placeholder={kind.id.replaceAll("_", "-")} value={name} onChange={e => setName(e.target.value)} /><small>{t("Lower-case letters, digits and hyphens.")}</small></label>}
    {main.map(input)}
    {optional.length > 0 && <details open={optional.some(f => values[f.name] && values[f.name] !== f.default) || optional.some(f => f.name === wrong)}><summary>{t("More settings")}</summary><div className="ui-form">{optional.map(input)}</div></details>}
    {kind.group === "receive" && <Addresses kind={kind.id} />}
    <ErrorNote text={error} />
    <p className="ops-subtle">{t("Credentials are encrypted before they are stored and are never shown again.")}</p>
    <div className="ui-actions"><button className="ops-button" disabled={busy}>{busy ? t("Saving…") : kind.testable ? t("Save and test") : t("Save")}</button></div>
  </form>;
}

function Row({ item, kind, onEdit, onChange }: { item: Item; kind?: Kind; onEdit: () => void; onChange: () => Promise<void> }) {
  const { busy, error, run } = useRun(), [asking, setAsking] = useState(false), path = `/api/connections/${encodeURIComponent(item.key)}`;
  const act = (name: string, body: object = {}) => run(name, async () => { await postJson(`${path}/${name}`, body); await onChange(); });
  const [tone, word] = !item.readable ? ["bad", t("Cannot be read")] : !item.enabled ? ["off", t("Off")] : !item.test ? ["off", kind?.testable ? t("Not tested") : t("On")] : item.test.code === "available" ? ["good", t("Working")] : ["bad", t("Not working")];
  const facts = Object.entries(item.values).filter(([k]) => ["url", "base_url", "model", "account_id", "regions", "region", "recipient", "chat_id", "smtp_host"].includes(k)).map(([, v]) => v);
  return <li className="conn"><span className="conn-mark"><Icon name={item.group} /></span>
    <div><strong>{t(`kind:${item.kind}`)}</strong>{kind?.many && <span className="conn-name">{item.name}</span>}<p className="ops-subtle">{facts.join(", ") || t("Credentials only")}</p>
      {!item.readable && <p className="ui-warn">{t("error:connection_unreadable")}</p>}{item.enabled && item.test && item.test.code !== "available" && <p className="ui-warn">{t(`error:${item.test.code}`)}</p>}<ErrorNote text={error} /></div>
    <div className="conn-state"><span className={`dot dot-${tone}`}>{word}</span>{item.test && <small><Ago at={item.test.at} /></small>}</div>
    <div className="ui-actions">{asking ? <><span>{t("Remove it?")}</span><button className="ui-button danger" disabled={!!busy} onClick={() => act("delete")}>{t("Remove")}</button><button className="ui-button" onClick={() => setAsking(false)}>{t("Keep")}</button></>
      : <>{kind?.testable && <button className="ui-button" disabled={!!busy} onClick={() => act("test")}>{busy === "test" ? t("Testing…") : t("Test")}</button>}<button className="ui-button" onClick={onEdit}>{t("Edit")}</button>
        <button className="ui-button" disabled={!!busy} onClick={() => act("switch", { enabled: !item.enabled })}>{item.enabled ? t("Turn off") : t("Turn on")}</button><button className="ui-button" onClick={() => setAsking(true)}>{t("Remove")}</button></>}</div></li>;
}

function Connections() {
  const { data, error, reload } = useLoad<Data>("/api/connections", 60), [open, setOpen] = useState<{ kind: Kind; item?: Item } | null>(null);
  // Other pages link to one kind: /connections#aws_watch
  useEffect(() => { const wanted = window.location.hash.slice(1), kind = data?.kinds.find(k => k.id === wanted); if (kind) { setOpen({ kind }); history.replaceState(null, "", window.location.pathname); } }, [data]);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const byId = Object.fromEntries(data.kinds.map(k => [k.id, k]));
  return <>
    <header className="ops-heading"><div><h1>{t("Connections")}</h1><p>{t("Everything AIOps talks to: where alerts go, where numbers and logs come from, which AI answers. A change works within seconds, without a restart.")}</p></div></header>
    <ErrorNote text={error} />{!data.ready && <ErrorNote text={t("error:connections_key_missing")} />}
    <section aria-labelledby="in-use"><h2 id="in-use">{t("In use")}</h2>
      {data.items.length ? <ul className="conns">{data.items.map(i => <Row key={i.key} item={i} kind={byId[i.kind]} onChange={reload} onEdit={() => setOpen({ kind: byId[i.kind], item: i })} />)}</ul>
        : !data.declared.length && <Empty title={t("Nothing is connected yet.")}>{t("Choose one below. Most take a minute: paste an address or a key, and AIOps tests it.")}</Empty>}
      {data.declared.length > 0 && <p className="ops-subtle">{t("Set when AIOps was installed, and changed there:")} {data.declared.map(d => `${t(`kind:${d.kind}`)}${d.name !== d.kind ? ` (${d.name})` : ""}`).join(", ")}</p>}</section>
    <section aria-labelledby="add"><h2 id="add">{t("Add a connection")}</h2>
      {GROUPS.map(group => <div className="kinds" key={group}><div><h3><Icon name={group} />{t(`group:${group}`)}</h3><p>{t(`group-help:${group}`)}</p></div>
        <div className="kinds-list">{data.kinds.filter(k => k.group === group).map(k => { const used = !k.many && data.items.find(i => i.kind === k.id);
          return <button type="button" key={k.id} onClick={() => setOpen({ kind: k, item: used || undefined })}>{t(`kind:${k.id}`)}{used && <span className="dot dot-good">{t("In use")}</span>}</button>; })}</div></div>)}</section>
    {open && <Dialog title={t(`kind:${open.kind.id}`)} onClose={() => setOpen(null)}><Editor key={open.item?.key ?? open.kind.id} kind={open.kind} item={open.item} data={data} onSaved={() => { setOpen(null); void reload(); }} /></Dialog>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="admin">{() => <Connections />}</Gate></main>; }
