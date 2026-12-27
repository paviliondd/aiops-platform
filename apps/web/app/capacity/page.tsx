"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { locale, t } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, State, useLoad, useRun } from "../shared";

type Sizes = { cpu: string | null; memory: string | null; memory_limit: string | null };
type Item = { cluster_id: string; namespace: string; kind: string; name: string; container: string; replicas: number; gitops: boolean; hours: number; cpu_p90: number; cpu_average: number; memory_peak: number;
  current: Sizes; suggested: Sizes; reasons: string[]; verdict: string; monthly: number | null };
type Prices = { cpu_core_month: number | null; memory_gib_month: number | null; currency: string };
type Report = { items: Item[]; total: number; days: number; min_hours: number; measured: boolean; savings: { cpu_cores: number; memory_gib: number; monthly: number | null; currency: string }; prices: Prices };

const cores = (n: number) => n < 1 ? `${Math.round(n * 1000)}m` : n.toFixed(2);
const mib = (n: number) => `${Math.round(n / 1048576)}Mi`;
const money = (n: number, currency: string) => { try { return n.toLocaleString(locale(), { style: "currency", currency, maximumFractionDigits: 0 }); } catch { return `${n} ${currency}`; } };

function Request({ item }: { item: Item }) {
  const { busy, error, run } = useRun(), [sent, setSent] = useState("");
  const { suggested: s } = item;
  if (item.gitops) return <p className="ops-subtle">{t("GitOps manages this workload. Change these values in its repository.")}</p>;
  if (sent) return <p role="status"><a href={`/approvals#${encodeURIComponent(sent)}`}>{t("Open approval request ↗")}</a> {t("Another person must approve it.")}</p>;
  return <><div className="ui-actions"><button className="ui-button" disabled={!!busy} onClick={() => run("propose", async () => {
    const r = await postJson<{ id: string }>(`/api/clusters/${encodeURIComponent(item.cluster_id)}/proposals`, { action: { type: "patch_resource", kind: item.kind, namespace: item.namespace, name: item.name,
      patch: { spec: { template: { spec: { containers: [{ name: item.container, resources: { requests: { cpu: s.cpu, memory: s.memory }, limits: { memory: s.memory_limit } } }] } } } } } });
    setSent(r.id);
  })}>{busy ? t("Preparing preview and approval request…") : t("Request this change")}</button><small>{t("Applying it restarts the pods one by one.")}</small></div><ErrorNote text={error} /></>;
}

function PriceForm({ prices, onSaved }: { prices: Prices; onSaved: () => void }) {
  const [v, setV] = useState({ cpu: prices.cpu_core_month?.toString() ?? "", memory: prices.memory_gib_month?.toString() ?? "", currency: prices.currency }), { busy, error, run } = useRun();
  const number = (text: string) => text.trim() === "" ? null : Number(text);
  return <details className="ops-panel"><summary><strong>{t("Prices")}</strong> <small>{t("Used only to turn saved CPU and memory into money.")}</small></summary>
    <form className="ui-form" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson("/api/capacity/prices", { cpu_core_month: number(v.cpu), memory_gib_month: number(v.memory), currency: v.currency }))) onSaved(); }}>
      <div className="ui-pair"><label>{t("One CPU core per month")}<input type="number" min={0} step="any" value={v.cpu} onChange={e => setV({ ...v, cpu: e.target.value })} /></label>
        <label>{t("One GiB of memory per month")}<input type="number" min={0} step="any" value={v.memory} onChange={e => setV({ ...v, memory: e.target.value })} /></label>
        <label>{t("Currency")}<input pattern="[A-Z]{3}" maxLength={3} value={v.currency} onChange={e => setV({ ...v, currency: e.target.value.toUpperCase() })} /></label></div>
      <small>{t("Take a node's monthly price and divide it by its cores and memory.")}</small><ErrorNote text={error} /><button className="ops-button" disabled={!!busy}>{t("Save")}</button></form></details>;
}

