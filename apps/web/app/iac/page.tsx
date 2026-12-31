"use client";
import dynamic from "next/dynamic";
import { FormEvent, useRef, useState } from "react";
import { apiRequest, errorText, postJson } from "../../lib/auth";
import { getLang, Localized, pick, t } from "../../lib/i18n";
import Gate from "../Gate";
import type { Me } from "../../lib/useMe";
import { ErrorNote } from "../shared";
import { CreateInAws, Stacks } from "./Stacks";

const DraftEditor = dynamic(() => import("./DraftEditor"), { ssr: false, loading: () => <p role="status" className="iac-editor">{t("Loading editor…")}</p> });

type Plan = {
  provider: "aws" | "azure" | "gcp"; name: string; environment: string; region: string; cidr: string; zones: number;
  compute: { kind: "vm" | "container" | "kubernetes"; count: number; max_count: number | null } | null;
  load_balancer: { scheme: "public" | "internal"; waf: boolean; domain: string | null } | null;
  database: { engine: string; multi_zone: boolean } | null; cache: boolean; storage: boolean; queue: boolean; outbound_internet: boolean;
};
type Finding = { code: string; file: string; message: Localized };
type Scan = { passed: boolean; findings: Finding[]; files_checked: number };
type Bundle = {
  slug: string; provider: Plan["provider"]; plan: Plan; files: Record<string, string>; source: "ai" | "rules" | "unchanged"; scan: Scan;
  notes: Localized[]; not_covered: Localized[]; controls: Localized[]; required_inputs: { name: string; help: Localized }[]; missing_inputs: string[];
  cost: { monthly_usd: number; lines: { label: Localized; quantity: number; monthly_usd: number }[]; unpriced: Localized[]; note: Localized };
};

const CLOUDS = { aws: "AWS", azure: "Azure", gcp: "Google Cloud" };
const EXAMPLES: Localized[] = [
  { vi: "Tạo 2 EC2 trên 2 AZ có ALB, chuẩn least privilege", en: "Two EC2 servers across 2 AZs behind an ALB, least privilege" },
  { vi: "ECS Fargate từ 2 đến 6 container, PostgreSQL Multi-AZ, Redis, production", en: "ECS Fargate from 2 to 6 containers, Multi-AZ PostgreSQL, Redis, production" },
  { vi: "Cụm GKE 3 node có Cloud SQL và bucket lưu tệp", en: "GKE cluster with 3 nodes, Cloud SQL and a storage bucket" },
  { vi: "Azure: 2 máy ảo có load balancer và PostgreSQL", en: "Azure: 2 VMs with a load balancer and PostgreSQL" },
];

/** The request path, from the visitor to the data, in the order traffic takes it. */
function Path({ plan }: { plan: Plan }) {
  const c = plan.compute, lb = plan.load_balancer, zones = t("{n} zones", { n: plan.zones });
  const machine = c && { vm: t("servers"), container: t("containers"), kubernetes: t("Kubernetes nodes") }[c.kind];
  const data = [plan.database && `${plan.database.engine === "mysql" ? "MySQL" : "PostgreSQL"}${plan.database.multi_zone ? `, ${t("with standby")}` : ""}`, plan.cache && t("Cache"), plan.storage && t("Object storage"), plan.queue && t("Queue")].filter(Boolean) as string[];
  const steps: { title: string; detail: string }[] = [];
  if (lb) steps.push({ title: lb.scheme === "public" ? t("Internet") : t("Internal network"), detail: lb.domain ?? "HTTPS 443" }, { title: t("Load balancer"), detail: lb.waf ? t("HTTPS + web firewall") : "HTTPS" });
  if (c) steps.push({ title: `${c.count}${c.max_count ? `–${c.max_count}` : ""} ${machine}`, detail: `${t("private network")}, ${zones}` });
  if (data.length) steps.push({ title: data.join(", "), detail: t("no route from the internet") });
  if (!steps.length) steps.push({ title: t("Private network"), detail: zones });
  return <ol className="iac-path" aria-label={t("Design")}>{steps.map(s => <li key={s.title}><strong>{s.title}</strong><small>{s.detail}</small></li>)}</ol>;
}

function List({ items }: { items: Localized[] }) {
  return <ul className="ui-facts">{items.map(item => <li key={item.en}>{pick(item)}</li>)}</ul>;
}

