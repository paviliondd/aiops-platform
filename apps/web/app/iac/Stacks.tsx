"use client";
import { useEffect, useState } from "react";
import { postJson } from "../../lib/auth";
import { t } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import { Ago, Empty, ErrorNote, useLoad, useRun } from "../shared";

type Counts = { create: number; update: number; replace: number; delete: number };
export type StackChange = { address: string; type: string; action: keyof Counts };
type Stack = { name: string; environment: string; connection: string; account_id: string; region: string; status: string; operation: "create" | "destroy"; requested_by: string; updated_at: string; resources: number; approval_id: string | null;
  plan: { sha256: string; counts: Counts; changes: StackChange[] } | null; error: { code: string; lines: string[] } | null; progress: { done: number; total: number } | null; outputs: Record<string, string> };
type Target = { key: string; name: string; account_id: string; region: string; prefix: string };
type Data = { runner: "up" | "down" | "unknown"; targets: Target[]; items: Stack[] };
const BUSY = ["plan_waiting", "planning", "apply_waiting", "applying"];
const SIGN = { create: "+", update: "~", replace: "±", delete: "−" } as const;

export function Changes({ counts, changes }: { counts: Counts; changes: StackChange[] }) {
  return <><p className="stack-counts">{(Object.keys(SIGN) as (keyof Counts)[]).filter(k => counts[k]).map(k => <span key={k} className={`stack-${k}`}>{t(`plan:${k}`, { n: counts[k] })}</span>)}</p>
    <details><summary>{t("Every change")}</summary><ul className="stack-changes">{changes.map(c => <li key={c.address} className={`stack-${c.action}`}><span aria-label={t(`plan-word:${c.action}`)}>{SIGN[c.action]}</span><code>{c.address}</code></li>)}</ul></details></>;
}

function Row({ stack: s, me, runner, onChange }: { stack: Stack; me: Me; runner: string; onChange: () => Promise<void> }) {
  const { busy, error, run } = useRun(), [asking, setAsking] = useState(false), path = `/api/infra/${s.name}`, working = BUSY.includes(s.status);
  const act = (name: string, body: object = {}) => run(name, async () => { await postJson(`${path}/${name}`, body); setAsking(false); await onChange(); });
  return <li className="stack"><div className="stack-head"><strong>{s.name}</strong><span className={`dot dot-${s.status === "failed" ? "bad" : s.status === "applied" ? "good" : working || s.status === "planned" ? "busy" : "off"}`}>{t(`stack:${s.status}`)}</span>
      <small>{s.account_id}, {s.region}, {t(`status:${s.environment}`)}, <Ago at={s.updated_at} /></small></div>
    {s.progress && <p role="status">{t("{done} of {total} done", { done: s.progress.done, total: s.progress.total })}</p>}
    {s.plan && s.status !== "applied" && s.status !== "removed" && <Changes counts={s.plan.counts} changes={s.plan.changes} />}
    {s.error && <div className="ui-error"><p>{t(`error:${s.error.code}`)}</p>{s.error.lines.map(l => <p key={l}><code>{l}</code></p>)}</div>}
    {s.status === "failed" && s.resources > 0 && <p>{t("{n} resources exist and are remembered. Plan again to continue from there.", { n: s.resources })}</p>}
    {Object.keys(s.outputs).length > 0 && s.resources > 0 && <dl className="ui-details">{Object.entries(s.outputs).map(([k, v]) => <div key={k}><dt>{k}</dt><dd><code>{v}</code></dd></div>)}</dl>}
    <ErrorNote text={error} />
    <div className="ui-actions">
      {s.status === "planned" && (s.approval_id ? <a className="ops-button" href={`/approvals#${s.approval_id}`}>{t("Open the request")}</a> : null)}
      {s.status === "planned" && s.plan && <button className={s.approval_id ? "ui-button" : "ops-button"} disabled={!!busy} onClick={() => act("approval", { plan_sha256: s.plan!.sha256 })}>{s.approval_id ? t("Ask again") : t("Ask for approval")}</button>}
      {!working && s.resources > 0 && (asking ? <><span>{t("Plan the removal of {n} resources? Nothing is deleted before an approval.", { n: s.resources })}</span><button className="ui-button danger" disabled={!!busy || runner !== "up"} onClick={() => act("remove")}>{t("Plan the removal")}</button><button className="ui-button" onClick={() => setAsking(false)}>{t("Keep")}</button></>
        : <button className="ui-button" onClick={() => setAsking(true)}>{t("Remove from AWS")}</button>)}
      {!working && s.resources === 0 && atLeast(me.role, "admin") && <button className="ui-button" disabled={!!busy} onClick={() => act("forget")}>{t("Take off this list")}</button>}</div></li>;
}