function Capacity({ me }: { me: Me }) {
  const { data, error, reload } = useLoad<Report>("/api/capacity", 300), [filter, setFilter] = useState("");
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const verdicts = ["risk", "oversized", "unset", "collecting", "fits"], items = data.items.filter(i => !filter || i.verdict === filter);
  return <>
    <header className="ops-heading"><div><h1>{t("Right-sizing")}</h1><p>{t("What containers ask for, compared with what they used in the last {n} days.", { n: data.days })}</p></div></header>
    <ErrorNote text={error} />
    {!data.measured ? <section className="ops-panel"><Empty title={t("No usage has been measured yet.")}>{t("This needs metrics-server in the cluster. Suggestions appear after {n} hours of data.", { n: data.min_hours })}</Empty></section> : <>
      <div className="now-metrics"><div className="now-metric"><span>{t("CPU that can be freed")}</span><strong>{data.savings.cpu_cores}</strong><small>{t("cores")}</small></div>
        <div className="now-metric"><span>{t("Memory that can be freed")}</span><strong>{data.savings.memory_gib}</strong><small>GiB</small></div>
        <div className="now-metric"><span>{t("Possible saving")}</span><strong>{data.savings.monthly === null ? "—" : money(data.savings.monthly, data.savings.currency)}</strong><small>{data.savings.monthly === null ? t("Enter prices to see money") : t("per month, once nodes are removed")}</small></div></div>
      <div className="ui-chips" role="group" aria-label={t("Filter by state")}>{verdicts.map(v => <button key={v} aria-pressed={filter === v} onClick={() => setFilter(filter === v ? "" : v)}><State value={v} /> <b>{data.items.filter(i => i.verdict === v).length}</b></button>)}</div>
      {items.map(i => <details className="ops-panel" key={`${i.cluster_id}${i.namespace}${i.kind}${i.name}${i.container}`}><summary className="ui-summary"><State value={i.verdict} /> <strong>{i.name}</strong> <small>{i.namespace} · {i.container} · {t("{n} pods", { n: i.replicas })}</small>{i.monthly !== null && i.monthly > 0 && <b>{money(i.monthly, data.savings.currency)}</b>}</summary>
        {i.reasons.length > 0 && <ul className="ui-facts">{i.reasons.map(r => <li key={r}>{t(`reason:${r}`)}</li>)}</ul>}
        <div className="ui-table"><table><thead><tr><th /><th>{t("Used")}</th><th>{t("Now")}</th><th>{t("Suggested")}</th></tr></thead><tbody>
          <tr><th scope="row">{t("CPU request")}</th><td>{cores(i.cpu_p90)} <small>{t("average {n}", { n: cores(i.cpu_average) })}</small></td><td>{i.current.cpu ?? "—"}</td><td><b>{i.suggested.cpu}</b></td></tr>
          <tr><th scope="row">{t("Memory request")}</th><td>{mib(i.memory_peak)}</td><td>{i.current.memory ?? "—"}</td><td><b>{i.suggested.memory}</b></td></tr>
          <tr><th scope="row">{t("Memory limit")}</th><td>{mib(i.memory_peak)}</td><td>{i.current.memory_limit ?? "—"}</td><td><b>{i.suggested.memory_limit}</b></td></tr></tbody></table></div>
        <p className="ops-subtle">{t("From {n} hours of data. CPU uses the busiest pod in 90% of hours; memory uses the highest value seen.", { n: i.hours })}</p>
        {atLeast(me.role, "operator") && ["risk", "oversized", "unset"].includes(i.verdict) && ["Deployment", "StatefulSet", "DaemonSet"].includes(i.kind) && <Request item={i} />}</details>)}
      {!items.length && <section className="ops-panel"><Empty title={t("Nothing in this group.")} /></section>}</>}
    {atLeast(me.role, "admin") && <PriceForm key={JSON.stringify(data.prices)} prices={data.prices} onSaved={reload} />}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Capacity me={me} />}</Gate></main>; }