function Generator({ me }: { me: Me }) {
  const [request, setRequest] = useState(""), [change, setChange] = useState(""), [provider, setProvider] = useState("");
  const [bundle, setBundle] = useState<Bundle | null>(null), [edits, setEdits] = useState<Record<string, string>>({}), [scan, setScan] = useState<Scan | null>(null);
  const [file, setFile] = useState("main.tf"), [inputs, setInputs] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [done, setDone] = useState("");
  const [ordered, setOrdered] = useState(0), result = useRef<HTMLHeadingElement>(null);
  const files = bundle ? { ...bundle.files, ...edits } : {}, edited = Object.keys(edits).length > 0;

  async function run(kind: string, work: () => Promise<void>) {
    setBusy(kind); setError(""); setDone("");
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(""); }
  }
  const given = () => Object.fromEntries(Object.entries(inputs).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v));
  function generate(kind: string, body: Record<string, unknown>) {
    if (edited && !window.confirm(t("This replaces the files you edited. Continue?"))) return;
    void run(kind, async () => {
      const next = await postJson<Bundle>("/api/iac/generate", { language: getLang(), parameters: given(), ...body });
      setBundle(next); setEdits({}); setScan(next.scan); setChange("");
      if (!next.files[file]) setFile("main.tf");
      setTimeout(() => result.current?.focus(), 0);
    });
  }
  const submit = (e: FormEvent) => { e.preventDefault(); setInputs({}); generate("new", { request, provider: provider || null, parameters: {} }); };
  const payload = () => ({ provider: bundle!.provider, slug: bundle!.slug, files });
  const check = () => run("check", async () => { const report = await postJson<Scan>("/api/iac/generate/check", payload()); setScan(report); if (report.passed) setDone(t("No problems found.")); });
  const download = () => run("download", async () => {
    const report = await postJson<Scan>("/api/iac/generate/check", payload());
    setScan(report);
    if (!report.passed) return;
    const response = await apiRequest("/api/iac/generate/export", "POST", payload());
    if (!response.ok) throw new Error(errorText(response.status, await response.json().catch(() => null)));
    const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
    link.href = url; link.download = `${bundle!.provider}-${bundle!.slug}.zip`; link.click();
    URL.revokeObjectURL(url);
    setDone(t("Downloaded. Start with README.md in the ZIP."));
  });

  return <>
    <header className="ops-heading"><div><h1>{t("Create infrastructure")}</h1><p>{t("Describe what you need. You get complete Terraform with private networking, encryption and minimal permissions. Nothing is created in your cloud before someone approves the plan.")}</p></div></header>
    <form className="ops-panel iac-ask" onSubmit={submit}>
      <label htmlFor="iac-request">{t("What do you need?")}</label>
      <textarea id="iac-request" rows={3} maxLength={2000} required minLength={3} value={request} onChange={e => setRequest(e.target.value)} placeholder={pick(EXAMPLES[0])}
        onKeyDown={e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit(); }} />
      <div className="iac-examples" role="group" aria-label={t("Examples")}>{EXAMPLES.map(x => <button type="button" key={x.en} onClick={() => setRequest(pick(x))}>{pick(x)}</button>)}</div>
      <div className="ui-filters">
        <label>{t("Cloud")}<select value={provider} onChange={e => setProvider(e.target.value)}><option value="">{t("Read from the request")}</option>{Object.entries(CLOUDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <button className="ops-button" disabled={busy !== ""}>{busy === "new" ? t("Generating…") : t("Generate Terraform")}</button>
      </div>
    </form>
    <ErrorNote text={error} />
    <Stacks me={me} refresh={ordered} />

    {bundle && <>
      <section className="ops-panel" aria-busy={busy !== ""}>
        <h2 ref={result} tabIndex={-1}>{bundle.plan.name}, {CLOUDS[bundle.provider]}, {bundle.plan.region}</h2>
        <p className="ops-subtle">{t(`status:${bundle.plan.environment}`)}, {bundle.source === "ai" ? t("Request read by AI, checked against your words") : t("Request read by built-in rules")}</p>
        <Path plan={bundle.plan} />
        {bundle.not_covered.length > 0 && <div className="ops-callout"><strong>{t("Not included")}</strong><List items={bundle.not_covered} /></div>}
        {bundle.required_inputs.length > 0 && <form className="iac-inputs" onSubmit={e => { e.preventDefault(); generate("inputs", { previous: bundle.plan }); }}>
          <h3>{bundle.missing_inputs.length ? t("Only you know these") : t("Your values")}</h3>
          {bundle.required_inputs.map(item => <label key={item.name}><span>{pick(item.help)}</span>
            <input value={inputs[item.name] ?? ""} maxLength={1000} onChange={e => setInputs({ ...inputs, [item.name]: e.target.value })} aria-label={item.name} placeholder={item.name} /></label>)}
          <button className="ui-button" disabled={busy !== ""}>{busy === "inputs" ? t("Saving…") : t("Put into the files")}</button>
          {bundle.missing_inputs.length > 0 && <p className="ops-subtle">{t("You can also fill these in later, in terraform.tfvars.json.")}</p>}
        </form>}
        <form className="iac-change" onSubmit={e => { e.preventDefault(); generate("change", { request: change, previous: bundle.plan }); }}>
          <label htmlFor="iac-change">{t("Change this design")}</label>
          <div><input id="iac-change" value={change} minLength={3} maxLength={2000} required onChange={e => setChange(e.target.value)} placeholder={t("For example: add Redis, use 3 zones")} />
            <button className="ui-button" disabled={busy !== ""}>{busy === "change" ? t("Updating…") : t("Update")}</button></div>
        </form>
      </section>

      <div className="iac-facts">
        <section className="ops-panel"><h3>{t("Security in place")}</h3><List items={bundle.controls} />
          {bundle.notes.length > 0 && <><h3>{t("Chosen for you")}</h3><List items={bundle.notes} /></>}</section>
        <section className="ops-panel"><h3>{t("Reference price")}</h3>
          <p className="iac-price"><strong>~${bundle.cost.monthly_usd.toFixed(0)}</strong> {t("per month")}</p>
          <table className="iac-cost"><thead><tr><th scope="col">{t("Item")}</th><th scope="col">{t("Quantity")}</th><th scope="col">USD</th></tr></thead>
            <tbody>{bundle.cost.lines.map(line => <tr key={line.label.en}><td>{pick(line.label)}</td><td>{line.quantity}</td><td>{line.monthly_usd.toFixed(2)}</td></tr>)}
              {bundle.cost.unpriced.map(item => <tr key={item.en}><td>{pick(item)}</td><td /><td>{t("no price")}</td></tr>)}</tbody></table>
          <p className="ops-subtle">{pick(bundle.cost.note)}</p></section>
      </div>

      {bundle.provider === "aws" && <section className="ops-panel"><CreateInAws key={bundle.slug} files={files} missing={bundle.missing_inputs} design={bundle.plan} request={request} onOrdered={() => { setOrdered(n => n + 1); setTimeout(() => document.getElementById("stacks")?.scrollIntoView({ block: "start" }), 400); }} /></section>}

      <section className="ops-panel">
        <h3>{t("Files")}</h3>
        <div className="ui-filters"><label className="ui-grow">{t("File")}<select value={file} onChange={e => setFile(e.target.value)}>{Object.keys(files).map(name => <option key={name} value={name}>{name}{name in edits ? ` (${t("edited")})` : ""}</option>)}</select></label>
          <button className="ui-button" disabled={busy !== "" || (scan !== null && !scan.passed && !edited)} onClick={() => void download()}>{busy === "download" ? t("Preparing…") : t("Download ZIP")}</button>
          {edited && <button className="ui-button" disabled={busy !== ""} onClick={() => void check()}>{busy === "check" ? t("Checking…") : t("Check edits")}</button>}
          {file in edits && <button className="ui-link" onClick={() => { const { [file]: _, ...rest } = edits; setEdits(rest); setScan(null); }}>{t("Undo edits to this file")}</button>}</div>
        <p role="status" className="ops-subtle">{done || (edited && t("Edited files are checked again before download."))}</p>
        {scan && !scan.passed && <div className="ops-callout" role="alert"><strong>{t("Fix these before downloading")}</strong>
          <ul className="ui-facts">{scan.findings.map((f, i) => <li key={i}><button className="ui-link" disabled={!files[f.file]} onClick={() => setFile(f.file)}>{f.file || t("Files")}</button>: {pick(f.message)}</li>)}</ul></div>}
        <DraftEditor filename={file} value={files[file] ?? ""} readOnly={false} onChange={value => setEdits(old => {
          if (value !== bundle.files[file]) return { ...old, [file]: value };
          const { [file]: _, ...rest } = old; return rest;
        })} />
        <details><summary>{t("How to deploy with your own pipeline")}</summary><ol className="ui-steps">
          <li>{t("An account administrator runs the bootstrap folder once. It creates encrypted state storage and two short-lived pipeline identities.")}</li>
          <li>{t("Push the files to GitHub and save the printed values as repository variables.")}</li>
          <li>{t("Require a reviewer for the production environment in the repository settings.")}</li>
          <li>{t("Open a pull request to see the Terraform plan, the Checkov result and the price. Merge it, then approve the apply step.")}</li></ol></details>
      </section>
    </>}
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="operator">{me => <Generator me={me} />}</Gate></main>; }