/** What AIOps created in AWS, or is about to. */
export function Stacks({ me, refresh }: { me: Me; refresh: number }) {
  const { data, error, reload } = useLoad<Data>("/api/infra", 5);
  useEffect(() => { if (refresh) void reload(); }, [refresh, reload]);
  if (error && !data) return null;
  if (!data?.items.length) return null;
  return <section className="ops-panel" id="stacks"><h2>{t("Created by AIOps in AWS")}</h2>{data.runner !== "up" && <p className="ops-callout">{t("The Terraform service is not running, so nothing can be planned or changed now.")}</p>}
    <ul className="stacks">{data.items.map(s => <Row key={s.name} stack={s} me={me} runner={data.runner} onChange={reload} />)}</ul></section>;
}

/** Values only the reader knows, unless they already typed them into the file. */
function unfilled(files: Record<string, string>, names: string[]) {
  try { const values = JSON.parse(files["terraform.tfvars.json"] ?? "{}"); return names.filter(n => !values[n]); } catch { return names; }
}

/** Turns the design on the page into a plan in one of the connected accounts. */
export function CreateInAws({ files, missing, design, request, onOrdered }: { files: Record<string, string>; missing: string[]; design: { name: string; environment: string }; request: string; onOrdered: () => void }) {
  const { data } = useLoad<Data>("/api/infra", 30), { busy, error, run } = useRun(), [chosen, setChosen] = useState(""), [name, setName] = useState("");
  const empty = unfilled(files, missing);
  if (!data) return null;
  if (data.runner === "unknown") return <Empty title={t("AIOps can also create this for you")}>{t("Turn it on once on the machine that installed AIOps, then add your AWS access key on the Connections page:")} <code>./install.sh terraform on</code></Empty>;
  if (!data.targets.length) return <Empty title={t("AIOps can also create this for you")}>{t("Connect an AWS account first. AIOps then plans, asks for approval and creates the resources.")} <a href="/connections#aws_deploy">{t("Connect AWS")}</a></Empty>;
  const target = data.targets.find(x => x.key === chosen) ?? data.targets[0], wanted = name || (design.name.startsWith(`${target.prefix}-`) ? design.name : `${target.prefix}-${design.name}`.slice(0, 24).replace(/-+$/, ""));
  return <form className="ui-form create" onSubmit={async e => { e.preventDefault(); if (await run("plan", () => postJson("/api/infra", { name: wanted, connection: target.key, environment: design.environment, files, request }))) onOrdered(); }}>
    <h3>{t("Create it in AWS")}</h3><p>{t("First comes a plan: what would be created, changed or deleted. Another administrator approves exactly that plan. AWS charges for what is created.")}</p>
    <div className="ui-pair"><label>{t("Account")}<select value={target.key} onChange={e => setChosen(e.target.value)}>{data.targets.map(x => <option key={x.key} value={x.key}>{x.name}, {x.account_id}, {x.region}</option>)}</select></label>
      <label>{t("Name")}<input required maxLength={24} pattern="[a-z][a-z0-9\-]{1,22}[a-z0-9]" value={wanted} onChange={e => setName(e.target.value)} /><small>{t("Starts with {prefix}", { prefix: `${target.prefix}-` })}</small></label></div>
    {empty.length > 0 && <p className="ui-warn">{t("Fill in first: {list}", { list: empty.join(", ") })}</p>}
    <ErrorNote text={error} />{data.runner !== "up" && <p className="ui-warn">{t("The Terraform service is not running, so nothing can be planned or changed now.")}</p>}
    <button className="ops-button" disabled={!!busy || data.runner !== "up" || empty.length > 0}>{busy ? t("Sending…") : t("Plan it")}</button></form>;
}
